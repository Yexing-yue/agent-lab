# results/

本目录**当前不包含任何实测结果**，只有 `report.template.md` 模板。

需要由本人在本地运行后生成并提交的文件：

| 文件 | 生成命令 | 说明 |
|---|---|---|
| `eval/metrics.json` | `python eval/run_eval.py --tasks eval/tasks.jsonl --out eval/metrics.json` | 任务完成率、工具选择准确率、轮数 |
| `bench/result_no_retry.json` | `python bench/run_bench.py --mode no_retry --rounds 200 --fail-rate 0.12 --seed 42 --out-dir bench` | A 组基线 |
| `bench/result_retry.json` | `python bench/run_bench.py --mode retry --rounds 200 --fail-rate 0.12 --seed 42 --out-dir bench` | B 组（唯一变量：重试开关） |
| `results/report.md` | 按 `report.template.md` 填写 | 口径、环境、原始输出、结论、局限 |

**纪律**：不要用骨架脚本的演示输出充当自己 Agent 的实测值；不要手填或估算任何数字；
每个数字都要对应一条含固定 seed 的复现命令。写进简历前，先确认自己能在 30 秒内现场重跑出同样结果。
