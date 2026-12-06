# agent-lab

> **状态：在研（WIP）** — 个人学习与实践仓库，用于构建「带工具调用的多轮对话 Agent」，并配套一套**可复现的测量系统**。

---

## ⚠️ 请先读这一段

1. **本仓库当前不包含任何实测结果。** `eval/metrics.json`、`bench/result_*.json`、`results/report.md` 需要由本人在本地运行脚本后生成，再提交到仓库。仓库内没有预置数字文件，也没有任何可被误当作实测值的占位数据。
2. **`eval/tasks.sample.jsonl` 只是格式样例（5 条）**，不能用来产出写进简历的数字。正式评测集需按下方「评测集构造规则」自建 50 条，另存为 `eval/tasks.jsonl`。
3. **任何写进简历的数字，必须来自本仓库脚本的一次真实运行**，并且能在面试时 30 秒内用相同命令、相同随机种子复现。故障注入压测的骨架演示输出（如 13.5% → 2.0%）只用于验证流程，**不能当作自己 Agent 的实测值**。
4. `src/` 是可读、可改的**最小骨架**，不是「已完成的产品」。推送前请逐文件读懂；讲不清的代码不要留在公开仓库里——面试官会打开它。

---

## 1. 这个项目做什么

一个基于 Function Calling 的多轮对话 Agent：用户提问 → 模型选择工具 → 执行工具 → 结果回灌上下文 → 模型整合输出。配套三类工程能力，各自对应一组可测指标：

| 能力 | 实现位置 | 可测指标 |
|---|---|---|
| 流式输出、超时、指数退避重试 | `src/client.py` | 故障注入 A/B 失败率、P50/P95 延迟 |
| 会话历史持久化 | `src/session.py` | 单测覆盖、多轮上下文保持 |
| 工具注册与调用闭环 | `src/tools.py` / `src/agent.py` | 工具选择准确率、任务完成率、平均轮数 |

**技术选型**：Python 3.11+、`openai` SDK（通过 `OPENAI_BASE_URL` 切换 OpenAI / DeepSeek 等兼容接口）、`pydantic`、`pytest`。工具后端使用标准库 `urllib` / `os.walk`，不引入额外网络依赖。

---

## 2. 目录结构

```
agent-lab/
├── README.md                  # 本文件
├── requirements.txt
├── .env.example               # 只放键名，不含真实密钥
├── .gitignore
├── src/
│   ├── config.py              # 配置加载；缺 API key 直接报错
│   ├── client.py              # 流式 / 超时 / 指数退避重试
│   ├── session.py             # JSON 文件会话持久化
│   ├── tools.py               # 3 个工具的 Schema 与实现
│   ├── agent.py               # 主循环 + answer(question) 评测接口
│   └── __main__.py            # CLI 单次提问
├── eval/
│   ├── tasks.sample.jsonl     # 5 条格式样例（不可用于产出简历数字）
│   └── run_eval.py            # 产出 metrics.json
├── bench/
│   └── run_bench.py           # 故障注入 A/B 压测，产出 result_*.json
├── tests/                     # 不依赖网络与密钥的单元测试
├── results/
│   └── report.template.md     # 实验报告模板
└── .github/workflows/ci.yml   # pytest CI
```

---

## 3. Quick Start

```bash
git clone https://github.com/Yexing-yue/agent-lab.git
cd agent-lab
python -m venv .venv
# Windows: .venv\Scripts\activate     Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env          # Windows: copy .env.example .env
# 编辑 .env，填入 OPENAI_API_KEY 与实际使用的模型 / base_url

python -m src "成都今天天气怎么样？"
```

未配置 `OPENAI_API_KEY` 时，程序会**直接报错退出**，不会返回任何模拟答案。这是刻意设计：评测数字必须来自真实 Agent 的运行。

---

## 4. 复现命令（写进 results/report.md）

在仓库根目录执行：

```bash
# 1) 单元测试与覆盖率
pytest -q --cov=src --cov-report=term-missing

# 2) 故障注入 A/B 压测：两次命令仅 --mode 不同，seed 必须相同
python bench/run_bench.py --mode no_retry --rounds 200 --fail-rate 0.12 --seed 42 --out-dir bench
python bench/run_bench.py --mode retry    --rounds 200 --fail-rate 0.12 --seed 42 --out-dir bench

# 3) 自建评测集（先把 tasks.sample.jsonl 扩充为 eval/tasks.jsonl）
python eval/run_eval.py --tasks eval/tasks.jsonl --out eval/metrics.json
```

产物：`eval/metrics.json`、`bench/result_no_retry.json`、`bench/result_retry.json`。**这三个文件需要你本人运行后生成并提交**，仓库初始状态不含它们。

---

## 5. 指标定义与口径

| # | 指标 | 定义 | 简历句式 |
|---|---|---|---|
| 1 | 评测集规模 N | `eval/tasks.jsonl` 有效行数 | 在 N 条自建任务集上评测 |
| 2 | 工具选择准确率 | 工具名与 `expected_tool` 完全匹配数 / N | 工具选择准确率 X%（自动判定） |
| 3 | 任务完成率 | 工具选对且答案包含 `expected_answer_contains` / N | 任务完成率 X%（自动判定） |
| 4 | 平均 / 最大轮数 | 每任务对话轮数的均值与上限 | 平均 X 轮完成 |
| 5 | 失败率 A/B | 同 seed、同轮数、同故障率，唯一变量为重试开关 | 注入 12% 请求故障的压测下，失败率由 A% 降至 B% |
| 6 | 延迟 P50 / P95 | 单次任务端到端耗时分位数（含退避等待） | P50 X s / P95 Y s |
| 7 | 测试覆盖率 | `pytest-cov` 行覆盖率 | 测试覆盖率 X% |

**四条口径纪律**（必须写进 `results/report.md`）：

- A/B 严格可比：相同 seed、rounds、fail-rate，唯一变量是重试开关；压测脚本用「预生成共享故障序列」实现。
- **故障注入 ≠ 生产网络**：简历里必须带括号写明「注入 X% 请求故障的压测」，不能写成「线上失败率下降」。
- **自动判定 ≠ 人工评测**：报告写明判定规则；被问「有没有人工复核」时如实回答。
- 小样本不给过多有效数字：N=50 写 86% 即可，不要写 86.37%；记录模型名称、版本与实验日期。

### 评测集构造规则

按 3 个工具各 15 条 + 5 条干扰/无工具任务分层；问题表述覆盖同义改写与必要参数缺失两类；**先写判定串再写问题**，避免「照着答案编问题」。构造规则与便利样本偏差要写进报告第 7 节「局限」。

---

## 6. 已知局限（面试主动讲）

- `get_weather` / `fetch_web` 依赖外部公开服务，离线或超时会返回明确错误；评测应在网络稳定时运行并记录失败样本。
- 自建评测集存在便利样本偏差，只能称「自建任务集」，**不能称「标准 benchmark」**。
- 故障注入不代表生产环境网络质量；延迟数值只在本实验环境内有意义。
- 重试会推高尾部延迟：成功请求 P50 不变，但失败请求需等待退避，P95 上升——这是用尾延迟换成功率的显式权衡。
- N=50 置信区间较宽，模型版本与调用日期变化会使结果漂移。

---

## 7. 安全

`.env` 已在 `.gitignore` 中，**真实 API Key 绝不入库**；仓库只提交 `.env.example`（键名 + 占位值）。若曾误提交密钥，应立即在服务商侧吊销并轮换。

## License

MIT
