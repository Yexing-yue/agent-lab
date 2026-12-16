# -*- coding: utf-8 -*-
"""CLI：python -m src "成都今天天气怎么样？"  /  --stream 单轮流式演示。"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.agent import answer
from src.client import LLMClient
from src.config import ConfigError, load_config


def main() -> int:
    ap = argparse.ArgumentParser(description="agent-lab 命令行入口")
    ap.add_argument("question", nargs="+", help="要提的问题")
    ap.add_argument("--stream", action="store_true", help="单轮流式输出演示（不经过工具循环）")
    args = ap.parse_args()
    question = " ".join(args.question)

    try:
        if args.stream:
            cfg = load_config()
            for piece in LLMClient(cfg).iter_stream([{"role": "user", "content": question}]):
                print(piece, end="", flush=True)
            print()
            return 0

        result = answer(question)
        print(f"工具：{result['tool'] or '(未调用)'}")
        print(f"轮数：{result['rounds']}")
        print(f"回答：{result['answer']}")
        return 0
    except ConfigError as exc:
        print(f"配置错误：{exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - CLI 需要给出可读错误
        print(f"运行失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
