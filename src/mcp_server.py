# -*- coding: utf-8 -*-
"""
MCP stdio 服务入口：python -m src.mcp_server

按行读取 JSON-RPC 2.0 请求，按行输出响应。可用管道手工验证：
  echo '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | python -m src.mcp_server
"""
from __future__ import annotations

from src.mcp import MCPServer

if __name__ == "__main__":
    MCPServer().serve_stdio()
