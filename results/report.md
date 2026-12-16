# 实验报告：故障注入容错效果与工具调用闭环评测

> ⚠️ **本文件是待填骨架**。所有 `[待填]` 必须替换为脚本真实输出，不要手填、不要估算、不要从别处抄数字。
> 填完后再提交；第 7 节「局限」不能省。主动写局限是工程成熟度的信号，也是面试追问时最稳妥的落点。

## 1. 目的

验证指数退避重试在注入故障下的容错效果，并在自建任务集上评测 Function Calling 工具调用闭环；通过失败归因与工具描述 A/B 优化，检验「改了什么、是否变好」。

## 2. 环境

- Python：`[待填：python --version]`
- 模型 / 版本：`[待填：抄 .env 的 OPENAI_MODEL；eval/metrics.json 的 metrics.config.model 也可核对]`
- SDK：`openai [待填：pip show openai | grep Version]`
- 操作系统：`[待填]`
- 实验日期：`[待填：YYYY-MM-DD]`
- 代码版本：`git rev-parse --short HEAD` → `[待填]`

## 3. 复现命令

逐条粘贴实际执行过的命令，**包含全部参数与 seed**：

```
pytest -q --cov=src --cov-report=term-missing
python bench/run_bench.py --mode no_retry --rounds 200 --fail-rate 0.12 --seed 42 --out-dir bench
python bench/run_bench.py --mode retry    --rounds 200 --fail-rate 0.12 --seed 42 --out-dir bench
python eval/validate_tasks.py
python eval/apply_description.py --version v1
python eval/run_eval.py --tasks eval/tasks.jsonl --out eval/metrics_before.json
python eval/apply_description.py --version v2
python eval/run_eval.py --tasks eval/tasks.jsonl --out eval/metrics_after.json
python eval/analyze.py --before eval/metrics_before.json --after eval/metrics_after.json
```

## 4. 原始输出

粘贴 JSON 关键字段，不要只贴结论。来源：`bench/result_no_retry.json`、`bench/result_retry.json`。

| 指标 | no_retry | retry |
|---|---|---|
| success / rounds | `[待填]` | `[待填]` |
| failure_rate | `[待填]` | `[待填]` |
| permanent_failures | `[待填]` | `[待填]` |
| transient_failures_unresolved | `[待填]` | `[待填]` |
| total_retry_attempts | `[待填]` | `[待填]` |
| p50 / p95 latency (s) | `[待填]` | `[待填]` |

评测（来源 `eval/metrics_before.json` 与 `eval/metrics_after.json` 的 `metrics`）：

| 指标 | before (v1) | after (v2) |
|---|---|---|
| task_count | `[待填]` | `[待填]` |
| tool_selection_accuracy | `[待填]` | `[待填]` |
| task_completion_rate | `[待填]` | `[待填]` |
| avg_rounds | `[待填]` | `[待填]` |

归因（来源 `eval/analysis.json`）：`[待填：delta_attribution 中减少最多的失败类别 + 固定/回退条数]`

## 5. 判定口径

- 故障注入定义：`--fail-rate 0.12`、`--recoverable-ratio 0.8`、`--max-retries 2`、`--base-delay 0.005`、`--seed 42`；故障由 `make_first_faults` 预生成，重试子尝试故障由 `(seed, round_id, attempt)` 确定性派生。
- transient 为 `TimeoutError`（可重试），permanent 为 `ValueError`（不可重试）；启用重试后失败率**不为 0**，因为 permanent 故障与重试次数耗尽仍会失败，把 `permanent_failures` 与 `transient_failures_unresolved` 分开记录即可解释。
- 两组共享同一份预生成首次故障序列，唯一变量是 `--mode`（重试开关），保证 A/B 可比。
- `solved` 判定规则：`actual_tool == expected_tool`，且最终答案（大小写不敏感）包含 `expected_answer_contains`；无工具任务 `expected_tool` 为 null。
- **自动判定，未做人工复核**；`eval/analyze.py` 的失败归因是基于答案文本关键词的启发式分类，同样未人工逐条复核。
- 分位数算法：`quantile()` 取 `idx = round(q * (n-1))` 的升序分位数；延迟为单次任务端到端耗时，含退避等待；本压测是模拟请求，不含首 token 时间，也不代表真实模型调用延迟。
- 评测每条任务使用独立临时 `Session`，仅含 system prompt 与本任务问题，避免上下文累积影响工具选择。

## 6. 结论

一句话，带数字，不超过 2 行。例：

「注入 12% 请求故障的 200 轮压测中，启用指数退避重试后失败率由 `[待填]`% 降至 `[待填]`%（同 seed、故障注入而非生产统计），代价为 P95 上升约 `[待填]` 倍；在 50 条自建任务集上，优化工具描述后工具选择准确率由 `[待填]`% 提升至 `[待填]`%。」

## 7. 局限（不可省略）

- 故障注入 ≠ 生产环境网络质量，延迟数值只在本实验环境内有意义；压测用模拟请求验证重试机制，不消耗 token，不是 Agent 真实链路表现。
- 自建任务集存在便利样本偏差，**不是公开 benchmark**；N=50 置信区间较宽，不给多位小数。
- 判定为自动判定（工具名完全匹配 + 答案包含判定串），未做人工复核；判定串命中不等于答案事实正确。
- `get_weather` / `fetch_web` 依赖外部公开服务，离线或超时会返回明确错误；此类任务的判定串用城市名 / 域名，即使工具失败、Agent 如实转述也可能命中，衡量的是「工具选择与结果整合链路」，不是天气或网页数据本身的准确性。`[待填：本次实验外网失败样本数]`
- 重试会推高尾部延迟：成功请求 P50 基本不变，但失败请求需等待退避，P95 上升——这是用尾延迟换成功率的显式权衡。
- 模型版本与调用日期变化会导致结果漂移；`metrics.config` 已记录模型名与运行参数以便复核。
- 归因分类为启发式，优先级为「轮数耗尽 > 误调用/未调用/选错工具 > 工具后端失败 > 答案缺判定串」，可能与人工判断不一致。
- `[待填：其他本次实验的已知不足]`

评测集构造规则：按 3 个工具各 15 条 + 5 条无工具干扰任务分层；覆盖同义改写（38 条）、必要参数缺失（4 条）与基线（3 条）；**先写判定串再写问题**；`files` 组 15 个判定串已用真实 `search_files` 验证在仓库中存在（`python eval/validate_tasks.py`）。

## 8. 复现步骤

从 `git clone` 到看到同样数字的 5 步：

1. `git clone https://github.com/Yexing-yue/agent-lab.git && cd agent-lab`
2. `python -m venv .venv` → 激活 → `pip install -r requirements.txt`
3. `copy .env.example .env`（Windows）并填 `OPENAI_API_KEY`、`OPENAI_MODEL`、`OPENAI_BASE_URL`
4. 执行第 3 节全部命令（bench 不需密钥；eval 需密钥）
5. 对照 `bench/result_*.json` 与 `eval/metrics_*.json` 核对本报告第 4 节数字

## 9. 面试口径（三句必背）

- 「这是故障注入压测，验证重试机制，不是生产网络统计。」
- 「判定是自动的：工具名完全匹配 + 答案包含判定串，50 条自建任务，每条独立会话。」
- 「故障分可重试与不可重试两类，所以启用重试后仍有约 `[待填]`% 失败。」
