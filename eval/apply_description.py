# -*- coding: utf-8 -*-
"""
工具描述 A/B 切换：保证优化前后「唯一变量是 TOOL_SCHEMAS 的 description」。

背景：优化工具描述是 Function Calling 最便宜、最可解释的一轮优化。
      但手改 src/tools.py 容易顺带改了别的逻辑，破坏 A/B 可比性。
      本脚本只替换三个工具的 description 字符串，可一键切换 / 回滚，
      配合 git diff src/tools.py 可当场证明唯一变量。

流程：
  1. 跑基线：python eval/apply_description.py --version v1
             python eval/run_eval.py --tasks eval/tasks.jsonl --out eval/metrics_before.json
  2. 应用优化：python eval/apply_description.py --version v2
             git diff src/tools.py     # 确认只有 description 变了
             python eval/run_eval.py --tasks eval/tasks.jsonl --out eval/metrics_after.json
  3. 归因对比：python eval/analyze.py
  4. 收口：保留 v2（或按结论回滚到 v1 后重新说明）

用法：
  python eval/apply_description.py --show
  python eval/apply_description.py --version v1
  python eval/apply_description.py --version v2
"""
import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS_PY = ROOT / "src" / "tools.py"

DESCS = {
    "v1": {
        "get_weather": "查询指定城市的当前天气。需要城市名。",
        "fetch_web": "抓取一个 http/https 网页并提取 <title> 标签文本。",
        "search_files": "在指定目录下检索包含关键字的文本文件，返回匹配文件路径列表。",
    },
    "v2": {
        "get_weather": "查询指定城市的当前天气实况（温度、天气描述）。仅当问题涉及天气、气温、是否下雨且给出城市名时调用；参数 city 必填。返回 ok / city / desc / temp_C；失败时返回 ok=false 与 error，需如实转述，不要编造天气。不要用于网页或本地文件检索。",
        "fetch_web": "抓取指定 http/https 网页并提取 title 标签文本。仅当用户提供完整 URL 且要求网页标题时调用；参数 url 必填。返回 ok / url / title；失败时返回 ok=false 与 error。不要用于本地文件检索或天气查询。",
        "search_files": "在本地仓库文本文件（py / md / txt / json / jsonl / yml / yaml）中检索包含关键字的文件，返回匹配相对路径列表。仅当用户要求查找或检索本地代码、文档中的关键字时调用；参数 keyword 必填，root 可选且默认为当前目录。返回 ok / keyword / count / files；不要用于天气或网页。",
    },
}

# 只匹配 src/tools.py 中 TOOL_SCHEMAS 里 name 紧随其后的 description 行
PATTERN = re.compile(
    r'("name"\s*:\s*"(get_weather|fetch_web|search_files)"\s*,\s*\r?\n\s*"description"\s*:\s*")([^"]*)(")'
)


def current_versions(text: str) -> dict:
    found = {m.group(2): m.group(3) for m in PATTERN.finditer(text)}
    return found


def detect(text: str) -> str:
    found = current_versions(text)
    for ver, descs in DESCS.items():
        if found == descs:
            return ver
    return "custom"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", choices=["v1", "v2"], default=None)
    ap.add_argument("--show", action="store_true")
    args = ap.parse_args()

    text = TOOLS_PY.read_text(encoding="utf-8")
    if args.show or not args.version:
        print("当前工具描述版本：", detect(text))
        for name, desc in current_versions(text).items():
            print(f"  {name}: {desc}")
        if not args.version:
            return

    target = DESCS[args.version]
    hits = {"get_weather": 0, "fetch_web": 0, "search_files": 0}

    def repl(m):
        name = m.group(2)
        hits[name] += 1
        return m.group(1) + target[name] + m.group(4)

    new_text = PATTERN.sub(repl, text)
    missing = [k for k, v in hits.items() if v != 1]
    if missing:
        sys.exit(f"匹配异常（每个工具应命中 1 次）：{hits}。src/tools.py 结构可能已改动，请人工检查后再切换。")

    if new_text == text:
        print(f"已是 {args.version}，无需改动。")
        return
    TOOLS_PY.write_text(new_text, encoding="utf-8")
    print(f"已切换到 {args.version}（仅修改 3 处 description，共 {sum(hits.values())} 处）。")
    print("请执行 `git diff src/tools.py` 确认唯一变量，再跑 run_eval.py 产出对应指标。")


if __name__ == "__main__":
    main()
