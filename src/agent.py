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

【三层可插拔扩展，全部默认关闭】
  trace=TraceWriter            观测层：旁路记录 JSONL 事件，不改 messages；
  retriever=LocalRetriever     上下文层：请求前把 RAG 片段拼进 messages；
  tool_schemas / tool_dispatch 协议层：由 MCPClient 提供清单与调用实现。
  三者均不改变主循环逻辑；不传时与扩展前逐行等价，
  这是既有 50 条评测基线（metrics_before/after.json）可比的前提。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.client import LLMClient
from src.config import load_config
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
           client: LLMClient | None = None, trace=None, retriever=None,
           tool_schemas: list[dict] | None = None, tool_dispatch=None) -> dict:
    """跑完一个任务，返回评测脚本需要的三个字段。

    未配置 OPENAI_API_KEY 时抛 ConfigError —— 不降级、不返回模拟答案。
    trace / retriever / tool_schemas / tool_dispatch 均为可选注入，缺省时
    行为与扩展前完全一致（用于保证 A/B 唯一变量）。
    """
    cfg = load_config()  # ① 缺 key 直接终止
    client = client or LLMClient(cfg)
    session = session or Session()
    schemas = TOOL_SCHEMAS if tool_schemas is None else tool_schemas
    do_dispatch = dispatch if tool_dispatch is None else tool_dispatch
    t_run = time.perf_counter()

    if trace:
        trace.emit("run_start", question=question, config=cfg.safe_summary(),
                   tool_source="mcp" if tool_dispatch is not None else "local",
                   rag_enabled=retriever is not None)

    # 上下文层（RAG）：在请求前把检索片段拼进 messages。
    # 用 system 角色承载背景资料；若兼容服务不接受多条 system 消息，
    # 可改为把片段拼进 user 消息，闭合逻辑不需要改动。
    if retriever is not None:
        hits = retriever.retrieve(question, k=3)
        ctx = retriever.build_context(question, k=3)
        if trace:
            trace.emit("rag", hits=[{"path": h["path"], "chunk_id": h["chunk_id"],
                                     "score": h["score"]} for h in hits],
                       context_chars=len(ctx))
        if ctx:
            session.append("system", ctx)

    session.append("user", question)

    used_tool: str | None = None
    rounds = 0
    tool_names = [s["function"]["name"] for s in schemas]

    for _ in range(cfg.max_rounds):
        rounds += 1
        if trace:
            trace.emit("llm_request", round=rounds, messages=len(session.messages),
                       tools=tool_names)
        t_llm = time.perf_counter()
        resp = client.chat(session.messages, tools=schemas)
        llm_ms = round((time.perf_counter() - t_llm) * 1000, 2)
        calls = resp.get("tool_calls") or []
        if trace:
            trace.emit("llm_response", round=rounds, content=resp.get("content") or "",
                       tool_calls=[{"id": c.get("id"), "name": c.get("name"),
                                    "arguments": c.get("arguments")} for c in calls],
                       chunks=resp.get("chunks"), latency_ms=llm_ms)

        if calls:
            # ② 模型选择工具：先记录 assistant 的调用意图，再回灌每条工具结果
            session.append("assistant", resp.get("content") or "",
                           tool_calls=_sdk_tool_calls(calls))
            for i, tc in enumerate(calls):
                name = tc.get("name", "")
                used_tool = name
                args = tc.get("arguments") or {}
                t_tool = time.perf_counter()
                result = do_dispatch(name, args)
                tool_ms = round((time.perf_counter() - t_tool) * 1000, 2)
                if trace:
                    preview = json.dumps(result, ensure_ascii=False)[:240]
                    trace.emit("tool_execution", round=rounds, name=name, arguments=args,
                               ok=bool(result.get("ok", True)), latency_ms=tool_ms,
                               result_preview=preview)
                session.append(
                    "tool",
                    json.dumps(result, ensure_ascii=False),
                    tool_call_id=tc.get("id") or f"call_{i}",
                )
            continue

        final = resp.get("content") or ""
        session.append("assistant", final)
        if trace:
            trace.emit("run_end", tool=used_tool, rounds=rounds, answer=final,
                       total_ms=round((time.perf_counter() - t_run) * 1000, 2),
                       exhausted=False)
        return {"tool": used_tool, "answer": final, "rounds": rounds}

    # ③ 达到轮数上限：明确返回，不静默截断
    msg = f"达到最大轮数上限 {cfg.max_rounds}，未能产生最终答案。"
    session.append("assistant", msg)
    if trace:
        trace.emit("run_end", tool=used_tool, rounds=rounds, answer=msg,
                   total_ms=round((time.perf_counter() - t_run) * 1000, 2),
                   exhausted=True)
    return {"tool": used_tool, "answer": msg, "rounds": rounds}
