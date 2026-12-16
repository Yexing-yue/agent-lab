# -*- coding: utf-8 -*-
"""会话持久化单测。"""
from src.session import SYSTEM_PROMPT, Session


def test_new_session_starts_with_system_prompt(tmp_path):
    s = Session(tmp_path / "session.json")
    assert s.messages[0]["role"] == "system"
    assert SYSTEM_PROMPT in s.messages[0]["content"]


def test_append_persists_and_reloads(tmp_path):
    p = tmp_path / "session.json"
    s = Session(p)
    s.append("user", "成都天气")
    s.append("assistant", "多云")
    reloaded = Session(p)
    assert [m["role"] for m in reloaded.messages] == ["system", "user", "assistant"]
    assert reloaded.messages[-1]["content"] == "多云"


def test_append_supports_extra_fields(tmp_path):
    p = tmp_path / "session.json"
    s = Session(p)
    s.append("tool", "{}", tool_call_id="call_0")
    assert s.messages[-1]["tool_call_id"] == "call_0"


def test_clear_resets_to_system_only(tmp_path):
    p = tmp_path / "session.json"
    s = Session(p)
    s.append("user", "hello")
    s.clear()
    assert len(Session(p).messages) == 1
