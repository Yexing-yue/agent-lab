# -*- coding: utf-8 -*-
"""MCP 协议层单测：JSON-RPC 三类方法、格式转换、错误处理、stdio 子进程。"""
import pytest

from src.mcp import (InProcessTransport, MCPClient, MCPServer, StdioTransport,
                     ToolRegistry)
from src.tools import TOOL_SCHEMAS


def test_server_initialize_and_tools_list():
    s = MCPServer()
    init = s.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert init["result"]["serverInfo"]["name"] == "agent-lab-tools"
    listing = s.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = {t["name"] for t in listing["result"]["tools"]}
    assert names == {"get_weather", "fetch_web", "search_files"}
    assert "inputSchema" in listing["result"]["tools"][0]


def test_client_round_trip_with_local_tool(tmp_path):
    (tmp_path / "a.py").write_text("HPWL", encoding="utf-8")
    c = MCPClient()
    assert c.initialize()["protocolVersion"]
    assert len(c.list_tools()) == 3
    r = c.call_tool("search_files", {"keyword": "HPWL", "root": str(tmp_path)})
    assert r["ok"] is True and r["count"] == 1
    c.close()


def test_openai_tools_match_original_schemas():
    c = MCPClient()
    a = {t["function"]["name"]: t["function"]["parameters"] for t in c.openai_tools()}
    b = {t["function"]["name"]: t["function"]["parameters"] for t in TOOL_SCHEMAS}
    assert a == b  # 协议层替换不改变发给模型的工具定义


def test_unknown_method_and_missing_name():
    s = MCPServer()
    assert s.handle({"jsonrpc": "2.0", "id": 1, "method": "nope"})["error"]["code"] == -32601
    err = s.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {}})
    assert err["error"]["code"] == -32602


def test_unknown_tool_returns_explicit_error():
    r = MCPClient().call_tool("no_such_tool", {})
    assert r["ok"] is False and "未知工具" in r["error"]


def test_client_raises_on_rpc_error():
    c = MCPClient(InProcessTransport())
    with pytest.raises(RuntimeError):
        c._request("not_a_method")


def test_registry_custom_dispatcher():
    reg = ToolRegistry(dispatcher=lambda n, a: {"ok": True, "echo": n})
    c = MCPClient(InProcessTransport(MCPServer(reg)))
    assert c.call_tool("anything", {})["echo"] == "anything"


def test_stdio_transport_real_subprocess():
    t = StdioTransport()
    try:
        c = MCPClient(t)
        assert c.initialize()["serverInfo"]["name"] == "agent-lab-tools"
        r = c.call_tool("get_weather", {"city": ""})
        assert r["ok"] is False  # 空城市走参数校验，不发网络请求
    finally:
        c.close()
