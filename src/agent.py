# -*- coding: utf-8 -*-
"""
Agent 主循环：提问 → 工具选择 → 执行工具 → 结果回灌 → 整合输出。

对外评测接口：
    answer(question: str) -> {"tool": str|None, "answer": str, "rounds": int}

eval/run_eval.py 会用 importlib 直接按文件路径加载本模块，因此这里显式
把仓库根加入 sys.path，并使用绝对导入（不能用相对导入）。

【你必须理解并能讲清的四处】
  1. 为什么要 tool_call_id：OpenAI 协议要求每条 tool 消息对应一次调用 id；
  2. 为什么设 max_rounds：防止模型反复调用工具形成死循环；
  3. 工具失败时为什么如实转述：编造数据会让评测失去意义；
  4. 为什么缺 key 直接报错：避免产出无法复现的「模拟数字」。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.client import LLMClient
from src.config import ConfigError, load_config
from src.session import Session
from src.tools import TOOL_SCHEMAS, dispatch


def _sdk_tool_calls(calls: list[dict]) -> list[dict]:
    """把归一化后的扁平 tool_calls 转回 OpenAI 协议格式，用于回灌上下文。"""
    return [
        {
            "id": tc.get("id") or f"call_{i}",
            "type": "function",
            "function": {"name": tc.get("name", ""), "arguments": tc.get("arguments") or "{}"},
        }
        for i, tc in enumerate(calls)
    ]


def answer(question: str, *, session: Session | None = None,
           client: LLMClient | None = None) -> dict:
    """跑完一个任务，返回评测脚本需要的三个字段。

    未配置 OPENAI_API_KEY 时抛 ConfigError —— 不降级、不返回模拟答案。
    """
    cfg = load_config()  # ① 缺 key 直接终止
    client = client or LLMClient(cfg)
    session = session or Session()
    session.append("user", question)

    used_tool: str | None = None
    rounds = 0

    for _ in range(cfg.max_rounds):
        rounds += 1
        resp = client.chat(session.messages, tools=TOOL_SCHEMAS)
        calls = resp.get("tool_calls") or []

        if calls:
            # ② 模型选择工具：先记录 assistant 的调用意图，再回灌每条工具结果
            session.append("assistant", resp.get("content") or "",
                           tool_calls=_sdk_tool_calls(calls))
            for i, tc in enumerate(calls):
                name = tc.get("name", "")
                used_tool = name
                result = dispatch(name, tc.get("arguments") or {})
                session.append(
                    "tool",
                    json.dumps(result, ensure_ascii=False),
                    tool_call_id=tc.get("id") or f"call_{i}",
                )
            continue

        final = resp.get("content") or ""
        session.append("assistant", final)
        return {"tool": used_tool, "answer": final, "rounds": rounds}

    # ③ 达到轮数上限：明确返回，不静默截断
    msg = f"达到最大轮数上限 {cfg.max_rounds}，未能产生最终答案。"
    session.append("assistant", msg)
    return {"tool": used_tool, "answer": msg, "rounds": rounds}
