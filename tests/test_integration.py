# -*- coding: utf-8 -*-
"""
集成测试：用注入的假 LLMClient 跑完整主循环（不触网、不消耗 token），
验证三层扩展同时开启时行为正确，且默认关闭时与扩展前逐行等价。
"""
import json

from src.agent import answer
from src.client import LLMClient
from src.config import Config
from src.mcp import MCPClient
from src.rag import LocalRetriever
from src.session import Session
from src.trace import TraceWriter, read_traces


def make_cfg():
    return Config(api_key="test-key", base_url="https://example.invalid/v1",
                  model="test-model", max_rounds=4, timeout_s=1.0,
                  max_retries=0, base_delay_s=0.0)


def make_client(root):
    """第 1 轮返回工具调用，第 2 轮返回最终答案。"""
    state = {"n": 0}
    args = json.dumps({"keyword": "HPWL", "root": str(root)})

    def transport(payload):
        state["n"] += 1
        if state["n"] == 1:
            return {"content": "", "tool_calls": [
                {"id": "call_0", "name": "search_files", "arguments": args}]}
        return {"content": "找到 HPWL 相关文件", "tool_calls": []}

    return LLMClient(make_cfg(), transport=transport)


def prepare(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "test-model")
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "eda.md").write_text("HPWL 线长指标与网格密度统计", encoding="utf-8")
    return docs


def test_three_layers_enabled(monkeypatch, tmp_path):
    docs = prepare(monkeypatch, tmp_path)
    mcp = MCPClient()
    trace = TraceWriter(tmp_path / "run.jsonl", task_id="T01")
    sess = Session(tmp_path / "session.json")
    try:
        r = answer("仓库里 HPWL 相关内容在哪", session=sess, client=make_client(docs),
                   trace=trace, retriever=LocalRetriever(docs, chunk_lines=2, corpus=["eda.md"]),
                   tool_schemas=mcp.openai_tools(), tool_dispatch=mcp.call_tool)
    finally:
        mcp.close()

    assert r == {"tool": "search_files", "answer": "找到 HPWL 相关文件", "rounds": 2}
    events = read_traces(trace.path)
    kinds = {e["event"] for e in events}
    assert kinds == {"run_start", "rag", "llm_request", "llm_response",
                     "tool_execution", "run_end"}
    te = next(e for e in events if e["event"] == "tool_execution")
    assert te["name"] == "search_files" and te["ok"] is True
    assert te["result_preview"] and "HPWL" in te["result_preview"]
    rag = next(e for e in events if e["event"] == "rag")
    assert rag["context_chars"] > 0 and rag["hits"]
    start = next(e for e in events if e["event"] == "run_start")
    assert start["tool_source"] == "mcp" and start["rag_enabled"] is True

    msgs = sess.messages
    assert msgs[1]["role"] == "system" and "[来源" in msgs[1]["content"]  # RAG 注入
    assert msgs[2]["role"] == "user"
    assert any(m["role"] == "tool" and m["tool_call_id"] == "call_0" for m in msgs)


def test_default_behavior_unchanged(monkeypatch, tmp_path):
    """不传扩展参数：上下文结构、返回字段、无 Trace 文件三者与扩展前一致。"""
    docs = prepare(monkeypatch, tmp_path)
    sess = Session(tmp_path / "session.json")
    r = answer("仓库里 HPWL 相关内容在哪", session=sess, client=make_client(docs))
    assert r == {"tool": "search_files", "answer": "找到 HPWL 相关文件", "rounds": 2}
    assert [m["role"] for m in sess.messages] == [
        "system", "user", "assistant", "tool", "assistant"]
    assert list(tmp_path.glob("*.jsonl")) == []
