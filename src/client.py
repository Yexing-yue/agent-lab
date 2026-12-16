# -*- coding: utf-8 -*-
"""
LLM 客户端：流式输出 + 超时 + 指数退避重试。

重试分类（这是 bench/run_bench.py 故障注入模型的现实对应）：
  - RetryableError：超时、连接错误、429、5xx —— 可重试；
  - PermanentError：401 / 400 / 参数错误 —— 不可重试，立即失败。
退避：base_delay * 2**attempt。注意重试会推高尾部延迟（P95），这是显式权衡。

transport 参数用于单元测试注入假实现，仅验证重试逻辑，不用于产出简历数字。
"""
from __future__ import annotations

import json
import time
from typing import Any, Callable

from src.config import Config


class RetryableError(Exception):
    """可重试故障（超时 / 限流 / 服务端错误）。"""


class PermanentError(Exception):
    """不可重试故障（鉴权 / 请求参数错误）。"""


def _classify(exc: Exception) -> Exception:
    """把 openai SDK 的异常映射为本项目两类故障。"""
    status = getattr(exc, "status_code", None)
    name = type(exc).__name__
    if status in (401, 403, 400, 404, 422):
        return PermanentError(f"{name}: {exc}")
    if status == 429 or (isinstance(status, int) and status >= 500):
        return RetryableError(f"{name}: {exc}")
    if any(k in name for k in ("Timeout", "Connection", "APIConnection", "RateLimit")):
        return RetryableError(f"{name}: {exc}")
    # 未知异常保守归为不可重试，避免无限重试放大问题
    return PermanentError(f"unclassified {name}: {exc}")


class LLMClient:
    def __init__(self, cfg: Config, transport: Callable[..., Any] | None = None):
        self.cfg = cfg
        self._transport = transport
        self._sdk = None

    # ---- 底层：真实 SDK 调用 ----
    def _sdk_client(self):
        if self._sdk is None:
            try:
                from openai import OpenAI
            except ImportError as exc:  # pragma: no cover
                raise RuntimeError("缺少 openai SDK，请先执行 pip install -r requirements.txt") from exc
            self._sdk = OpenAI(
                api_key=self.cfg.api_key,
                base_url=self.cfg.base_url,
                timeout=self.cfg.timeout_s,
            )
        return self._sdk

    def _call_sdk(self, payload: dict) -> Any:
        try:
            return self._sdk_client().chat.completions.create(**payload)
        except Exception as exc:
            raise _classify(exc) from exc

    # ---- 统一返回结构 ----
    @staticmethod
    def _normalize(resp: Any, chunks: int) -> dict:
        """把 SDK 响应 / 流分片归一为 {content, tool_calls, chunks}。"""
        if isinstance(resp, dict):  # 测试注入的假 transport
            return {
                "content": resp.get("content"),
                "tool_calls": resp.get("tool_calls", []),
                "chunks": chunks,
            }
        choice = resp.choices[0]
        msg = getattr(choice, "message", None) or getattr(choice, "delta", None)
        tool_calls = []
        for tc in getattr(msg, "tool_calls", None) or []:
            fn = getattr(tc, "function", tc)
            tool_calls.append({
                "id": getattr(tc, "id", "") or "",
                "name": getattr(fn, "name", ""),
                "arguments": getattr(fn, "arguments", "") or "{}",
            })
        return {
            "content": getattr(msg, "content", None),
            "tool_calls": tool_calls,
            "chunks": chunks,
        }

    def _build_payload(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        payload: dict = {"model": self.cfg.model, "messages": messages}
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        return payload

    def iter_stream(self, messages: list[dict], tools: list[dict] | None = None):
        """真·流式：逐片段 yield 文本，带与非流式一致的重试分类。

        注意：SDK 的流式异常发生在迭代过程中，不在 create() 调用的 try 内，
        因此这里显式对迭代期异常做 _classify，否则会被误判为不可重试。
        """
        payload = self._build_payload(messages, tools)
        if self._transport is not None:
            r = self._transport(dict(payload, stream=True))
            if isinstance(r, dict):
                yield r.get("content") or ""
            else:
                for piece in r:
                    yield getattr(getattr(piece.choices[0], "delta", None), "content", None) or ""
            return

        last_exc: Exception | None = None
        for attempt in range(self.cfg.max_retries + 1):
            try:
                stream_obj = self._call_sdk(dict(payload, stream=True))
                for piece in stream_obj:
                    if not piece.choices:
                        continue
                    delta = piece.choices[0].delta
                    text = getattr(delta, "content", None)
                    if text:
                        yield text
                return
            except RetryableError as exc:
                last_exc = exc
                if attempt >= self.cfg.max_retries:
                    break
                time.sleep(self.cfg.base_delay_s * (2 ** attempt))
            except PermanentError:
                raise
            except Exception as exc:
                mapped = _classify(exc)
                if isinstance(mapped, RetryableError):
                    last_exc = mapped
                    if attempt >= self.cfg.max_retries:
                        break
                    time.sleep(self.cfg.base_delay_s * (2 ** attempt))
                    continue
                raise mapped from exc
        raise RetryableError(f"流式请求重试 {self.cfg.max_retries} 次后仍失败：{last_exc}")

    def chat(self, messages: list[dict], tools: list[dict] | None = None,
             stream: bool = False) -> dict:
        """发起一次对话请求，带指数退避重试。返回归一化结果。"""
        if stream:
            chunks, parts = 0, []
            for piece in self.iter_stream(messages, tools):
                chunks += 1
                parts.append(piece)
            return {"content": "".join(parts), "tool_calls": [], "chunks": chunks}

        payload = self._build_payload(messages, tools)
        last_exc: Exception | None = None
        for attempt in range(self.cfg.max_retries + 1):
            try:
                if self._transport is not None:
                    return self._normalize(self._transport(payload), 1)
                return self._normalize(self._call_sdk(payload), 1)
            except RetryableError as exc:
                last_exc = exc
                if attempt >= self.cfg.max_retries:
                    break
                time.sleep(self.cfg.base_delay_s * (2 ** attempt))
            except PermanentError:
                raise
        raise RetryableError(f"重试 {self.cfg.max_retries} 次后仍失败：{last_exc}")


def tool_result_message(tool_call_id: str, result: Any) -> dict:
    """构造回灌给模型的 tool 消息。"""
    return {
        "role": "tool",
        "tool_call_id": tool_call_id,
        "content": json.dumps(result, ensure_ascii=False),
    }
