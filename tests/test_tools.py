# -*- coding: utf-8 -*-
"""工具层单测：不发起任何网络请求。"""
from src.tools import TOOL_SCHEMAS, dispatch, fetch_web, get_weather, search_files


def test_schema_defines_three_tools():
    names = {t["function"]["name"] for t in TOOL_SCHEMAS}
    assert names == {"get_weather", "fetch_web", "search_files"}


def test_dispatch_rejects_unknown_tool():
    r = dispatch("no_such_tool", {})
    assert r["ok"] is False and "未知工具" in r["error"]


def test_dispatch_rejects_invalid_json_arguments():
    r = dispatch("get_weather", "{not json")
    assert r["ok"] is False and "JSON" in r["error"]


def test_dispatch_rejects_empty_city_without_network():
    r = dispatch("get_weather", {"city": ""})
    assert r["ok"] is False


def test_fetch_web_rejects_non_http_scheme():
    r = fetch_web("file:///etc/passwd")
    assert r["ok"] is False


def test_search_files_finds_keyword(tmp_path):
    (tmp_path / "a.py").write_text("compute HPWL here", encoding="utf-8")
    (tmp_path / "b.md").write_text("nothing relevant", encoding="utf-8")
    r = search_files("HPWL", root=str(tmp_path))
    assert r["ok"] is True
    assert r["count"] == 1
    assert r["files"] == ["a.py"]


def test_search_files_rejects_empty_keyword(tmp_path):
    assert search_files("", root=str(tmp_path))["ok"] is False


def test_get_weather_rejects_empty_city():
    assert get_weather("")["ok"] is False
