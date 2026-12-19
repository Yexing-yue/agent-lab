# -*- coding: utf-8 -*-
"""
最小 MCP 兼容协议层：把「工具清单 + 调用协议」从 Agent 里抽出来。

【概念边界，面试必须讲清】
  MCP 是协议层，不是推理层。它不改变 agent.py 的主循环：
  原来 client.chat(messages, tools=TOOL_SCHEMAS) → dispatch(name, args)，
  现在只是把 TOOL_SCHEMAS 与 dispatch 换成「通过协议问出来的清单」与
  「通过协议发出去的调用」。所以 "用了 MCP 所以 Agent 更聪明" 是错的。

【实现范围】
  手写最小 JSON-RPC 2.0，支持 MCP 的三类核心方法：
    initialize   → 返回协议版本与能力
    tools/list   → 返回 {name, description, inputSchema}
    tools/call   → 走现有 dispatch，返回结构化结果
  两种传输：
    InProcessTransport：直接调 MCPServer.handle，零子进程，用于单测；
    StdioTransport：真实启动 `python -m src.mcp_server` 子进程，
                    按行收发 JSON-RPC（MCP stdio 传输的实际形态）。
  不引入官方 SDK，是为了让协议本身可见、可讲、可测。
"""
from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from src.tools import TOOL_SCHEMAS, dispatch

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "agent-lab-tools"


class ToolRegistry:
    """把 OpenAI function calling schemas 映射为 MCP 工具清单。"""

    def __init__(self, schemas: list[dict] | None = None,
                 dispatcher: Callable[..., dict] | None = None):
        self.schemas = schemas if schemas is not None else TOOL_SCHEMAS
        self.dispatcher = dispatcher or dispatch

    def list_tools(self) -> list[dict]:
        return [
            {
                "name": s["function"]["name"],
                "description": s["function"]["description"],
                "inputSchema": s["function"]["parameters"],
            }
            for s in self.schemas
        ]

    def call_tool(self, name: str, arguments: dict) -> dict:
        return self.dispatcher(name, arguments)

    def as_openai_tools(self) -> list[dict]:
        """协议清单 → OpenAI function calling 格式，供 agent 注入。"""
        return [
            {"type": "function", "function": {
                "name": t["name"], "description": t["description"], "parameters": t["inputSchema"],
            }}
            for t in self.list_tools()
        ]


class MCPServer:
    def __init__(self, registry: ToolRegistry | None = None):
        self.registry = registry or ToolRegistry()

    def handle(self, request: dict) -> dict:
        """处理单条 JSON-RPC 2.0 请求，返回响应字典。"""
        rid = request.get("id")
        base = {"jsonrpc": "2.0", "id": rid}
        method, params = request.get("method"), request.get("params") or {}
        try:
            if method == "initialize":
                result = {"protocolVersion": PROTOCOL_VERSION,
                          "capabilities": {"tools": {}},
                          "serverInfo": {"name": SERVER_NAME, "version": "0.1.0"}}
            elif method == "tools/list":
                result = {"tools": self.registry.list_tools()}
            elif method == "tools/call":
                name = params.get("name")
                if not name:
                    return {**base, "error": {"code": -32602, "message": "缺少 name 参数"}}
                result = {"content": self.registry.call_tool(name, params.get("arguments") or {}),
                          "isError": False}
            else:
                return {**base, "error": {"code": -32601, "message": f"未知方法：{method}"}}
            return {**base, "result": result}
        except Exception as exc:
            return {**base, "error": {"code": -32603, "message": f"{type(exc).__name__}: {exc}"}}

    def serve_stdio(self) -> None:
        """按行读 JSON-RPC 请求、按行写响应，用于 stdio 传输。"""
        if hasattr(sys.stdin, "reconfigure"):
            sys.stdin.reconfigure(encoding="utf-8")
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError:
                print(json.dumps({"jsonrpc": "2.0", "id": None,
                                  "error": {"code": -32700, "message": "非法 JSON"}},
                                 ensure_ascii=False), flush=True)
                continue
            if isinstance(req, dict) and "id" not in req:  # notification，无需响应
                continue
            print(json.dumps(self.handle(req), ensure_ascii=False), flush=True)


class InProcessTransport:
    """零子进程：直接把请求交给 server.handle，用于单测与快速验证。"""

    def __init__(self, server: MCPServer | None = None):
        self.server = server or MCPServer()

    def __call__(self, request: dict) -> dict:
        return self.server.handle(request)

    def close(self) -> None:
        pass


class StdioTransport:
    """真实 stdio 子进程传输：每行一条 JSON-RPC。"""

    def __init__(self, cwd: Path | str | None = None):
        root = Path(cwd) if cwd else Path(__file__).resolve().parent.parent
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "src.mcp_server"],
            cwd=str(root), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding="utf-8", bufsize=1,
        )

    def __call__(self, request: dict) -> dict:
        if self.proc.poll() is not None:
            raise RuntimeError("MCP server 子进程已退出")
        self.proc.stdin.write(json.dumps(request, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError("MCP server 未返回响应")
        return json.loads(line)

    def close(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()


class MCPClient:
    def __init__(self, transport: Callable[[dict], dict] | None = None):
        self.transport = transport or InProcessTransport()
        self._id = 0

    def _request(self, method: str, params: dict | None = None) -> dict:
        self._id += 1
        resp = self.transport({"jsonrpc": "2.0", "id": self._id,
                               "method": method, "params": params or {}})
        if "error" in resp:
            raise RuntimeError(f"MCP {method} 失败：{resp['error']}")
        return resp["result"]

    def initialize(self) -> dict:
        return self._request("initialize")

    def list_tools(self) -> list[dict]:
        return self._request("tools/list")["tools"]

    def call_tool(self, name: str, arguments: dict) -> dict:
        return self._request("tools/call", {"name": name, "arguments": arguments})["content"]

    def openai_tools(self) -> list[dict]:
        """协议清单 → OpenAI tools 参数，供 answer(tool_schemas=...) 注入。"""
        return [
            {"type": "function", "function": {
                "name": t["name"], "description": t["description"], "parameters": t["inputSchema"],
            }}
            for t in self.list_tools()
        ]

    def close(self) -> None:
        close = getattr(self.transport, "close", None)
        if close:
            close()
