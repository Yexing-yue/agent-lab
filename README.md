# agent-lab

> **状态**：个人学习与实践仓库，用于构建「带工具调用的多轮对话 Agent」并配套一套**可复现的测量系统**。评测工具链、50 条自建任务集与故障注入压测结果已就绪；模型评测与优化前后对比由 `python eval/run_full_eval.py` 产出（需配置 `OPENAI_API_KEY`）。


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
│   ├── agent.py               # 主循环 + answer(question) 评测接口（三层可插拔扩展）
│   ├── trace.py               # 观测层：JSONL 结构化事件流
│   ├── rag.py                 # 上下文层：本地切片 + 词频检索 + 片段回灌
│   ├── mcp.py                 # 协议层：最小 JSON-RPC / MCP 工具注册表与客户端
│   ├── mcp_server.py          # stdio 版 MCP 服务入口
│   └── __main__.py            # CLI 单次提问
├── eval/
│   ├── tasks.sample.jsonl     # 5 条格式样例（不可用于产出简历数字）
│   ├── tasks.jsonl            # 50 条自建任务集（3 工具各 15 + 5 条无工具干扰）
│   ├── validate_tasks.py      # 评测集体检：分层、变体、判定串真实性（只读）
│   ├── run_eval.py            # 产出 metrics.json；每条任务独立临时会话
│   ├── analyze.py             # 离线失败归因 + 优化前后对比
│   ├── apply_description.py   # 工具描述 v1/v2 切换，保证 A/B 唯一变量
│   ├── fill_report.py         # 从真实产物自动渲染 results/report.md
│   ├── run_full_eval.py       # 一键编排：体检→v1→v2→归因→报告（需 API key）
│   ├── rag_eval.py            # 离线测量 RAG 检索命中率 / MRR（零 token）
│   ├── rag_ab.py              # RAG 开/关唯一变量 A/B 离线对比（零 token）
│   ├── trace_report.py        # 离线统计 Trace 事件流（零 token）
│   ├── rag_metrics.json       # RAG 检索质量产物
│   ├── rag_ab.json            # RAG A/B 对比与诚实结论产物
│   ├── metrics_rag_off.json   # A/B 关闭组（真实模型调用）
│   ├── metrics_rag_on.json    # A/B 开启组（真实模型调用）
│   └── trace_summary.json     # Trace 观测指标产物
├── bench/
│   └── run_bench.py           # 故障注入 A/B 压测，产出 result_*.json
├── tests/                     # 不依赖网络与密钥的单元测试
├── results/
│   ├── report.template.md     # 实验报告模板
│   ├── report.md              # 由 fill_report.py 渲染的实验报告
│   └── coverage.txt           # pytest-cov 覆盖率产物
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

未配置 `OPENAI_API_KEY` 时，程序会**直接报错退出**。

---

## 4. 复现命令

在仓库根目录执行：

```bash
# 1) 单元测试与覆盖率
pytest -q --cov=src --cov-report=term-missing

# 2) 故障注入 A/B 压测：两次命令仅 --mode 不同，seed 必须相同
python bench/run_bench.py --mode no_retry --rounds 200 --fail-rate 0.12 --seed 42 --out-dir bench
python bench/run_bench.py --mode retry    --rounds 200 --fail-rate 0.12 --seed 42 --out-dir bench

# 3) 自建评测集（先把 tasks.sample.jsonl 扩充为 eval/tasks.jsonl）
python eval/run_eval.py --tasks eval/tasks.jsonl --out eval/metrics.json

# 4) 评测集体检与离线归因（不消耗 token，运行评测后可用）
python eval/validate_tasks.py
python eval/analyze.py --single eval/metrics.json

# 5) 一键完整评测 + 自动渲染报告（需 API key，见第 8 节）
python eval/run_full_eval.py
python eval/fill_report.py

# 6) 三层扩展的离线测量（不需密钥、不消耗 token，见第 9 节）
python eval/rag_eval.py --out eval/rag_metrics.json
python eval/trace_report.py --trace-dir traces --out eval/trace_summary.json

# 7) 真实运行并生成 Trace 事件流（需 API key）
python eval/run_eval.py --tasks eval/tasks.jsonl --out eval/metrics_traced.json --trace-dir traces

# 8) RAG 开/关唯一变量 A/B（需 API key，两条各 50 次调用）
python eval/run_eval.py --tasks eval/tasks.jsonl --out eval/metrics_rag_off.json
python eval/run_eval.py --tasks eval/tasks.jsonl --out eval/metrics_rag_on.json --rag
python eval/rag_ab.py
```

产物：`bench/result_no_retry.json`、`bench/result_retry.json`、`eval/metrics_before.json`、`eval/metrics_after.json`、`eval/analysis.json`、`results/report.md`、`results/coverage.txt`。**指标类文件需要运行后生成并提交**，仓库初始状态不含它们；`fill_report.py` 会从这些真实产物渲染报告，缺失项自动留占位，不会手填数字。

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

**四条口径纪律** ：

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

---

## 8. 评测归因与 A/B 优化流程

指标回答「做得怎么样」，归因回答「为什么」，优化前后对比回答「改了什么、是否变好」。本仓库把后两件事拆成不消耗 token 的离线步骤：

```bash
# 0) 评测集体检（只读：分层、变体覆盖、判定串是否真实存在于仓库）
python eval/validate_tasks.py

# 1) 基线：工具描述 v1 → 产出基线指标
python eval/apply_description.py --version v1
python eval/run_eval.py --tasks eval/tasks.jsonl --out eval/metrics_before.json

# 2) 唯一变量切换：只改 3 处 description，其余代码不动
python eval/apply_description.py --version v2
git diff src/tools.py          # 确认 diff 中只有 description
python eval/run_eval.py --tasks eval/tasks.jsonl --out eval/metrics_after.json

# 3) 离线归因 + 前后对比（不调用模型）
python eval/analyze.py --before eval/metrics_before.json --after eval/metrics_after.json
```

要点：

- `run_eval.py` 为每条任务创建独立临时 `Session`，避免 N 条任务共享 `.sessions/default.json` 导致上下文累积、结果不可复现；`per_task` 记录 `actual_tool / rounds / answer`，供归因复盘。
- `apply_description.py --show` 可查看当前版本并随时回滚，保证 A/B 唯一变量可复现。
- `analyze.py` 的归因是基于自动判定与答案文本关键词的**启发式分类**，未做人工逐条复核，报告需如实说明。
- **口径纪律**：`analysis.json` 是归因产物，不是指标来源；简历与报告中的数字只引用 `metrics_*.json` 与 `bench/result_*.json`。

### 报告自动填数与产物清单

`results/report.md` 由 `python eval/fill_report.py` 渲染：只读 `bench/result_*.json`、`eval/metrics_*.json`、`eval/analysis.json`、`coverage report`、环境与 git 版本；缺失数据统一写 `[待运行 eval 后填入]` 并打印待补清单。跑完评测后重跑一次即自动补齐，**任何数字都不经人手填写**。

| 产物 | 生成方式 |
|---|---|
| `bench/result_no_retry.json`、`bench/result_retry.json` | 第 4 节两条压测命令（不需密钥） |
| `results/coverage.txt` | `python -m coverage report > results/coverage.txt` |
| `eval/metrics_before.json`、`eval/metrics_after.json` | `run_full_eval.py` 第 3、5 步（真实模型调用） |
| `eval/analysis.json` | `analyze.py` 离线归因 |
| `eval/rag_metrics.json` | `rag_eval.py` 离线检索命中率测量（零 token） |
| `eval/trace_summary.json` | `trace_report.py` 离线统计 Trace 事件流（零 token） |
| `eval/metrics_rag_off.json`、`eval/metrics_rag_on.json` | `run_eval.py` 两次真实模型调用（第 3 节第 8 组命令） |
| `eval/rag_ab.json` | `rag_ab.py` 离线唯一变量对比（零 token） |
| `results/report.md` | `fill_report.py` 自动渲染 |

密钥只从环境变量 / `.env` 读取，`.env` 已被忽略；评测脚本缺 key 时直接退出，不产出模拟数据。

---

## 9. 三层扩展：Trace / RAG / MCP

三者改的是链路的**不同层**，主循环逻辑一行未变。`answer()` 新增四个可缺省参数：`trace` / `retriever` / `tool_schemas` / `tool_dispatch`，**不传时与扩展前逐行等价**，由 `tests/test_integration.py::test_default_behavior_unchanged` 验证，保证既有 `metrics_before/after.json` 基线仍可比。

| 层 | 模块 | 改的是什么 | 面试说法 |
|---|---|---|---|
| 观测层 | `src/trace.py` | 旁路只读，把每轮事件写成 JSONL | 让归因从「猜答案文本」变成「读结构化事件」；ReAct 的可观测性落地 |
| 上下文层 | `src/rag.py` | 请求**前**把检索片段拼进 `messages` | RAG 不是给模型加知识，是改这一次请求的上下文；与 Function Calling 分属两层 |
| 协议层 | `src/mcp.py` | 工具清单与调用改走 JSON-RPC | MCP 是协议层，不影响闭环逻辑；不能说「用了 MCP 所以更聪明」 |

### Trace（观测层）

六类事件：`run_start` / `rag` / `llm_request` / `llm_response` / `tool_execution` / `run_end`。不记录 api_key，`messages` 只记条数摘要。`eval/trace_report.py` 统计工具失败率、LLM 与工具各自的 P50/P95、达到轮数上限的任务数——这些是 `analyze.py` 靠答案文本无法回答的。

```bash
python eval/run_eval.py --tasks eval/tasks.jsonl --out eval/metrics_traced.json --trace-dir traces
python eval/trace_report.py --trace-dir traces --out eval/trace_summary.json
```

`traces/` 是运行产物（已忽略），只提交汇总 `eval/trace_summary.json`。

### RAG（上下文层）

`LocalRetriever` 按固定行数切块，中文按字、英文数字按词切 token，用 idf 加权词频打分（BM25 简化形式），`build_context()` 拼出带 `[来源 path#chunkN]` 标注的上下文。零 embedding 调用、零向量库、完全可复现；`eval/rag_eval.py` 用 15 个自建判定串自动测量 `hit_rate@k` 与 `mrr`，**不靠感觉评价检索质量**。

接入方式不是注册第 4 个工具，而是 `answer(..., retriever=LocalRetriever(root))` 在 `session.append("user", question)` 之前插入一条 `system` 消息。若兼容服务不接受多条 system 消息，可改为拼进 user 消息，闭合逻辑无需改动。

**语料边界（防评测集泄漏）**：`LocalRetriever` 默认只索引 `src/`、`README.md`、`requirements.txt`、`docs/` 白名单，绝不索引 `eval/`、`traces/`、`bench/`、`results/`、`tests/`。原因：`tasks.jsonl` 含判定串、`metrics*.json` 的 `per_task` 含真实答案、`traces/*.jsonl` 含完整事件流，若被检索，RAG 等于把答案送进 messages。由 `tests/test_rag.py::test_default_corpus_excludes_eval_artifacts` 锁住该边界。未设边界时 `hit_rate@3=1.0` 属自证循环，已作废。

### MCP（协议层）

手写最小 JSON-RPC 2.0，支持 `initialize` / `tools/list` / `tools/call`；`ToolRegistry` 把 `TOOL_SCHEMAS` 与 `dispatch` 包成协议资源，`MCPClient.openai_tools()` 再转回 OpenAI function calling 格式，由 `tests/test_mcp.py` 断言两者**完全一致**——这正是「协议层不改变发给模型的工具定义」的证据。

两种传输：`InProcessTransport`（零子进程，单测用）与 `StdioTransport`（真实启动 `python -m src.mcp_server` 子进程、按行收发 JSON-RPC）。

```bash
echo '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | python -m src.mcp_server
```

三层同时开启的端到端回环见 `tests/test_integration.py::test_three_layers_enabled`：注入假 LLMClient 跑完整主循环，不触网、不消耗 token，验证 RAG 片段注入、MCP 工具调用、Trace 事件序列与返回字段。

### 本层新增的口径局限（写进报告 / 面试主动讲）

- `rag_metrics.json` 测的是**检索命中率**，不是生成质量；以任务原问题为查询时 `hit_rate@3=0.2667`、`mrr=0.1556`（122 chunks），明显低于用精确术语作查询的 0.867，说明词频检索对自然语言问题召回有限，不能与公开 RAG benchmark 比较。
- 词频检索不做语义召回，同义改写命中率有限；换 embedding 检索需引入外部依赖并重新定义可复现口径。
- `trace_summary.json` 的延迟数值只在本实验环境内有意义；Trace 是旁路观测，不参与决策，因此不能据此声称「优化后更快」。
- MCP 实现只覆盖工具相关三类方法与 stdio 传输，未实现 resources / prompts / 鉴权，属最小协议演示而非完整 SDK。

---

## 10. RAG 开/关 A/B（负结果，不得改写为提升）

唯一变量：是否向 `answer()` 注入 `retriever`。`rag_ab.py` 会逐项校验两份 metrics 的 `task_count`、任务 id 序列、`task_source`、`config` 与 `rag_enabled` 标记，任一不同即拒绝出结论。

| 指标 | 关闭组 | 开启组 | 差值 |
|---|---|---|---|
| tool_selection_accuracy | 0.96 | 0.92 | −0.04 |
| task_completion_rate | 0.94 | 0.92 | −0.02 |
| avg_rounds | 1.86 | 1.84 | −0.02 |

`fixed=['T19']`、`regressed=['T15','T29']`。**结论：朴素 RAG 注入在本实验中降低了准确率与完成率**，因此保持默认关闭、不进入既有基线链路。可能原因是检索上下文里的「需注明来源」指令干扰工具选择与答案格式，也可能是模型采样波动——未做归因实验验证，如实记为未验证假设。

这是单次 N=50 自建任务集实验，未做重复与显著性检验；差值可能落在随机波动范围内。面试主动讲这个负结果，比声称「RAG 优化了效果」更稳：它证明会做唯一变量实验、会守语料边界、也不会把单次波动包装成结论。

## License

MIT
