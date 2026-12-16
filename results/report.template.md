# 实验报告模板（复制为 report.md 后填写）

> ⚠️ 所有 `[ ]` 处必须替换为**脚本真实输出**。不要手填、不要估算、不要从别处抄数字。
> 第 7 节「局限」不能省。主动写局限是工程成熟度的信号，也是面试追问时最稳妥的落点。

## 1. 目的

一句话说明本次实验验证什么（例：验证指数退避重试对请求成功率的容错效果，并在自建任务集上评测工具调用闭环）。

## 2. 环境

- Python：`[ 3.11.x ]`
- 模型 / 版本：`[ 名称 + 版本，从 .env 的 OPENAI_MODEL 抄 ]`
- SDK：`openai [ x.y.z ]`
- 操作系统：`[ ]`
- 实验日期：`[ YYYY-MM-DD ]`
- 代码版本：`git rev-parse --short HEAD` → `[ ]`

## 3. 复现命令

逐条粘贴 README 第 4 节的命令，**包含全部参数与 seed**：

```
pytest -q --cov=src --cov-report=term-missing
python bench/run_bench.py --mode no_retry --rounds 200 --fail-rate 0.12 --seed 42 --out-dir bench
python bench/run_bench.py --mode retry    --rounds 200 --fail-rate 0.12 --seed 42 --out-dir bench
python eval/run_eval.py --tasks eval/tasks.jsonl --out eval/metrics.json
```

## 4. 原始输出

粘贴三个 JSON 的关键字段，不要只贴结论：

| 指标 | no_retry | retry |
|---|---|---|
| success / rounds | `[ ]` | `[ ]` |
| failure_rate | `[ ]` | `[ ]` |
| permanent_failures | `[ ]` | `[ ]` |
| transient_failures_unresolved | `[ ]` | `[ ]` |
| total_retry_attempts | `[ ]` | `[ ]` |
| p50 / p95 latency (s) | `[ ]` | `[ ]` |

评测：`task_count=[ ]`、`tool_selection_accuracy=[ ]`、`task_completion_rate=[ ]`、`avg_rounds=[ ]`。

## 5. 判定口径

- 故障注入定义：`--fail-rate`、`--recoverable-ratio`、`--max-retries` 的实际取值与含义；
- transient / permanent 的划分标准，以及为什么启用重试后失败率**不为 0**；
- 两组共享同一份预生成故障序列、唯一变量是重试开关（说明 A/B 可比性）；
- `solved` 判定规则：工具名完全匹配 + 答案包含 `expected_answer_contains`（大小写不敏感）；
- 是否为自动判定、是否做人工复核（如实写）；
- 分位数算法与延迟是否含退避等待、是否含首 token 时间。

## 6. 结论

一句话，带数字，不超过 2 行。例：
「注入 12% 请求故障的 200 轮压测中，启用指数退避重试后失败率由 [A]% 降至 [B]%（同 seed、故障注入而非生产统计）。」

## 7. 局限（不可省略）

- 故障注入 ≠ 生产环境网络质量，延迟数值只在本实验环境内有意义；
- 自建任务集存在便利样本偏差，**不是公开 benchmark**；N=50 置信区间较宽，不给多位小数；
- 评测为自动判定，未做人工复核；构造规则见下方；
- 模型版本与调用日期变化会导致结果漂移；
- `[ 其他本次实验的已知不足，例如某工具后端偶发超时 ]`。

评测集构造规则：按 3 个工具各 15 条 + 5 条干扰/无工具任务分层；覆盖同义改写与必要参数缺失两类；先写判定串再写问题。

## 8. 复现步骤

从 `git clone` 到看到同样数字的 5 步：

1. `[ ]`
2. `[ ]`
3. `[ ]`
4. `[ ]`
5. `[ ]`

## 9. 面试口径（三句必背）

- 「这是故障注入压测，验证重试机制，不是生产网络统计。」
- 「判定是自动的：工具名完全匹配 + 答案包含判定串，N 条自建任务。」
- 「故障分可重试与不可重试两类，所以启用重试后仍有约 [B]% 失败。」
