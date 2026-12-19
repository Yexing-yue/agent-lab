# -*- coding: utf-8 -*-
"""
最小可运行的本地 RAG（检索增强生成）：切片 → 检索 → 片段回灌。

【概念边界，面试必须讲清】
  RAG 不是「给模型加知识」，而是「改这一次请求的上下文」：
  在 client.chat(messages) 之前，把检索到的片段拼进 messages。
  因此它属于输入侧，与 Function Calling（请求后由模型决定调用工具）分属两层，
  不该被实现成第 4 个工具。

【为什么用 BM25 式词频而不是向量库】
  1. 零外部依赖、零 embedding API 调用，完全可复现；
  2. 语料是本仓库的 .md/.py 文档，规模小、术语密集（HPWL、tool_call_id…），
     词频检索对"精确术语"命中率高于需要训练的语义检索；
  3. 检索质量可被自动测量：eval/rag_eval.py 用 tasks.jsonl 的 15 个判定串
     算 recall@k / hit_rate@k / mrr，不靠"感觉效果不错"。
  代价：不做语义召回，同义改写命中率有限 —— 写进报告局限，不掩饰。

【语料边界：防止评测集泄漏】
  只索引「公开资料」白名单（src/、README.md、requirements.txt、docs/），
  绝不索引 eval/、tests/、traces/、bench/、results/ 等评测与测量产物。
  原因：tasks.jsonl 含 expected_answer_contains，metrics*.json 的 per_task
  含真实 answer，traces/*.jsonl 含完整事件流；若被检索，RAG 等于把答案
  直接送进 messages，A/B 结果失去意义（数据泄漏）。这是评测方法论问题，
  不是性能优化。默认白名单即生效，无需调用方传参。

【三步】
  _build()  按固定行数切块，中文按字、英文数字按词切 token，建倒排；
  retrieve() 用 idf 加权的词频打分（BM25 的简化形式），返回 top-k；
  build_context() 把 top-k 片段拼成带来源标注的上下文文本。
"""
from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path

EXTS = {".md", ".py", ".txt", ".json", ".jsonl", ".yml", ".yaml"}
SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", "node_modules", ".pytest_cache"}
# 语料白名单：只把这些顶层路径当作「可给 Agent 参考的资料」。
# 任何评测集 / 指标 / Trace / 压测结果都不在索引范围内。
DEFAULT_CORPUS = ("src", "README.md", "requirements.txt", "docs")
_TOKEN_RE = re.compile(r"[a-zA-Z0-9_]+|[\u4e00-\u9fff]")


def tokenize(text: str) -> list[str]:
    """中文按单字、英文/数字按词切分，统一小写。"""
    return [t.lower() for t in _TOKEN_RE.findall(text or "")]


class LocalRetriever:
    def __init__(self, root: Path | str = ".", *, chunk_lines: int = 12,
                 max_chars: int = 1200, corpus: tuple[str, ...] | list[str] | None = None):
        self.root = Path(root).resolve()
        self.chunk_lines = chunk_lines
        self.max_chars = max_chars
        self.corpus = list(corpus if corpus is not None else DEFAULT_CORPUS)
        self.chunks: list[dict] = []
        self._df: Counter = Counter()
        self._build()

    def _iter_files(self):
        """只遍历白名单顶层路径；目录递归，单文件直接读取。"""
        for name in self.corpus:
            target = self.root / name
            if target.is_dir():
                candidates = sorted(target.rglob("*"))
            elif target.is_file():
                candidates = [target]
            else:
                continue  # docs/ 等可选目录不存在时静默跳过
            for path in candidates:
                if not path.is_file() or any(p in SKIP_DIRS for p in path.parts):
                    continue
                if path.suffix.lower() not in EXTS:
                    continue
                yield path

    def _build(self) -> None:
        for path in self._iter_files():
            try:
                lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
            except OSError:
                continue
            rel = str(path.relative_to(self.root))
            for i in range(0, len(lines), self.chunk_lines):
                text = "\n".join(lines[i:i + self.chunk_lines]).strip()
                if not text:
                    continue
                self.chunks.append({"path": rel, "chunk_id": i // self.chunk_lines, "text": text})
        for c in self.chunks:
            for tok in set(tokenize(c["text"])):
                self._df[tok] += 1

    def _idf(self, tok: str) -> float:
        n = len(self.chunks) or 1
        return math.log(1 + n / (1 + self._df.get(tok, 0)))

    def retrieve(self, query: str, k: int = 3) -> list[dict]:
        """返回 [{path, chunk_id, score, text}]，按分数降序，分数为 0 的不返回。"""
        q = Counter(tokenize(query))
        if not q or not self.chunks:
            return []
        scored = []
        for c in self.chunks:
            tf = Counter(tokenize(c["text"]))
            score = sum(count * math.log1p(tf.get(tok, 0)) * self._idf(tok)
                        for tok, count in q.items() if tf.get(tok, 0))
            if score > 0:
                scored.append({**c, "score": round(score, 4)})
        scored.sort(key=lambda x: (-x["score"], x["path"], x["chunk_id"]))
        return scored[:k]

    def build_context(self, query: str, k: int = 3) -> str:
        """把 top-k 片段拼成可插入 messages 的文本，带来源标注、限长。"""
        hits = self.retrieve(query, k)
        if not hits:
            return ""
        parts, total = [], 0
        for h in hits:
            block = f"[来源 {h['path']}#chunk{h['chunk_id']}]\n{h['text']}"
            if total + len(block) > self.max_chars:
                break
            parts.append(block)
            total += len(block)
        return "以下是从本地资料中检索到的片段，仅供回答参考，需注明来源：\n\n" + "\n\n".join(parts)
