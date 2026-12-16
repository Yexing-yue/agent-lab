# -*- coding: utf-8 -*-
"""
失败归因 + 优化前后对比。

输入：run_eval.py 产出的 metrics_*.json（含 per_task 明细），不调用模型、不消耗 token。
输出：eval/analysis.json 与控制台表格；用于回答 JD 里的
      「你主动解决过什么问题、如何搭建 Agent、如何验证它做得更好了」。

归因分类（按优先级，先定位根因再谈现象）：
  solved                   成功
  rounds_exhausted         达到 max_rounds 上限，未产生最终答案
  unexpected_tool_call     无工具任务却调用了工具
  no_tool_call             需要工具但模型直接作答
  wrong_tool               选错工具
  tool_backend_error       工具选对，但答案出现失败/超时/不可用等错误转述
  answer_missing_keyword   工具选对、无错误信号，但答案未包含判定串（结果整合问题）
  other                    其余

用法：
  # 单份归因
  python eval/analyze.py --single eval/metrics_before.json
  # 优化前后对比（推荐）
  python eval/analyze.py --before eval/metrics_before.json --after eval/metrics_after.json
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

ERROR_MARKERS = ("失败", "不可用", "错误", "超时", "error", "无法", "不能为空", "仅允许", "未能产生")
CATEGORIES = (
    "solved", "rounds_exhausted", "unexpected_tool_call", "no_tool_call",
    "wrong_tool", "tool_backend_error", "answer_missing_keyword", "other",
)
KEYS = ("tool_selection_accuracy", "task_completion_rate", "avg_rounds")


def classify(row: dict, max_rounds: int = 4) -> str:
    answer = row.get("answer") or ""
    low = answer.lower()
    exp, act = row.get("expected_tool"), row.get("actual_tool")
    if row.get("solved"):
        return "solved"
    if "达到最大轮数上限" in answer or int(row.get("rounds", 1)) >= max_rounds:
        return "rounds_exhausted"
    if exp is None and act is not None:
        return "unexpected_tool_call"
    if exp is not None and act != exp:
        return "no_tool_call" if act is None else "wrong_tool"
    if any(m.lower() in low for m in ERROR_MARKERS):
        return "tool_backend_error"
    needle = (row.get("expected_answer_contains") or "").lower()
    if needle and needle not in low:
        return "answer_missing_keyword"
    return "other"


def load(path: Path) -> dict:
    if not path.exists():
        sys.exit(f"找不到 {path}。需先运行 run_eval.py 产出真实指标，禁止手工构造数字。")
    d = json.loads(path.read_text(encoding="utf-8"))
    rows = d.get("per_task", [])
    if not rows:
        sys.exit(f"{path} 缺少 per_task 明细，归因无法进行（旧版 run_eval.py 不记录明细）。")
    cfg = (d.get("metrics") or {}).get("config") or {}
    max_rounds = int(cfg.get("max_rounds", 4))
    attribution = Counter(classify(r, max_rounds) for r in rows)
    return {
        "path": str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path),
        "metrics": d.get("metrics", {}),
        "attribution": {k: attribution.get(k, 0) for k in CATEGORIES},
        "rows": rows,
        "max_rounds": max_rounds,
    }


def brief(name: str, d: dict) -> None:
    m = d["metrics"]
    print(f"\n=== {name}（{d['path']}）===")
    print(f"  N={m.get('task_count')}  tool_selection_accuracy={m.get('tool_selection_accuracy')}"
          f"  task_completion_rate={m.get('task_completion_rate')}  avg_rounds={m.get('avg_rounds')}")
    print("  归因：", {k: v for k, v in d["attribution"].items() if v})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--before", default=str(ROOT / "eval" / "metrics_before.json"))
    ap.add_argument("--after", default=str(ROOT / "eval" / "metrics_after.json"))
    ap.add_argument("--single", default=None, help="只归因一份指标文件")
    ap.add_argument("--out", default=str(ROOT / "eval" / "analysis.json"))
    args = ap.parse_args()

    if args.single:
        d = load(Path(args.single))
        brief("single", d)
        fails = [{"id": r["id"], "reason": classify(r, d["max_rounds"]),
                  "expected_tool": r.get("expected_tool"), "actual_tool": r.get("actual_tool"),
                  "answer": (r.get("answer") or "")[:160]}
                 for r in d["rows"] if not r.get("solved")]
        print(f"\n失败样例（共 {len(fails)} 条，展示前 8 条）：")
        for f in fails[:8]:
            print("  -", f)
        out = {"single": {"path": d["path"], "metrics": d["metrics"],
                          "attribution": d["attribution"]}, "failure_samples": fails}
        Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        print("written to", Path(args.out).resolve())
        return

    b, a = load(Path(args.before)), load(Path(args.after))
    brief("BEFORE", b)
    brief("AFTER", a)

    print("\n=== 指标变化（after - before）===")
    delta_metrics = {}
    for k in KEYS:
        bv, av = b["metrics"].get(k), a["metrics"].get(k)
        if isinstance(bv, (int, float)) and isinstance(av, (int, float)):
            delta_metrics[k] = round(av - bv, 4)
            print(f"  {k:28s} {bv} -> {av}  ({delta_metrics[k]:+.4f})")

    print("\n=== 归因变化（after - before，负数=该类失败减少）===")
    delta_attr = {}
    for k in CATEGORIES:
        d = a["attribution"][k] - b["attribution"][k]
        delta_attr[k] = d
        if d:
            print(f"  {k:28s} {b['attribution'][k]} -> {a['attribution'][k]}  ({d:+d})")

    by_id = {r["id"]: r for r in b["rows"]}
    fixed, regressed = [], []
    for r in a["rows"]:
        old = by_id.get(r["id"])
        if old is None:
            continue
        if not old.get("solved") and r.get("solved"):
            fixed.append(r["id"])
        if old.get("solved") and not r.get("solved"):
            regressed.append(r["id"])
    print(f"\n由失败转为成功：{len(fixed)} 条 {fixed[:12]}")
    print(f"由成功转为失败：{len(regressed)} 条 {regressed[:12]}")

    fails = [{"id": r["id"], "reason": classify(r, a["max_rounds"]),
              "expected_tool": r.get("expected_tool"), "actual_tool": r.get("actual_tool"),
              "answer": (r.get("answer") or "")[:160]}
             for r in a["rows"] if not r.get("solved")]
    print(f"\nAFTER 仍失败的样例（共 {len(fails)} 条，展示前 8 条）：")
    for f in fails[:8]:
        print("  -", f)

    out = {
        "before": {"path": b["path"], "metrics": b["metrics"], "attribution": b["attribution"]},
        "after": {"path": a["path"], "metrics": a["metrics"], "attribution": a["attribution"]},
        "delta_metrics": delta_metrics,
        "delta_attribution": delta_attr,
        "fixed_ids": fixed,
        "regressed_ids": regressed,
        "failure_samples_after": fails,
        "caveat": "归因基于自动判定与答案文本关键词，属启发式分类，未做人工逐条复核；报告中需如实说明。",
    }
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("written to", Path(args.out).resolve())
    print("\n提醒：analysis.json 是归因产物，不是指标来源；简历/报告中的数字只引用 metrics_*.json。")


if __name__ == "__main__":
    main()
