# -*- coding: utf-8 -*-
"""
跑自建评测集，输出任务完成率 / 工具选择准确率 / 平均轮数。

前置：先实现 src/agent.py 的 answer(question) -> {"tool": str|None, "answer": str, "rounds": int}
      本脚本不会用 mock 生成结果；未接入真实 Agent 时直接报错退出，避免产出无效数字。

判定口径（必须写进 results/report.md）：
  - tool_hit：Agent 返回的工具名与 expected_tool 完全相同；
  - solved：tool_hit 为真，且最终答案（大小写不敏感）包含 expected_answer_contains；
  - task_completion_rate = solved / 任务数；tool_selection_accuracy = tool_hit / 任务数。

防穿帮约束：
  - 未找到 src/agent.py 或缺少 answer 接口 → 直接退出；
  - 任务文件名含 sample，或条数 < 20 → 直接退出（样例集不能产出简历数字）；
  - 上述任一约束触发时，不会写出 metrics.json。

用法（在仓库根目录）：
  python eval/run_eval.py --tasks eval/tasks.jsonl --out eval/metrics.json
"""
import argparse
import importlib.util
import json
import statistics
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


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

    tool_hit = solved = 0
    rounds, per_task = [], []
    for t in tasks:
        r = answer(t["question"])
        hit = r.get("tool") == t["expected_tool"]
        ok = hit and t["expected_answer_contains"].lower() in r.get("answer", "").lower()
        tool_hit += int(hit)
        solved += int(ok)
        rounds.append(int(r.get("rounds", 1)))
        per_task.append({"id": t["id"], "tool_hit": hit, "solved": ok})

    n = len(tasks)
    metrics = {
        "task_count": n,
        "tool_selection_accuracy": round(tool_hit / n, 4),
        "task_completion_rate": round(solved / n, 4),
        "avg_rounds": round(statistics.mean(rounds), 2),
        "max_rounds": max(rounds),
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "task_source": str(tasks_path.relative_to(ROOT)) if tasks_path.is_relative_to(ROOT) else str(tasks_path),
        "criteria": "工具名完全匹配，且最终答案包含 expected_answer_contains（大小写不敏感）；自动判定，未做人工复核",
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
