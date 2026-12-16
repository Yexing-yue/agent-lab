# -*- coding: utf-8 -*-
"""
评测集体检（只读，不产出任何指标数字，不写文件）。

检查项：
  1. JSONL 可解析、必填字段齐全、id 唯一；
  2. 分层：3 个工具各 15 条 + 5 条无工具干扰任务（README 第 5 节规则）；
  3. variant 覆盖 baseline / paraphrase / missing_param / distractor；
  4. 判定串重复度（重复过高说明任务集缺乏区分度）；
  5. files 组用真实 search_files 工具验证判定串在仓库中确实存在，
     避免「工具返回 count=0 却仍靠答案复述关键字通过」的便利样本偏差。

用法：python eval/validate_tasks.py [--tasks eval/tasks.jsonl]
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

REQUIRED = {"id", "question", "expected_tool", "expected_answer_contains"}
EXPECT_GROUP = {"weather": 15, "web": 15, "files": 15, "no_tool": 5}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", default=str(ROOT / "eval" / "tasks.jsonl"))
    ap.add_argument("--min-tasks", type=int, default=20)
    args = ap.parse_args()

    path = Path(args.tasks)
    if not path.exists():
        sys.exit(f"评测集不存在：{path}")
    if "sample" in path.name.lower():
        sys.exit("请用 eval/tasks.jsonl，样例集不能用于产出简历数字。")

    tasks = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    print(f"任务条数：{len(tasks)}（评测脚本下限 {args.min_tasks}）")
    if len(tasks) < args.min_tasks:
        sys.exit("FAIL：条数不足，run_eval.py 会拒绝运行。")

    problems = []
    ids = []
    for i, t in enumerate(tasks, 1):
        missing = REQUIRED - t.keys()
        if missing:
            problems.append(f"第 {i} 行缺字段 {sorted(missing)}")
        ids.append(t.get("id"))
        if t.get("expected_tool") is None and not t.get("expected_answer_contains"):
            problems.append(f"{t.get('id')} 无工具任务也必须给判定串")

    dup = [k for k, v in Counter(ids).items() if v > 1]
    if dup:
        problems.append(f"id 重复：{dup}")

    groups = Counter(t.get("group", "<missing>") for t in tasks)
    print("分层：", dict(groups))
    for g, want in EXPECT_GROUP.items():
        if groups.get(g, 0) != want:
            problems.append(f"分层 {g} 期望 {want} 条，实际 {groups.get(g, 0)} 条")

    variants = Counter(t.get("variant", "<missing>") for t in tasks)
    print("变体：", dict(variants))
    for v in ("baseline", "paraphrase", "missing_param", "distractor"):
        if variants.get(v, 0) == 0:
            problems.append(f"缺少 variant={v} 的任务")

    needles = Counter((t.get("expected_answer_contains") or "").lower() for t in tasks)
    top = needles.most_common(5)
    print("判定串重复度 Top5：", top)
    if top and top[0][1] > 6:
        problems.append(f"判定串 {top[0][0]!r} 出现 {top[0][1]} 次，区分度偏低，建议改写问题而非堆重复")

    # files 组：用真实工具验证判定串在仓库中存在
    from src.tools import search_files
    print("\nfiles 组判定串真实性校验（search_files 实测，root=仓库根）：")
    zero = []
    for t in tasks:
        if t.get("group") != "files":
            continue
        kw = t["expected_answer_contains"]
        r = search_files(kw, root=str(ROOT), limit=20)
        cnt = r.get("count", 0)
        print(f"  {t['id']} {kw:26s} count={cnt}")
        if cnt == 0:
            zero.append(f"{t['id']}:{kw}")
    if zero:
        problems.append(f"以下判定串在仓库中不存在，需替换：{zero}")

    print()
    if problems:
        print("FAIL：")
        for p in problems:
            print("  -", p)
        sys.exit(1)
    print("PASS：评测集结构、分层、变体与判定串真实性均通过。")
    print("提示：本脚本只做体检，不产出任何指标；指标必须由 run_eval.py 真实调用模型后生成。")


if __name__ == "__main__":
    main()
