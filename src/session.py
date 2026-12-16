# -*- coding: utf-8 -*-
"""
会话历史持久化：把 messages 列表存成 JSON 文件，便于复查多轮上下文。

设计取舍：用文件而非内存，是为了面试时能打开 .sessions/*.json 证明
「对话历史确实被保留」；规模 larger 时可替换为 SQLite，接口保持不变。
"""
from __future__ import annotations

import json
from pathlib import Path

from src.config import ROOT

SYSTEM_PROMPT = (
    "你是一个会通过工具获取信息来回答问题的助手。"
    "需要外部信息时调用合适的工具；拿到工具结果后，用中文给出简洁的最终答案。"
    "若工具调用失败，如实说明失败原因，不要编造数据。"
)


class Session:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path else ROOT / ".sessions" / "default.json"
        self._messages: list[dict] = []
        self.load()

    def load(self) -> list[dict]:
        if self.path.exists():
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self._messages = data if isinstance(data, list) else []
        else:
            self._messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        return self.messages

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(self._messages, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def append(self, role: str, content: str, **extra) -> None:
        msg = {"role": role, "content": content}
        msg.update(extra)
        self._messages.append(msg)
        self.save()

    @property
    def messages(self) -> list[dict]:
        return list(self._messages)

    def clear(self) -> None:
        self._messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        self.save()
