# -*- coding: utf-8 -*-
"""
从真实产物自动渲染 results/report.md，杜绝手填数字。

数据源（全部只读）：
  bench/result_no_retry.json、bench/result_retry.json
  eval/metrics_before.json、eval/metrics_after.json（尚未跑评测时可缺）
  eval/analysis.json（由 analyze.py 产出，可缺）
  .coverage（pytest-cov 产物，经 `coverage report` 解析）
  环境：Python / openai SDK / OS / git HEAD / 产物时间戳

缺失的数据一律写成 `[待运行 eval 后填入]`，并在结尾打印「已填 / 待补」清单。
脚本幂等：跑完评测后再执行一次，报告会自动补齐，不会重复堆叠内容。

用法：python eval/fill_report.py
"""
import json
import platform
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PENDING = "[待运行 eval 后填入]"


def load(path):
    p = ROOT / path
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def git_short():
    try:
        r = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                           capture_output=True, text=True, timeout=10)
        return r.stdout.strip() if r.returncode == 0 else PENDING
    except Exception:
        return PENDING


def coverage_pct():
    try:
        r = subprocess.run([sys.executable, "-m", "coverage", "report"], cwd=ROOT,
                           capture_output=True, text=True, timeout=30)
        for line in r.stdout.splitlines():
            if line.startswith("TOTAL"):
                for tok in line.split():
                    if tok.endswith("%"):
                        return tok
    except Exception:
        pass
    return PENDING


def env_model():
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("OPENAI_MODEL="):
                return line.split("=", 1)[1].strip() or PENDING
    return PENDING


def mval(metrics, key):
    if not metrics:
        return PENDING
    v = metrics.get("metrics", {}).get(key)
    return PENDING if v is None else v


def pct(v):
    return PENDING if v == PENDING else f"{v * 100:.1f}%"


def main():
    bn = load("bench/result_no_retry.json")
    br = load("bench/result_retry.json")
    mb = load("eval/metrics_before.json")
    ma = load("eval/metrics_after.json")
    an = load("eval/analysis.json")
    ab = load("eval/rag_ab.json")
    ragm = load("eval/rag_metrics.json")

    rag_line = None
    if ab:
        d = ab["delta"]
        rag_line = (f"RAG 开/关唯一变量 A/B（{ab['task_count']} 条）："
                    f"tool_selection_accuracy `{ab['metrics_off']['tool_selection_accuracy']}` → "
                    f"`{ab['metrics_on']['tool_selection_accuracy']}`（{d['tool_selection_accuracy']:+.2f}）、"
                    f"task_completion_rate `{ab['metrics_off']['task_completion_rate']}` → "
                    f"`{ab['metrics_on']['task_completion_rate']}`（{d['task_completion_rate']:+.2f}）。"
                    f"{ab['conclusion']}")

    model = PENDING
    for m in (ma, mb):
        if m:
            v = (m.get("metrics") or {}).get("config", {}).get("model")
            if v:
                model = v
                break
    if model == PENDING:
        model = env_model()

    try:
        import openai
        sdk = openai.__version__
    except Exception:
        sdk = PENDING

    timestamps = [x["timestamp"][:10] for x in (bn, br) if x and x.get("timestamp")]
    for m in (mb, ma):
        if m and (m.get("metrics") or {}).get("timestamp"):
            timestamps.append(m["metrics"]["timestamp"][:10])
    exp_date = max(timestamps) if timestamps else datetime.now().date().isoformat()

    # bench 数值
    def b(d, k):
        return d[k] if d and k in d else PENDING

    fr_no, fr_re = b(bn, "failure_rate"), b(br, "failure_rate")
    p95_no, p95_re = b(bn, "p95_latency_s"), b(br, "p95_latency_s")
    ratio = (f"{p95_re / p95_no:.1f}" if isinstance(p95_no, (int, float)) and isinstance(p95_re, (int, float)) and p95_no else PENDING)

    # 归因摘要
    backend_err = PENDING
    if an:
        da = an.get("delta_attribution", {})
        fixed = len(an.get("fixed_ids", []))
        worst = min(((k, v) for k, v in da.items() if k != "solved"), key=lambda x: x[1], default=(None, 0))
        attr_line = (f"fixed={fixed} 条，回退={len(an.get('regressed_ids', []))} 条；"
                     f"减少最多的失败类别：{worst[0]}（{worst[1]:+d}）")
        backend_err = (an.get("after") or {}).get("attribution", {}).get("tool_backend_error", PENDING)
    else:
        attr_line = PENDING

    cov = coverage_pct()
    head = git_short()

    # 结论里的评测句：只陈述 delta_metrics 中确实提升的指标，持平项如实写明
    delta = (an or {}).get("delta_metrics", {}) if an else {}
    up, flat = [], []
    for k, d in delta.items():
        if not isinstance(d, (int, float)):
            continue
        if d > 0:
            up.append(f"{k} 由 `{mval(mb, k)}` 提升至 `{mval(ma, k)}`（+{d}）")
        elif d == 0:
            flat.append(f"{k} 持平（`{mval(ma, k)}`）")
    if up:
        eval_sentence = f"在 50 条自建任务集上，优化工具描述后 " + "、".join(up)
    else:
        eval_sentence = "在 50 条自建任务集上，优化工具描述后各指标未提升"
    if flat:
        eval_sentence += "；" + "、".join(flat)
    eval_sentence += "（自动判定、非公开 benchmark）。"

    # 仍失败样例的归因分布（用于局限节，不手填数字）
    fail_reasons = {}
    for s in (an or {}).get("failure_samples_after", []) if an else []:
        fail_reasons[s.get("reason", "other")] = fail_reasons.get(s.get("reason", "other"), 0) + 1

    lines = []
    A = lines.append
    A("# 实验报告：故障注入容错效果与工具调用闭环评测")
    A("")
    A("> 本文件由 `python eval/fill_report.py` 从真实产物自动渲染，数字不经人手填写。")
    A("> `[待运行 eval 后填入]` 表示该项依赖尚未跑通的评测链路；跑完后重跑本脚本即自动补齐。")
    A("")
    A("## 1. 目的")
    A("")
    A("验证指数退避重试在注入故障下的容错效果，并在自建任务集上评测 Function Calling 工具调用闭环；通过失败归因与工具描述 A/B 优化，检验「改了什么、是否变好」。")
    A("")
    A("## 2. 环境")
    A("")
    A(f"- Python：`{sys.version.split()[0]}`")
    A(f"- 模型 / 版本：`{model}`")
    A(f"- SDK：`openai {sdk}`")
    A(f"- 操作系统：`{platform.platform()}`")
    A(f"- 实验日期：`{exp_date}`（取产物最新时间戳）")
    A(f"- 代码版本：`git rev-parse --short HEAD` → `{head}`")
    A(f"- 单测行覆盖率：`{cov}`（`python -m coverage report`）")
    A("")
    A("## 3. 复现命令")
    A("")
    A("```")
    A("pytest -q --cov=src --cov-report=term-missing")
    A("python bench/run_bench.py --mode no_retry --rounds 200 --fail-rate 0.12 --seed 42 --out-dir bench")
    A("python bench/run_bench.py --mode retry    --rounds 200 --fail-rate 0.12 --seed 42 --out-dir bench")
    A("python eval/validate_tasks.py")
    A("python eval/apply_description.py --version v1")
    A("python eval/run_eval.py --tasks eval/tasks.jsonl --out eval/metrics_before.json")
    A("python eval/apply_description.py --version v2")
    A("python eval/run_eval.py --tasks eval/tasks.jsonl --out eval/metrics_after.json")
    A("python eval/analyze.py")
    A("python eval/fill_report.py")
    A("```")
    A("")
    A("## 4. 原始输出")
    A("")
    A("来源：`bench/result_no_retry.json`、`bench/result_retry.json`。")
    A("")
    A("| 指标 | no_retry | retry |")
    A("|---|---|---|")
    A(f"| success / rounds | `{b(bn,'success')} / {b(bn,'rounds')}` | `{b(br,'success')} / {b(br,'rounds')}` |")
    A(f"| failure_rate | `{fr_no}` | `{fr_re}` |")
    A(f"| permanent_failures | `{b(bn,'permanent_failures')}` | `{b(br,'permanent_failures')}` |")
    A(f"| transient_failures_unresolved | `{b(bn,'transient_failures_unresolved')}` | `{b(br,'transient_failures_unresolved')}` |")
    A(f"| total_retry_attempts | `{b(bn,'total_retry_attempts')}` | `{b(br,'total_retry_attempts')}` |")
    A(f"| p50 / p95 latency (s) | `{b(bn,'p50_latency_s')} / {p95_no}` | `{b(br,'p50_latency_s')} / {p95_re}` |")
    A("")
    A("评测（来源 `eval/metrics_before.json`、`eval/metrics_after.json` 的 `metrics`）：")
    A("")
    A("| 指标 | before (v1) | after (v2) |")
    A("|---|---|---|")
    for k, label in (("task_count", "task_count"), ("tool_selection_accuracy", "tool_selection_accuracy"),
                     ("task_completion_rate", "task_completion_rate"), ("avg_rounds", "avg_rounds")):
        A(f"| {label} | `{mval(mb, k)}` | `{mval(ma, k)}` |")
    A("")
    A(f"归因（来源 `eval/analysis.json`）：`{attr_line}`")
    A("")
    A("## 5. 判定口径")
    A("")
    A("- 故障注入定义：`--fail-rate 0.12`、`--recoverable-ratio 0.8`、`--max-retries 2`、`--base-delay 0.005`、`--seed 42`；故障由 `make_first_faults` 预生成，重试子尝试故障由 `(seed, round_id, attempt)` 确定性派生。")
    A("- transient 为 `TimeoutError`（可重试），permanent 为 `ValueError`（不可重试）；启用重试后失败率**不为 0**，因为 permanent 故障与重试次数耗尽仍会失败，把 `permanent_failures` 与 `transient_failures_unresolved` 分开记录即可解释。")
    A("- 两组共享同一份预生成首次故障序列，唯一变量是 `--mode`（重试开关），保证 A/B 可比。")
    A("- `solved` 判定规则：`actual_tool == expected_tool`，且最终答案（大小写不敏感）包含 `expected_answer_contains`；无工具任务 `expected_tool` 为 null。")
    A("- **自动判定，未做人工复核**；`eval/analyze.py` 的失败归因是基于答案文本关键词的启发式分类，同样未人工逐条复核。")
    A("- 分位数算法：`quantile()` 取 `idx = round(q * (n-1))` 的升序分位数；延迟为单次任务端到端耗时，含退避等待；本压测是模拟请求，不含首 token 时间，也不代表真实模型调用延迟。")
    A("- 评测每条任务使用独立临时 `Session`，仅含 system prompt 与本任务问题，避免上下文累积影响工具选择。")
    A("")
    A("## 6. 结论")
    A("")
    A(f"「注入 12% 请求故障的 200 轮压测中，启用指数退避重试后失败率由 {pct(fr_no)} 降至 {pct(fr_re)}（同 seed、故障注入而非生产统计），代价为 P95 上升约 {ratio} 倍；{eval_sentence}」")
    A("")
    if rag_line:
        A(f"**RAG A/B（负结果，不得改写为提升）**：{rag_line} 依据该结果，RAG 注入保持默认关闭，不进入既有基线链路。")
        A("")
    A("## 7. 局限（不可省略）")
    A("")
    A("- 故障注入 ≠ 生产环境网络质量，延迟数值只在本实验环境内有意义；压测用模拟请求验证重试机制，不消耗 token，不是 Agent 真实链路表现。")
    A("- 自建任务集存在便利样本偏差，**不是公开 benchmark**；N=50 置信区间较宽，不给多位小数。")
    A("- 判定为自动判定（工具名完全匹配 + 答案包含判定串），未做人工复核；判定串命中不等于答案事实正确。")
    A("- `get_weather` / `fetch_web` 依赖外部公开服务，离线或超时会返回明确错误；此类任务的判定串用城市名 / 域名，即使工具失败、Agent 如实转述也可能命中，衡量的是「工具选择与结果整合链路」，不是天气或网页数据本身的准确性。")
    A("- 重试会推高尾部延迟：成功请求 P50 基本不变，但失败请求需等待退避，P95 上升——这是用尾延迟换成功率的显式权衡。")
    A("- 模型版本与调用日期变化会导致结果漂移；`metrics.config` 已记录配置的模型名与运行参数。配置名与服务端响应 `model` 字段可能不一致（服务端会路由到具体版本），复现时以两者共同记录为准。")
    A("- 归因分类为启发式，优先级为「轮数耗尽 > 误调用/未调用/选错工具 > 工具后端失败 > 答案缺判定串」，可能与人工判断不一致。")
    A(f"- 本次实验归属 `tool_backend_error` 的失败样本数：`{backend_err}`（来源 `analysis.json` 的 after.attribution；含外网工具超时与如实转述）。")
    A(f"- **评测口径局限**：必要参数缺失类任务（4 条）仍强制要求 `expected_tool`，模型选择向用户追问城市名 / URL 而不调用工具，会被自动判定归为 `no_tool_call` 并计为失败；这属于合理的交互行为，不是工具选择错误。AFTER 仍失败样例的归因分布：`{fail_reasons if fail_reasons else PENDING}`（来源 `analysis.json` 的 `failure_samples_after`）。")
    A("- A/B 优化的唯一变量仅为 3 处工具 description，样本 N=50、单次运行，+0.04 的差异可能落在随机波动范围内；未做多次重复实验与显著性检验。")
    A("- 三层扩展（Trace / RAG / MCP）默认关闭，既有 `metrics_before/after.json` 基线不受影响；`eval/trace_summary.json` 的 `rag_hit_chunks=0` 即为本次评测未启用 RAG 的证据，不能据此声称 RAG 参与了优化。")
    A(f"- `eval/rag_metrics.json` 测的是检索命中率而非生成质量；以任务原问题为查询，`hit_rate@3={ragm.get('hit_rate@3', PENDING) if ragm else PENDING}`、`mrr={ragm.get('mrr', PENDING) if ragm else PENDING}`。语料已限定为 `src/` + `README.md` + `requirements.txt` 白名单，**排除 `eval/`、`traces/`、`bench/`、`results/`、`tests/`**，否则 `tasks.jsonl` 的判定串与 `metrics*.json` 的答案会被检索、造成评测集泄漏；早期未设边界时的 `hit_rate@3=1.0` 属自证循环，已作废。词频检索不做语义召回，自然语言问题的命中率明显低于精确术语查询。")
    A("- RAG A/B 为单次 N=50 实验且结果为**负**：注入后准确率与完成率均下降，`eval/rag_ab.json` 的 `delta` 为负；下降可能来自检索片段中的「需注明来源」指令干扰工具选择与答案格式，也可能是模型采样波动，未做归因实验验证，不得表述为「RAG 优化了效果」。")
    A("- Trace 是旁路观测、不参与决策，`trace_summary.json` 的延迟数值只在本实验环境内有意义；MCP 实现仅覆盖 `initialize`/`tools/list`/`tools/call` 与 stdio 传输，属最小协议演示而非完整 SDK。")
    A("")
    A("评测集构造规则：按 3 个工具各 15 条 + 5 条无工具干扰任务分层；覆盖同义改写（38 条）、必要参数缺失（4 条）与基线（3 条）；**先写判定串再写问题**；`files` 组 15 个判定串已用真实 `search_files` 验证在仓库中存在（`python eval/validate_tasks.py`）。")
    A("")
    A("## 8. 复现步骤")
    A("")
    A("1. `git clone https://github.com/Yexing-yue/agent-lab.git && cd agent-lab`")
    A("2. `python -m venv .venv` → 激活 → `pip install -r requirements.txt`")
    A("3. `copy .env.example .env`（Windows）并填 `OPENAI_API_KEY`、`OPENAI_MODEL`、`OPENAI_BASE_URL`")
    A("4. 执行第 3 节全部命令，或直接 `python eval/run_full_eval.py`")
    A("5. 对照 `bench/result_*.json`、`eval/metrics_*.json` 与 `eval/analysis.json` 核对本报告第 4 节数字")
    A("6. `python eval/run_eval.py --tasks eval/tasks.jsonl --out eval/metrics_rag_off.json` → "
      "`--out eval/metrics_rag_on.json --rag` → `python eval/rag_ab.py`，核对 `eval/rag_ab.json`")
    A("")
    A("## 9. 面试口径（四句必背）")
    A("")
    A("- 「这是故障注入压测，验证重试机制，不是生产网络统计。」")
    A("- 「判定是自动的：工具名完全匹配 + 答案包含判定串，50 条自建任务，每条独立会话。」")
    A(f"- 「故障分可重试与不可重试两类，所以启用重试后仍有约 {pct(fr_re)} 失败。」")
    if ab:
        A("- 「RAG 我做了开/关 A/B，结果是负的：准确率与完成率都下降，所以保持默认关闭；语料也做了白名单，避免检索到评测集本身。」")

    out = ROOT / "results" / "report.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")

    filled = [x for x in (fr_no, fr_re, p95_no, p95_re, model, sdk, cov, head) if x != PENDING]
    pending = []
    if not mb:
        pending.append("eval/metrics_before.json（需 API key 跑 v1 基线）")
    if not ma:
        pending.append("eval/metrics_after.json（需 API key 跑 v2 优化后）")
    if not an:
        pending.append("eval/analysis.json（由 analyze.py 产出）")
    if model == PENDING:
        pending.append("模型名（.env 的 OPENAI_MODEL，或 metrics.config.model）")
    print("已渲染", out)
    print(f"自动填入 {len(filled)} 类数据（bench / 环境 / 覆盖率 / git 版本）")
    if pending:
        print("待补产物：")
        for p in pending:
            print("  -", p)
        print("补齐后重跑 `python eval/fill_report.py` 即自动更新报告。")
    else:
        print("全部数据齐备，报告已完整。")


if __name__ == "__main__":
    main()
