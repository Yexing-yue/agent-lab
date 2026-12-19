# -*- coding: utf-8 -*-
"""
从 Trace（JSONL 事件流）离线统计可观测性指标，不调用模型、不消耗 token。

与 eval/analyze.py 的区别（面试口径）：
  analyze.py 靠「最终答案文本」启发式猜失败原因；
  trace_report.py 直接读结构化事件，因此能回答 analyze.py 回答不了的问题：
    - 工具失败发生在第几轮、哪个工具、耗时多少；
    - 上下文条数如何随轮次增长；
    - LLM 与工具各自的尾延迟分布；
    - 有多少任务是达到 max_rounds 被强制结束的。

用法：
  python eval/trace_report.py --trace-dir traces --out eval/trace_summary.json
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.trace import quantile, read_traces


def summarize(events: list[dict]) -> dict:
    by_type = Counter(e.get("event") for e in events)
    tasks = {e.get("task_id") for e in events if e.get("task_id")}
    ends = [e for e in events if e.get("event") == "run_end"]
    tools = [e for e in events if e.get("event") == "tool_execution"]
    llm = [e for e in events if e.get("event") == "llm_response"]
    rag = [e for e in events if e.get("event") == "rag"]

    per_tool = {}
    for name in sorted({t.get("name") for t in tools}):
        group = [t for t in tools if t.get("name") == name]
        failed = sum(1 for t in group if not t.get("ok", True))
        per_tool[name] = {"calls": len(group), "failed": failed,
                          "failure_rate": round(failed / len(group), 4) if group else 0.0,
                          "p50_ms": quantile([t.get("latency_ms", 0) for t in group], 0.5),
                          "p95_ms": quantile([t.get("latency_ms", 0) for t in group], 0.95)}

    llm_ms = [e.get("latency_ms", 0) for e in llm]
    tool_ms = [e.get("latency_ms", 0) for e in tools]
    total_ms = [e.get("total_ms", 0) for e in ends]
    rounds = [e.get("rounds", 0) for e in ends]
    return {
        "event_count": len(events),
        "task_count": len(tasks),
        "events_by_type": dict(by_type),
        "tool_calls": len(tools),
        "tool_failures": sum(1 for t in tools if not t.get("ok", True)),
        "per_tool": per_tool,
        "llm_latency_ms": {"p50": quantile(llm_ms, 0.5), "p95": quantile(llm_ms, 0.95)},
        "tool_latency_ms": {"p50": quantile(tool_ms, 0.5), "p95": quantile(tool_ms, 0.95)},
        "total_latency_ms": {"p50": quantile(total_ms, 0.5), "p95": quantile(total_ms, 0.95)},
        "avg_rounds": round(sum(rounds) / len(rounds), 2) if rounds else 0.0,
        "rounds_exhausted": sum(1 for e in ends if e.get("exhausted")),
        "rag_hit_chunks": sum(len(e.get("hits") or []) for e in rag),
        "criteria": "事件由 src/trace.py 旁路写入，统计只读 JSONL；不含任何模型调用或人工填写数字",
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trace-dir", default=str(ROOT / "traces"))
    ap.add_argument("--out", default=str(ROOT / "eval" / "trace_summary.json"))
    args = ap.parse_args()
    p = Path(args.trace_dir)
    if not p.exists():
        print(f"未找到 {p}。请先带 --trace-dir 运行 run_eval.py；本脚本不生成模拟 Trace。")
        return 2
    events = read_traces(p)
    if not events:
        print(f"{p} 中没有事件。本脚本不会构造模拟数据。")
        return 2
    s = summarize(events)
    print(json.dumps(s, ensure_ascii=False, indent=2))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
    print("written to", out.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
