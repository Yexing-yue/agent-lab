# -*- coding: utf-8 -*-
"""Trace 单测：旁路只读、事件可回读、禁用时零副作用。"""
import pytest

from src.trace import EVENTS, NULL_TRACE, TraceWriter, quantile, read_traces


def test_writer_emits_and_reads_back(tmp_path):
    p = tmp_path / "run.jsonl"
    t = TraceWriter(p, task_id="T01")
    assert t.enabled
    t.emit("run_start", question="q", config={"model": "m"})
    t.emit("tool_execution", round=1, name="search_files", ok=True, latency_ms=1.2)
    t.emit("run_end", rounds=2, total_ms=3.4, exhausted=False)
    events = read_traces(p)
    assert [e["event"] for e in events] == ["run_start", "tool_execution", "run_end"]
    assert events[0]["task_id"] == "T01" and events[0]["config"] == {"model": "m"}
    assert all("ts_ms" in e for e in events)


def test_rerun_is_idempotent(tmp_path):
    p = tmp_path / "run.jsonl"
    TraceWriter(p, task_id="A").emit("run_start")
    TraceWriter(p, task_id="B").emit("run_start")
    events = read_traces(p)
    assert len(events) == 1 and events[0]["task_id"] == "B"


def test_null_trace_has_no_side_effect(tmp_path):
    assert not NULL_TRACE.enabled
    NULL_TRACE.emit("run_start")
    assert list(tmp_path.iterdir()) == []


def test_unknown_event_rejected(tmp_path):
    t = TraceWriter(tmp_path / "x.jsonl")
    with pytest.raises(ValueError):
        t.emit("not_an_event")


def test_quantile():
    assert quantile([], 0.95) == 0.0
    assert quantile([1, 2, 3, 4], 0.5) == 2.5
    assert quantile([10], 0.95) == 10


def test_read_traces_directory(tmp_path):
    for name in ("a", "b"):
        TraceWriter(tmp_path / f"{name}.jsonl", task_id=name).emit("run_start")
    assert len(read_traces(tmp_path)) == 2
    assert set(EVENTS) >= {"run_start", "rag", "llm_response", "tool_execution", "run_end"}
