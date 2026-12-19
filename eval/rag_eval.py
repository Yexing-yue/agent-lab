# -*- coding: utf-8 -*-
"""
离线测量本地 RAG 的检索质量，不调用模型、不消耗 token。

口径（必须随数字一起说）：
  用 eval/tasks.jsonl 中 expected_tool == "search_files" 且带判定串的任务作查询集，
  以「top-k 片段中是否包含 expected_answer_contains」为命中判定。
  这是检索命中率，不是生成质量；语料是本仓库文档，非公开 benchmark。
  指标：hit_rate@k（单目标等价于 recall@k）、mrr、平均命中片段数。

用法：
  python eval/rag_eval.py --out eval/rag_metrics.json
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.rag import LocalRetriever


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", default=str(ROOT / "eval" / "tasks.jsonl"))
    ap.add_argument("--root", default=str(ROOT), help="检索语料根目录")
    ap.add_argument("--k", type=int, default=3)
    ap.add_argument("--out", default=str(ROOT / "eval" / "rag_metrics.json"))
    args = ap.parse_args()

    tasks = [json.loads(x) for x in Path(args.tasks).read_text(encoding="utf-8").splitlines() if x.strip()]
    queries = [t for t in tasks
               if t.get("expected_tool") == "search_files" and t.get("expected_answer_contains")]
    if not queries:
        print("查询集为空，不产出指标。")
        return 2

    r = LocalRetriever(args.root)
    hit_at_k = 0
    reciprocal = 0.0
    hit_chunks = 0
    details = []
    for t in queries:
        needle = t["expected_answer_contains"].lower()
        hits = r.retrieve(t["question"], k=args.k)
        rank = next((i + 1 for i, h in enumerate(hits) if needle in h["text"].lower()), 0)
        hit_at_k += int(rank > 0)
        reciprocal += 1 / rank if rank else 0
        hit_chunks += sum(1 for h in hits if needle in h["text"].lower())
        details.append({"id": t["id"], "needle": t["expected_answer_contains"],
                        "rank": rank, "top_paths": [h["path"] for h in hits]})

    n = len(queries)
    out = {
        "query_count": n,
        "chunk_count": len(r.chunks),
        "k": args.k,
        f"hit_rate@{args.k}": round(hit_at_k / n, 4),
        "mrr": round(reciprocal / n, 4),
        "avg_hit_chunks_per_query": round(hit_chunks / n, 2),
        "criteria": "top-k 片段包含 expected_answer_contains 即命中（大小写不敏感）；自动判定，仅测检索不测生成",
        "retriever": "LocalRetriever：按行切片 + idf 加权词频，零向量库、零 embedding 调用",
        "caveat": "自建任务集与仓库内语料，非公开 benchmark；词频检索对同义改写召回有限",
        "per_query": details,
    }
    print(json.dumps({k: v for k, v in out.items() if k != "per_query"}, ensure_ascii=False, indent=2))
    print(f"\n未命中样例：{[d for d in details if not d['rank']][:8]}")
    p = Path(args.out)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("written to", p.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
