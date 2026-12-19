# -*- coding: utf-8 -*-
"""
一键跑完整条评测链路（**需要真实 OPENAI_API_KEY**）。

只做编排，不产生任何模拟数据：每一步都是调用仓库里已有的真实脚本，
任一步失败即停止，不会留下伪造的 metrics / analysis / report 数字。

  python eval/run_full_eval.py

执行顺序：
  0. 检查 .env 的 OPENAI_API_KEY（只判断非空，绝不打印密钥）
  1. validate_tasks.py      评测集体检（只读）
  2. apply_description v1   工具描述基线
  3. run_eval.py            → eval/metrics_before.json
  4. apply_description v2   唯一变量切换（description）
  5. run_eval.py            → eval/metrics_after.json
  6. analyze.py             → eval/analysis.json
  7. fill_report.py         → results/report.md（自动填真实数字）

退出码：0 全部完成；2 缺密钥；3 某一步失败。
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def has_key():
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if s.startswith("OPENAI_API_KEY=") and not s.startswith("#"):
                return bool(s.split("=", 1)[1].strip())
    import os
    return bool(os.getenv("OPENAI_API_KEY", "").strip())


def step(label, args):
    print(f"\n>>> {label}", flush=True)
    print("    $", " ".join(args), flush=True)
    r = subprocess.run(args, cwd=ROOT)
    if r.returncode != 0:
        print(f"\n!!! 步骤失败（exit {r.returncode}）：{label}")
        print("    仓库未产出该步骤之后的任何指标文件，不要手工补数字。")
        cur = subprocess.run([sys.executable, "eval/apply_description.py", "--show"],
                             cwd=ROOT, capture_output=True, text=True)
        print("   ", (cur.stdout or "").strip().splitlines()[0] if cur.stdout else "")
        print("    如需回到基线：python eval/apply_description.py --version v1")
        sys.exit(3)


def main():
    if not has_key():
        print("缺少 OPENAI_API_KEY，评测链路不能启动（不会产出任何模拟数据）。")
        print("操作：")
        print("  copy .env.example .env      # Windows；Linux/macOS 用 cp")
        print("  编辑 .env，填入 OPENAI_API_KEY / OPENAI_MODEL / OPENAI_BASE_URL")
        print("  然后重跑：python eval/run_full_eval.py")
        sys.exit(2)

    py = sys.executable
    step("1/8 评测集体检", [py, "eval/validate_tasks.py"])
    step("2/8 工具描述回到 v1", [py, "eval/apply_description.py", "--version", "v1"])
    step("3/8 基线评测", [py, "eval/run_eval.py", "--tasks", "eval/tasks.jsonl", "--out", "eval/metrics_before.json"])
    step("4/8 切换到 v2（唯一变量）", [py, "eval/apply_description.py", "--version", "v2"])
    step("5/8 优化后评测", [py, "eval/run_eval.py", "--tasks", "eval/tasks.jsonl", "--out", "eval/metrics_after.json"])
    step("6/8 失败归因与前后对比", [py, "eval/analyze.py"])
    step("7/8 自动渲染实验报告", [py, "eval/fill_report.py"])
    step("8/8 核对唯一变量", ["git", "diff", "--stat", "--", "src/tools.py"])

    print("\n=== 完成 ===")
    print("产物：eval/metrics_before.json、eval/metrics_after.json、eval/analysis.json、results/report.md")
    print("请用 `git diff src/tools.py` 确认只有 3 处 description 变化，再按 README 第 8 节提交。")
    print("简历第 3 条可据此追加结果数字，但务必先看 eval/analysis.json 的 delta_metrics：")
    print("  只写确实提升的指标（例如任务完成率由 X% 提升至 Y%），持平或下降的指标不要写成提升；")
    print("  口径写「50 条自建任务集、自动判定、非公开 benchmark」。")


if __name__ == "__main__":
    main()
