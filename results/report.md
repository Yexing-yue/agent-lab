# 实验报告：故障注入容错效果与工具调用闭环评测

> 本文件由 `python eval/fill_report.py` 从真实产物自动渲染，数字不经人手填写。
> `[待运行 eval 后填入]` 表示该项依赖尚未跑通的评测链路；跑完后重跑本脚本即自动补齐。

## 1. 目的

验证指数退避重试在注入故障下的容错效果，并在自建任务集上评测 Function Calling 工具调用闭环；通过失败归因与工具描述 A/B 优化，检验「改了什么、是否变好」。

## 2. 环境

- Python：`3.13.14`
- 模型 / 版本：`deepseek-chat`
- SDK：`openai 1.109.1`
- 操作系统：`Windows-11-10.0.26300-SP0`
- 实验日期：`2026-12-19`（取产物最新时间戳）
- 代码版本：`git rev-parse --short HEAD` → `e10fa98`
- 单测行覆盖率：`71%`（`python -m coverage report`）

## 3. 复现命令

```
pytest -q --cov=src --cov-report=term-missing
python bench/run_bench.py --mode no_retry --rounds 200 --fail-rate 0.12 --seed 42 --out-dir bench
python bench/run_bench.py --mode retry    --rounds 200 --fail-rate 0.12 --seed 42 --out-dir bench
python eval/validate_tasks.py
python eval/apply_description.py --version v1
python eval/run_eval.py --tasks eval/tasks.jsonl --out eval/metrics_before.json
python eval/apply_description.py --version v2
python eval/run_eval.py --tasks eval/tasks.jsonl --out eval/metrics_after.json
python eval/analyze.py
python eval/fill_report.py
```

## 4. 原始输出

来源：`bench/result_no_retry.json`、`bench/result_retry.json`。

| 指标 | no_retry | retry |
|---|---|---|
| success / rounds | `173 / 200` | `196 / 200` |
| failure_rate | `0.135` | `0.02` |
| permanent_failures | `4` | `4` |
| transient_failures_unresolved | `23` | `0` |
| total_retry_attempts | `0` | `28` |
| p50 / p95 latency (s) | `0.0025 / 0.0027` | `0.0025 / 0.0108` |

评测（来源 `eval/metrics_before.json`、`eval/metrics_after.json` 的 `metrics`）：

| 指标 | before (v1) | after (v2) |
|---|---|---|
| task_count | `50` | `50` |
| tool_selection_accuracy | `0.94` | `0.94` |
| task_completion_rate | `0.9` | `0.94` |
| avg_rounds | `1.84` | `1.84` |

归因（来源 `eval/analysis.json`）：`fixed=2 条，回退=0 条；减少最多的失败类别：answer_missing_keyword（-2）`

## 5. 判定口径

- 故障注入定义：`--fail-rate 0.12`、`--recoverable-ratio 0.8`、`--max-retries 2`、`--base-delay 0.005`、`--seed 42`；故障由 `make_first_faults` 预生成，重试子尝试故障由 `(seed, round_id, attempt)` 确定性派生。
- transient 为 `TimeoutError`（可重试），permanent 为 `ValueError`（不可重试）；启用重试后失败率**不为 0**，因为 permanent 故障与重试次数耗尽仍会失败，把 `permanent_failures` 与 `transient_failures_unresolved` 分开记录即可解释。
- 两组共享同一份预生成首次故障序列，唯一变量是 `--mode`（重试开关），保证 A/B 可比。
- `solved` 判定规则：`actual_tool == expected_tool`，且最终答案（大小写不敏感）包含 `expected_answer_contains`；无工具任务 `expected_tool` 为 null。
- **自动判定，未做人工复核**；`eval/analyze.py` 的失败归因是基于答案文本关键词的启发式分类，同样未人工逐条复核。
- 分位数算法：`quantile()` 取 `idx = round(q * (n-1))` 的升序分位数；延迟为单次任务端到端耗时，含退避等待；本压测是模拟请求，不含首 token 时间，也不代表真实模型调用延迟。
- 评测每条任务使用独立临时 `Session`，仅含 system prompt 与本任务问题，避免上下文累积影响工具选择。

## 6. 结论

「注入 12% 请求故障的 200 轮压测中，启用指数退避重试后失败率由 13.5% 降至 2.0%（同 seed、故障注入而非生产统计），代价为 P95 上升约 4.0 倍；在 50 条自建任务集上，优化工具描述后 task_completion_rate 由 `0.9` 提升至 `0.94`（+0.04）；tool_selection_accuracy 持平（`0.94`）、avg_rounds 持平（`1.84`）（自动判定、非公开 benchmark）。」

**RAG A/B（负结果，不得改写为提升）**：RAG 开/关唯一变量 A/B（50 条）：tool_selection_accuracy `0.96` → `0.92`（-0.04）、task_completion_rate `0.94` → `0.92`（-0.02）。RAG 注入在本实验中使指标下降：tool_selection_accuracy -0.0400、task_completion_rate -0.0200（不得表述为提升） 依据该结果，RAG 注入保持默认关闭，不进入既有基线链路。

## 7. 局限（不可省略）

- 故障注入 ≠ 生产环境网络质量，延迟数值只在本实验环境内有意义；压测用模拟请求验证重试机制，不消耗 token，不是 Agent 真实链路表现。
- 自建任务集存在便利样本偏差，**不是公开 benchmark**；N=50 置信区间较宽，不给多位小数。
- 判定为自动判定（工具名完全匹配 + 答案包含判定串），未做人工复核；判定串命中不等于答案事实正确。
- `get_weather` / `fetch_web` 依赖外部公开服务，离线或超时会返回明确错误；此类任务的判定串用城市名 / 域名，即使工具失败、Agent 如实转述也可能命中，衡量的是「工具选择与结果整合链路」，不是天气或网页数据本身的准确性。
- 重试会推高尾部延迟：成功请求 P50 基本不变，但失败请求需等待退避，P95 上升——这是用尾延迟换成功率的显式权衡。
- 模型版本与调用日期变化会导致结果漂移；`metrics.config` 已记录配置的模型名与运行参数。配置名与服务端响应 `model` 字段可能不一致（服务端会路由到具体版本），复现时以两者共同记录为准。
- 归因分类为启发式，优先级为「轮数耗尽 > 误调用/未调用/选错工具 > 工具后端失败 > 答案缺判定串」，可能与人工判断不一致。
- 本次实验归属 `tool_backend_error` 的失败样本数：`0`（来源 `analysis.json` 的 after.attribution；含外网工具超时与如实转述）。
- **评测口径局限**：必要参数缺失类任务（4 条）仍强制要求 `expected_tool`，模型选择向用户追问城市名 / URL 而不调用工具，会被自动判定归为 `no_tool_call` 并计为失败；这属于合理的交互行为，不是工具选择错误。AFTER 仍失败样例的归因分布：`{'no_tool_call': 3}`（来源 `analysis.json` 的 `failure_samples_after`）。
- A/B 优化的唯一变量仅为 3 处工具 description，样本 N=50、单次运行，+0.04 的差异可能落在随机波动范围内；未做多次重复实验与显著性检验。
- 三层扩展（Trace / RAG / MCP）默认关闭，既有 `metrics_before/after.json` 基线不受影响；`eval/trace_summary.json` 的 `rag_hit_chunks=0` 即为本次评测未启用 RAG 的证据，不能据此声称 RAG 参与了优化。
- `eval/rag_metrics.json` 测的是检索命中率而非生成质量；以任务原问题为查询，`hit_rate@3=0.2667`、`mrr=0.1556`。语料已限定为 `src/` + `README.md` + `requirements.txt` 白名单，**排除 `eval/`、`traces/`、`bench/`、`results/`、`tests/`**，否则 `tasks.jsonl` 的判定串与 `metrics*.json` 的答案会被检索、造成评测集泄漏；早期未设边界时的 `hit_rate@3=1.0` 属自证循环，已作废。词频检索不做语义召回，自然语言问题的命中率明显低于精确术语查询。
- RAG A/B 为单次 N=50 实验且结果为**负**：注入后准确率与完成率均下降，`eval/rag_ab.json` 的 `delta` 为负；下降可能来自检索片段中的「需注明来源」指令干扰工具选择与答案格式，也可能是模型采样波动，未做归因实验验证，不得表述为「RAG 优化了效果」。
- Trace 是旁路观测、不参与决策，`trace_summary.json` 的延迟数值只在本实验环境内有意义；MCP 实现仅覆盖 `initialize`/`tools/list`/`tools/call` 与 stdio 传输，属最小协议演示而非完整 SDK。

评测集构造规则：按 3 个工具各 15 条 + 5 条无工具干扰任务分层；覆盖同义改写（38 条）、必要参数缺失（4 条）与基线（3 条）；**先写判定串再写问题**；`files` 组 15 个判定串已用真实 `search_files` 验证在仓库中存在（`python eval/validate_tasks.py`）。

## 8. 复现步骤

1. `git clone https://github.com/Yexing-yue/agent-lab.git && cd agent-lab`
2. `python -m venv .venv` → 激活 → `pip install -r requirements.txt`
3. `copy .env.example .env`（Windows）并填 `OPENAI_API_KEY`、`OPENAI_MODEL`、`OPENAI_BASE_URL`
4. 执行第 3 节全部命令，或直接 `python eval/run_full_eval.py`
5. 对照 `bench/result_*.json`、`eval/metrics_*.json` 与 `eval/analysis.json` 核对本报告第 4 节数字
6. `python eval/run_eval.py --tasks eval/tasks.jsonl --out eval/metrics_rag_off.json` → `--out eval/metrics_rag_on.json --rag` → `python eval/rag_ab.py`，核对 `eval/rag_ab.json`

## 9. 面试口径（四句必背）

- 「这是故障注入压测，验证重试机制，不是生产网络统计。」
- 「判定是自动的：工具名完全匹配 + 答案包含判定串，50 条自建任务，每条独立会话。」
- 「故障分可重试与不可重试两类，所以启用重试后仍有约 2.0% 失败。」
- 「RAG 我做了开/关 A/B，结果是负的：准确率与完成率都下降，所以保持默认关闭；语料也做了白名单，避免检索到评测集本身。」
