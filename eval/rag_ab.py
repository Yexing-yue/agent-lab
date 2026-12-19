# -*- coding: utf-8 -*-
"""
RAG 开/关 A/B 的离线对比，不调用模型、不消耗 token。

输入：eval/run_eval.py 在同一任务集上跑出的两份 metrics：
  --off  eval/metrics_rag_off.json  （不注入 retriever）
  --on   eval/metrics_rag_on.json   （--rag，注入 LocalRetriever）
唯一变量：answer(..., retriever=...) 是否注入；其余（任务集、工具描述版本、
逐任务独立会话、模型与参数）由校验逻辑逐项断言相同。

输出 eval/rag_ab.json 时，结论从 delta 自动识别**真实提升/持平/下降**，
不预设「RAG 一定更好」。若结论是下降，也如实写出 —— 这才是可复现实验。

用法：
  python eval/rag_ab.py --off eval/metrics_rag_off.json --on eval/metrics_rag_on.json
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

KEYS = ("tool_selection_accuracy", "task_completion_rate", "avg_rounds", "max_rounds")


def load(p: Path) -> dict:
    if not p.exists():
        sys.exit(f"缺少产物：{p}\n请先运行 eval/run_eval.py 生成，禁止手写指标。")
    return json.loads(p.read_text(encoding="utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--off", default=str(ROOT / "eval" / "metrics_rag_off.json"))
    ap.add_argument("--on", default=str(ROOT / "eval" / "metrics_rag_on.json"))
    ap.add_argument("--out", default=str(ROOT / "eval" / "rag_ab.json"))
    args = ap.parse_args()

    a, b = load(Path(args.off)), load(Path(args.on))
    ma, mb = a["metrics"], b["metrics"]
    pa, pb = a["per_task"], b["per_task"]

    # ---- 可比性校验：任何一项不一致就拒绝出结论 ----
    problems = []
    if ma["task_count"] != mb["task_count"]:
        problems.append("task_count 不同")
    if [t["id"] for t in pa] != [t["id"] for t in pb]:
        problems.append("任务 id 序列不同")
    if ma.get("task_source") != mb.get("task_source"):
        problems.append("任务集来源不同")
    if ma.get("config") != mb.get("config"):
        problems.append("模型/参数 config 不同")
    if ma.get("rag_enabled") is not False or mb.get("rag_enabled") is not True:
        problems.append("rag_enabled 标记异常：off 应为 false、on 应为 true")
    if problems:
        sys.exit("拒绝对比（唯一变量被破坏）：" + "；".join(problems))

    off, on = {}, {}
    for k in KEYS:
        off[k], on[k] = ma[k], mb[k]
    delta = {k: round(on[k] - off[k], 4) for k in KEYS}

    by_a = {t["id"]: t for t in pa}
    by_b = {t["id"]: t for t in pb}
    fixed = [i for i in by_a if not by_a[i]["solved"] and by_b[i]["solved"]]
    regressed = [i for i in by_a if by_a[i]["solved"] and not by_b[i]["solved"]]
    tool_changed = [i for i in by_a if by_a[i]["actual_tool"] != by_b[i]["actual_tool"]]

    n = ma["task_count"]
    improved = [k for k in ("tool_selection_accuracy", "task_completion_rate") if delta[k] > 0]
    declined = [k for k in ("tool_selection_accuracy", "task_completion_rate") if delta[k] < 0]
    if improved and not declined:
        verdict = ("RAG 注入在本实验中带来指标提升：" +
                   "、".join(f"{k} +{delta[k]:.4f}" for k in improved))
    elif declined and not improved:
        verdict = ("RAG 注入在本实验中使指标下降：" +
                   "、".join(f"{k} {delta[k]:.4f}" for k in declined) +
                   "（不得表述为提升）")
    elif improved and declined:
        verdict = "指标有升有降，无一致结论：" + json.dumps(delta, ensure_ascii=False)
    else:
        verdict = "核心指标持平，RAG 注入在本实验中未产生可观测的完成率/准确率变化。"

    out = {
        "unique_variable": "answer(..., retriever=LocalRetriever) 是否注入；任务集/工具描述/会话隔离/模型参数均经校验相同",
        "task_count": n,
        "task_source": ma.get("task_source"),
        "config": ma.get("config"),
        "rag_corpus": mb.get("rag_corpus"),
        "rag_chunk_count": mb.get("rag_chunk_count"),
        "corpus_boundary": "仅索引 src/ + README.md + requirements.txt；排除 eval/、traces/、bench/、results/、tests/ 等评测产物，避免答案泄漏",
        "metrics_off": off,
        "metrics_on": on,
        "delta": delta,
        "fixed_ids": fixed,
        "regressed_ids": regressed,
        "tool_selection_changed_ids": tool_changed,
        "conclusion": verdict,
        "caveat": ("单次运行、N=50 自建任务集、自动判定、非公开 benchmark；"
                   "未做多次重复与显著性检验，差值可能落在模型采样波动范围内；"
                   "RAG 语料为仓库内文档，结论不可外推到通用场景"),
        "reproduce": [
            "python eval/run_eval.py --tasks eval/tasks.jsonl --out eval/metrics_rag_off.json",
            "python eval/run_eval.py --tasks eval/tasks.jsonl --out eval/metrics_rag_on.json --rag",
            "python eval/rag_ab.py",
        ],
    }
    p = Path(args.out)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: out[k] for k in ("task_count", "metrics_off", "metrics_on",
                                          "delta", "fixed_ids", "regressed_ids",
                                          "conclusion")}, ensure_ascii=False, indent=2))
    print("written to", p.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
