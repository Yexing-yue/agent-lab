# -*- coding: utf-8 -*-
"""重试逻辑单测：用注入的 transport 验证分类与退避，不触网、不消耗 token。"""
from src.client import PermanentError, RetryableError, LLMClient, _classify
from src.config import Config


def make_cfg(**kw):
    base = dict(
        api_key="test-key",
        base_url="https://example.invalid/v1",
        model="test-model",
        max_rounds=4,
        timeout_s=1.0,
        max_retries=2,
        base_delay_s=0.0,  # 单测不等真实退避
    )
    base.update(kw)
    return Config(**base)


def test_retryable_failure_recovers_on_third_attempt():
    state = {"n": 0}

    def transport(payload):
        state["n"] += 1
        if state["n"] < 3:
            raise RetryableError("simulated timeout")
        return {"content": "ok", "tool_calls": []}

    result = LLMClient(make_cfg(), transport=transport).chat(
        [{"role": "user", "content": "hi"}]
    )
    assert result["content"] == "ok"
    assert state["n"] == 3


def test_permanent_failure_is_not_retried():
    state = {"n": 0}

    def transport(payload):
        state["n"] += 1
        raise PermanentError("invalid api key")

    try:
        LLMClient(make_cfg(), transport=transport).chat([{"role": "user", "content": "hi"}])
    except PermanentError:
        pass
    else:
        raise AssertionError("应抛出 PermanentError")
    assert state["n"] == 1


def test_retry_exhaustion_raises():
    state = {"n": 0}

    def transport(payload):
        state["n"] += 1
        raise RetryableError("always down")

    try:
        LLMClient(make_cfg(), transport=transport).chat([{"role": "user", "content": "hi"}])
    except RetryableError:
        pass
    else:
        raise AssertionError("应抛出 RetryableError")
    assert state["n"] == 3  # 首次 + 2 次重试


def test_classify_maps_status_codes():
    class Fake(Exception):
        def __init__(self, code):
            super().__init__("fake")
            self.status_code = code

    assert isinstance(_classify(Fake(429)), RetryableError)
    assert isinstance(_classify(Fake(503)), RetryableError)
    assert isinstance(_classify(Fake(401)), PermanentError)
    assert isinstance(_classify(Fake(400)), PermanentError)


def test_tool_payload_includes_schemas():
    captured = {}

    def transport(payload):
        captured.update(payload)
        return {"content": "ok", "tool_calls": []}

    tools = [{"type": "function", "function": {"name": "x"}}]
    LLMClient(make_cfg(), transport=transport).chat(
        [{"role": "user", "content": "hi"}], tools=tools
    )
    assert captured["tools"] == tools
    assert captured["tool_choice"] == "auto"
