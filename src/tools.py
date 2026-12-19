# -*- coding: utf-8 -*-
"""
三个自定义工具 + OpenAI Function Calling Schema。

重要：工具后端调用的是真实外部服务 / 本地文件系统，**不返回编造数据**。
失败时返回 {"ok": False, "error": "..."}，由 Agent 如实转述。
评测衡量的是「工具选择与结果整合链路」，不是天气数据本身的准确性；
这一点必须写进 results/report.md 的口径与局限。
"""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "查询指定城市的当前天气实况（温度、天气描述）。仅当问题涉及天气、气温、是否下雨且给出城市名时调用；参数 city 必填。返回 ok / city / desc / temp_C；失败时返回 ok=false 与 error，需如实转述，不要编造天气。不要用于网页或本地文件检索。",
            "parameters": {
                "type": "object",
                "properties": {"city": {"type": "string", "description": "城市名，如 成都"}},
                "required": ["city"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_web",
            "description": "抓取指定 http/https 网页并提取 title 标签文本。仅当用户提供完整 URL 且要求网页标题时调用；参数 url 必填。返回 ok / url / title；失败时返回 ok=false 与 error。不要用于本地文件检索或天气查询。",
            "parameters": {
                "type": "object",
                "properties": {"url": {"type": "string", "description": "完整 URL"}},
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_files",
            "description": "在本地仓库文本文件（py / md / txt / json / jsonl / yml / yaml）中检索包含关键字的文件，返回匹配相对路径列表。仅当用户要求查找或检索本地代码、文档中的关键字时调用；参数 keyword 必填，root 可选且默认为当前目录。返回 ok / keyword / count / files；不要用于天气或网页。",
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string", "description": "要检索的关键字"},
                    "root": {"type": "string", "description": "检索根目录，默认当前目录"},
                },
                "required": ["keyword"],
            },
        },
    },
]

_TIMEOUT = 6
_MAX_BYTES = 512 * 1024
_SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", "node_modules", ".pytest_cache"}


def get_weather(city: str) -> dict:
    """调用 wttr.in 公开接口（无需密钥）。网络不可用时不编造，直接返回错误。"""
    city = (city or "").strip()
    if not city:
        return {"ok": False, "error": "city 不能为空"}
    url = "https://wttr.in/" + urllib.parse.quote(city) + "?format=j1"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "agent-lab/0.1"})
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
            data = json.loads(resp.read(_MAX_BYTES).decode("utf-8", "ignore"))
        cur = data["current_condition"][0]
        return {
            "ok": True,
            "city": city,
            "desc": cur.get("weatherDesc", [{}])[0].get("value", ""),
            "temp_C": cur.get("temp_C"),
            "source": "wttr.in",
        }
    except Exception as exc:
        return {"ok": False, "city": city, "error": f"天气服务不可用：{type(exc).__name__}: {exc}"}


def fetch_web(url: str) -> dict:
    """抓取网页标题。仅允许 http/https，限制读取字节数。"""
    parsed = urlparse(url or "")
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return {"ok": False, "error": "仅允许合法的 http/https URL"}
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "agent-lab/0.1"})
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
            html = resp.read(_MAX_BYTES).decode("utf-8", "ignore")
        m = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
        title = re.sub(r"\s+", " ", m.group(1)).strip() if m else "(未找到 title)"
        return {"ok": True, "url": url, "title": title}
    except Exception as exc:
        return {"ok": False, "url": url, "error": f"抓取失败：{type(exc).__name__}: {exc}"}


def search_files(keyword: str, root: str = ".", limit: int = 20) -> dict:
    """在文本文件中检索关键字，返回相对路径列表。"""
    keyword = (keyword or "").strip()
    if not keyword:
        return {"ok": False, "error": "keyword 不能为空"}
    base = Path(root).resolve()
    if not base.exists():
        return {"ok": False, "error": f"目录不存在：{base}"}
    hits: list[str] = []
    for path in base.rglob("*"):
        if len(hits) >= limit:
            break
        if not path.is_file() or any(p in _SKIP_DIRS for p in path.parts):
            continue
        if path.suffix.lower() not in {".py", ".md", ".txt", ".json", ".jsonl", ".yml", ".yaml"}:
            continue
        try:
            if keyword.lower() in path.read_text(encoding="utf-8", errors="ignore").lower():
                hits.append(str(path.relative_to(base)))
        except OSError:
            continue
    return {"ok": True, "keyword": keyword, "root": str(base), "count": len(hits), "files": hits}


_REGISTRY = {
    "get_weather": get_weather,
    "fetch_web": fetch_web,
    "search_files": search_files,
}


def dispatch(name: str, arguments: dict | str) -> dict:
    """执行工具；未知工具名返回明确错误，不让模型拿到模糊结果。"""
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments or "{}")
        except json.JSONDecodeError as exc:
            return {"ok": False, "error": f"arguments 不是合法 JSON：{exc}"}
    fn = _REGISTRY.get(name)
    if fn is None:
        return {"ok": False, "error": f"未知工具：{name}"}
    try:
        return fn(**(arguments or {}))
    except TypeError as exc:
        return {"ok": False, "error": f"工具参数不匹配：{exc}"}
