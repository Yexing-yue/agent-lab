# -*- coding: utf-8 -*-
"""
结构化执行轨迹（Trace）：把一次任务的每轮事件写成 JSONL。

【为什么需要它 / 面试口径】
  eval/analyze.py 的失败归因是靠「最终答案文本」做启发式猜测（ERROR_MARKERS、
  needle 是否出现）。Trace 让归因直接读结构化事件：模型在第几轮选了哪个工具、
  参数是什么、工具 ok 与否、耗时多少、上下文增长到几条、是否达到轮数上限。
  这就是 ReAct 中 Thought / Action / Observation 的「可观测性」落地，
  也对应 JD 里的「问题归因 / 可观测性 / Agent Harness」。

【设计取舍】
  1. 旁路只读：answer() 默认 trace=None，不传时行为与原先完全一致，
     既有 50 条评测基线不被污染（唯一变量纪律）；
  2. 一行一事件、追加写：进程中断也不会丢掉已发生的事件；
  3. 脱敏：不记录 api_key，messages 只记录条数摘要而非原文；
  4. 一次任务一份文件：便于 eval/trace_report.py 按文件聚合统计。
"""
from __future__ import annotations

import json
import time
from pathlib import Path

EVENTS = (
    "run_start",       # 任务开始：question、脱敏配置摘要
    "rag",             # RAG 命中片段与注入字符数
    "llm_request",     # 每轮请求前的上下文规模与工具清单
    "llm_response",    # 每轮模型返回：content、tool_calls、chunks、耗时
    "tool_execution",  # 每次工具执行：name、arguments、ok、耗时、结果摘要
    "run_end",         # 任务结束：最终答案、总轮数、总耗时、使用的工具
)


class TraceWriter:
    """把事件追加写入 JSONL；path 为 None 时退化为无副作用的空实现。"""

    def __init__(self, path: Path | str | None, *, task_id: str | None = None):
        self.path = Path(path) if path is not None else None
        self.task_id = task_id
        self._t0 = time.perf_counter()
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # 覆盖而非追加：一次任务一份文件，重跑幂等
            self.path.write_text("", encoding="utf-8")

    @property
    def enabled(self) -> bool:
        return self.path is not None

    def emit(self, event: str, **fields) -> None:
        if event not in EVENTS:
            raise ValueError(f"未知事件类型：{event}")
        if not self.enabled:
            return
        rec = {
            "event": event,
            "ts_ms": round((time.perf_counter() - self._t0) * 1000, 2),
            "task_id": self.task_id,
        }
        rec.update(fields)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")


NULL_TRACE = TraceWriter(None)


def read_traces(path: Path | str) -> list[dict]:
    """读取一个目录下所有 .jsonl，或单个 .jsonl 文件，返回事件列表。"""
    p = Path(path)
    files = sorted(p.glob("*.jsonl")) if p.is_dir() else [p]
    events: list[dict] = []
    for f in files:
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.strip():
                events.append(json.loads(line))
    return events


def quantile(values: list[float], q: float) -> float:
    """线性插值分位数；空列表返回 0.0。用于 P50 / P95。"""
    if not values:
        return 0.0
    s = sorted(values)
    pos = (len(s) - 1) * q
    lo, hi = int(pos), min(int(pos) + 1, len(s) - 1)
    return round(s[lo] + (s[hi] - s[lo]) * (pos - lo), 4)
