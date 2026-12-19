# -*- coding: utf-8 -*-
"""RAG 单测：切片、检索命中、来源标注、限长、空语料与语料边界。"""
from pathlib import Path

from src.rag import DEFAULT_CORPUS, LocalRetriever, tokenize

FIXTURE_CORPUS = ["eda.md", "agent.py"]


def make_corpus(tmp_path):
    (tmp_path / "eda.md").write_text("HPWL 线长指标\n网格密度统计\n核心区利用率", encoding="utf-8")
    (tmp_path / "agent.py").write_text("def dispatch(name):\n    return TOOL_SCHEMAS", encoding="utf-8")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "junk.md").write_text("HPWL should be skipped", encoding="utf-8")
    return tmp_path


def test_tokenize_mixed_chinese_english():
    assert "hpwl" in tokenize("计算 HPWL 线长")
    assert "线" in tokenize("线长")


def test_retrieve_hits_relevant_chunk(tmp_path):
    r = LocalRetriever(make_corpus(tmp_path), chunk_lines=1, corpus=FIXTURE_CORPUS)
    assert len(r.chunks) == 5  # .venv 目录被跳过
    hits = r.retrieve("HPWL 线长", k=3)
    assert hits and hits[0]["score"] > 0
    assert any("HPWL" in h["text"] for h in hits)
    assert all(".venv" not in h["path"] for h in hits)


def test_build_context_has_source_and_limit(tmp_path):
    r = LocalRetriever(make_corpus(tmp_path), chunk_lines=1, max_chars=90, corpus=FIXTURE_CORPUS)
    ctx = r.build_context("HPWL", k=3)
    assert ctx and "[来源" in ctx and len(ctx) < 220


def test_empty_corpus_returns_no_hits(tmp_path):
    r = LocalRetriever(tmp_path / "missing", chunk_lines=2)
    assert r.chunks == []
    assert r.retrieve("anything", k=3) == []
    assert r.build_context("anything") == ""


def test_scores_sorted_descending(tmp_path):
    r = LocalRetriever(make_corpus(tmp_path), chunk_lines=1, corpus=FIXTURE_CORPUS)
    scores = [h["score"] for h in r.retrieve("HPWL dispatch", k=5)]
    assert scores == sorted(scores, reverse=True)


def test_default_corpus_excludes_eval_artifacts():
    """防评测集泄漏：默认语料不得包含任何评测/测量产物目录。"""
    root = Path(__file__).resolve().parent.parent
    r = LocalRetriever(root)
    assert r.corpus == list(DEFAULT_CORPUS)
    assert r.chunks, "默认白名单语料不应为空"
    forbidden = ("eval/", "eval\\", "traces/", "traces\\", "bench/", "bench\\",
                 "results/", "results\\", "tests/", "tests\\")
    bad = [c["path"] for c in r.chunks if c["path"].startswith(forbidden)]
    assert not bad, f"语料边界被破坏，泄漏文件：{bad[:5]}"
    assert all(not c["path"].startswith(".venv") for c in r.chunks)
