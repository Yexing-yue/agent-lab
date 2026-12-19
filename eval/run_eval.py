# -*- coding: utf-8 -*-
"""
跑自建评测集，输出任务完成率 / 工具选择准确率 / 平均轮数。

前置：src/agent.py 的 answer(question, *, session=None, client=None)
      -> {"tool": str|None, "answer": str, "rounds": int}
      本脚本不会用 mock 生成结果；未接入真实 Agent 时直接报错退出，避免产出无效数字。

判定口径（必须写进 results/report.md）：
  - tool_hit：Agent 返回的工具名与 expected_tool 完全相同（无工具任务 expected_tool 为 null）；
  - solved：tool_hit 为真，且最终答案（大小写不敏感）包含 expected_answer_contains；
  - task_completion_rate = solved / 任务数；tool_selection_accuracy = tool_hit / 任务数。

【v2 修复：会话隔离】
  旧版直接调用 answer(question)，而 agent.py 内部 `session = session or Session()`
  会落到仓库根的 .sessions/default.json 并 load() 历史。N 条任务会共享同一份
  会话文件，上下文逐条累积，导致 token 膨胀、工具选择被前序任务干扰、结果不可复现。
  这里利用 answer() 已有的 session 参数，为每条任务创建独立临时会话文件，
  保证「每条任务的输入只含 system prompt + 本任务问题」，是 A/B 可比的前提。

per_task 额外记录 actual_tool / rounds / answer / question / expected_*，
供 eval/analyze.py 做失败归因，不需要重跑模型即可复盘。

防穿帮约束：
  - 未找到 src/agent.py 或缺少 answer 接口 → 直接退出；
  - 任务文件名含 sample，或条数 < 20 → 直接退出（样例集不能产出简历数字）；
  - 上述任一约束触发时，不会写出 metrics.json。

【RAG A/B 唯一变量】
  --rag 打开时，为 answer() 注入 LocalRetriever（上下文层），其余条件完全相同：
  同一 tasks.jsonl、同一工具描述版本、同样逐任务独立会话、同一模型与参数。
  检索语料固定为 src/ + README.md + requirements.txt 白名单，
  不含 eval/、traces/、results/ 等评测产物，避免答案泄漏污染 A/B。

用法（在仓库根目录）：
  python eval/run_eval.py --tasks eval/tasks.jsonl --out eval/metrics.json
  python eval/run_eval.py --tasks eval/tasks.jsonl --out eval/metrics_rag_on.json --rag
"""
import argparse
import importlib.util
import json
import statistics
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def load_agent():
    agent_path = ROOT / "src" / "agent.py"
    if not agent_path.exists():
        sys.exit("未找到 src/agent.py：请先实现真实 Agent，再运行评测。禁止用 mock 产出简历数字。")
    spec = importlib.util.spec_from_file_location("user_agent", agent_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not hasattr(mod, "answer"):
        sys.exit("src/agent.py 缺少 answer(question) 接口。")
    return mod.answer


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", default=str(ROOT / "eval" / "tasks.jsonl"))
    ap.add_argument("--out", default=str(ROOT / "eval" / "metrics.json"))
    ap.add_argument("--min-tasks", type=int, default=20)
    ap.add_argument("--trace-dir", default=None,
                    help="可选：为每条任务写一份 JSONL Trace（旁路只读，不改变 Agent 行为）")
    ap.add_argument("--rag", action="store_true",
                    help="打开上下文层 RAG 注入；与不传时构成唯一变量 A/B")
    args = ap.parse_args()

    tasks_path = Path(args.tasks)
    if not tasks_path.exists():
        sys.exit(f"评测集不存在：{tasks_path}\n请复制 eval/tasks.sample.jsonl 为 eval/tasks.jsonl 并按 README 第 5 节扩充到 50 条。")
    if "sample" in tasks_path.name.lower():
        sys.exit("拒绝：tasks.sample.jsonl 只是格式样例，不能用于产出简历数字。请先扩充为 eval/tasks.jsonl。")

    lines = tasks_path.read_text(encoding="utf-8").splitlines()
    tasks = [json.loads(line) for line in lines if line.strip()]
    if len(tasks) < args.min_tasks:
        sys.exit(f"拒绝：仅 {len(tasks)} 条任务（要求 >= {args.min_tasks}）。小样本结果不应写进简历。")

    answer = load_agent()

    # 缺 key 时由 load_config 直接抛 ConfigError；同时为报告提供脱敏配置摘要
    from src.config import load_config
    from src.session import Session
    from src.trace import TraceWriter
    cfg_summary = load_config().safe_summary()
    trace_dir = Path(args.trace_dir) if args.trace_dir else None
    retriever = None
    if args.rag:
        from src.rag import LocalRetriever
        retriever = LocalRetriever(ROOT)
        print(f"RAG enabled: corpus={retriever.corpus} chunks={len(retriever.chunks)}", flush=True)

    tool_hit = solved = 0
    rounds, per_task = [], []
    with tempfile.TemporaryDirectory(prefix="agentlab_eval_") as tmpdir:
        for idx, t in enumerate(tasks):
            # 每条任务独立会话：文件名用序号 + id，避免 id 含路径字符
            sess = Session(Path(tmpdir) / f"{idx:03d}_{t['id']}.json")
            trace = (TraceWriter(trace_dir / f"{idx:03d}_{t['id']}.jsonl", task_id=t["id"])
                     if trace_dir else None)
            r = answer(t["question"], session=sess, trace=trace, retriever=retriever)

            expected_tool = t.get("expected_tool")
            actual_tool = r.get("tool")
            hit = actual_tool == expected_tool
            needle = (t.get("expected_answer_contains") or "").lower()
            ok = bool(hit and (not needle or needle in (r.get("answer") or "").lower()))
            tool_hit += int(hit)
            solved += int(ok)
            n_rounds = int(r.get("rounds", 1))
            rounds.append(n_rounds)
            per_task.append({
                "id": t["id"],
                "question": t["question"],
                "expected_tool": expected_tool,
                "actual_tool": actual_tool,
                "expected_answer_contains": t.get("expected_answer_contains", ""),
                "tool_hit": hit,
                "solved": ok,
                "rounds": n_rounds,
                "answer": r.get("answer", ""),
            })
            print(f"[{idx + 1:02d}/{len(tasks)}] {t['id']} hit={hit} solved={ok} tool={actual_tool}", flush=True)

    n = len(tasks)
    metrics = {
        "task_count": n,
        "tool_selection_accuracy": round(tool_hit / n, 4),
        "task_completion_rate": round(solved / n, 4),
        "avg_rounds": round(statistics.mean(rounds), 2),
        "max_rounds": max(rounds),
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "task_source": str(tasks_path.relative_to(ROOT)) if tasks_path.is_relative_to(ROOT) else str(tasks_path),
        "config": cfg_summary,
        "criteria": "工具名完全匹配，且最终答案包含 expected_answer_contains（大小写不敏感）；自动判定，未做人工复核",
        "session_isolation": "每条任务使用独立临时 Session 文件，仅含 system prompt 与本任务问题",
        "trace_enabled": bool(trace_dir),
        "rag_enabled": args.rag,
        "rag_corpus": retriever.corpus if retriever else None,
        "rag_chunk_count": len(retriever.chunks) if retriever else 0,
        "caveat": "自建任务集，非公开 benchmark；结果依赖模型版本与调用日期，复现需记录环境。",
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps({"metrics": metrics, "per_task": per_task}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(metrics, ensure_ascii=False, indent=2))
    print("written to", out.resolve())


if __name__ == "__main__":
    main()
