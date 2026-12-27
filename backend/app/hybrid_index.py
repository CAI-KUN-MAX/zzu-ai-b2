"""Lightweight bilingual BM25 inverted index, persistent NumPy vector index, and RRF fusion.

Pure standard library + numpy (already installed). Never calls character 2-gram
similarity "embedding" or "semantic vector matching".
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterable

import numpy as np

DEFAULT_VECTOR_PREFIX = Path(__file__).resolve().parents[1] / "catalogue" / "job_embeddings.v1"

_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9+#._-]{1,30}|[\u4e00-\u9fff]+")
_STOP_TOKENS = frozenset({
    "岗位", "职责", "任职", "要求", "负责", "参与", "协助", "完成", "工作", "相关",
    "具备", "具有", "良好", "优秀", "优先", "以上", "学历", "专业", "经验", "能力",
    "团队", "沟通", "协作", "熟练", "掌握", "熟悉", "了解", "能够", "进行", "开展",
    "推动", "优化", "提升", "支持", "配合", "以及", "或者", "并且", "根据", "公司",
    "业务", "产品", "项目", "系统", "技术", "开发", "设计", "管理", "运营", "分析",
})


def jd_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def tokenize_bm25(text: str) -> list[str]:
    """Bilingual tokenizer: ASCII technical tokens + Chinese character bigrams."""
    tokens: list[str] = []
    for match in _TOKEN_RE.findall(text.lower()):
        if match[0].isascii():
            if len(match) >= 2 and match not in _STOP_TOKENS:
                tokens.append(match)
        else:
            n = len(match)
            if n == 1:
                continue
            for i in range(n - 1):
                gram = match[i:i + 2]
                if gram not in _STOP_TOKENS:
                    tokens.append(gram)
    return tokens


class BM25Index:
    """In-memory Okapi BM25 inverted index for fast lexical recall across 1k-50k jobs."""

    def __init__(self, k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.doc_count = 0
        self.avgdl = 0.0
        self.doc_lens: dict[str, int] = {}
        self.postings: dict[str, list[tuple[str, int]]] = {}
        self.idf: dict[str, float] = {}

    @classmethod
    def build(cls, docs: dict[str, str], k1: float = 1.5, b: float = 0.75) -> "BM25Index":
        index = cls(k1=k1, b=b)
        postings: dict[str, list[tuple[str, int]]] = defaultdict(list)
        total_len = 0
        for doc_id, text in docs.items():
            tokens = tokenize_bm25(text)
            dl = len(tokens)
            index.doc_lens[doc_id] = dl
            total_len += dl
            for term, tf in Counter(tokens).items():
                postings[term].append((doc_id, tf))
        n = len(docs)
        index.doc_count = n
        index.avgdl = (total_len / n) if n else 0.0
        index.postings = dict(postings)
        index.idf = {
            term: math.log(1.0 + (n - len(plist) + 0.5) / (len(plist) + 0.5))
            for term, plist in index.postings.items()
        }
        return index

    def score(self, query: str, candidate_ids: set[str] | None = None) -> dict[str, float]:
        if not self.doc_count or not self.avgdl:
            return {}
        q_terms = set(tokenize_bm25(query))
        if not q_terms:
            return {}
        scores: dict[str, float] = defaultdict(float)
        k1 = self.k1
        b = self.b
        avgdl = self.avgdl
        for term in q_terms:
            plist = self.postings.get(term)
            if not plist:
                continue
            idf = self.idf[term]
            for doc_id, tf in plist:
                if candidate_ids is not None and doc_id not in candidate_ids:
                    continue
                dl = self.doc_lens[doc_id]
                denom = tf + k1 * (1.0 - b + b * dl / avgdl)
                scores[doc_id] += idf * (tf * (k1 + 1.0)) / denom
        return dict(scores)


class PersistentVectorIndex:
    """Disk-backed unit-normalized float32 vector matrix with per-job JD hash verification."""

    def __init__(
        self,
        model: str = "",
        dimensions: int = 0,
        job_ids: list[str] | None = None,
        hashes: list[str] | None = None,
        matrix: np.ndarray | None = None,
    ):
        self.model = model
        self.dimensions = dimensions
        self.job_ids = list(job_ids or [])
        self.hashes = list(hashes or [])
        self.matrix = matrix if matrix is not None else np.zeros((0, dimensions), dtype=np.float32)
        self._row_by_id = {jid: idx for idx, jid in enumerate(self.job_ids)}

    @property
    def available(self) -> bool:
        return bool(self.job_ids) and self.matrix.ndim == 2 and self.matrix.shape[0] == len(self.job_ids)

    def has_valid(self, job_id: str, jd_text: str) -> bool:
        idx = self._row_by_id.get(job_id)
        return idx is not None and self.hashes[idx] == jd_sha256(jd_text)

    def get_vector(self, job_id: str, jd_text: str) -> np.ndarray | None:
        idx = self._row_by_id.get(job_id)
        if idx is None or self.hashes[idx] != jd_sha256(jd_text):
            return None
        return self.matrix[idx]

    def search(
        self,
        query_vector: Iterable[float],
        candidate_ids: set[str] | None = None,
        top_k: int = 50,
    ) -> list[tuple[str, float]]:
        if not self.available:
            return []
        q = np.asarray(list(query_vector), dtype=np.float32)
        if q.ndim != 1 or q.shape[0] != self.dimensions:
            return []
        norm = float(np.linalg.norm(q))
        if not norm or not math.isfinite(norm):
            return []
        q = q / norm

        if candidate_ids is not None:
            indices = [self._row_by_id[jid] for jid in candidate_ids if jid in self._row_by_id]
            if not indices:
                return []
            sub_matrix = self.matrix[indices]
            sims = np.clip(sub_matrix @ q, -1.0, 1.0)
            pairs = [(self.job_ids[indices[i]], float(sims[i])) for i in range(len(indices))]
        else:
            sims = np.clip(self.matrix @ q, -1.0, 1.0)
            pairs = [(self.job_ids[i], float(sims[i])) for i in range(len(self.job_ids))]

        pairs.sort(key=lambda pair: (-pair[1], pair[0]))
        return pairs[:top_k]

    @classmethod
    def load(cls, prefix: Path = DEFAULT_VECTOR_PREFIX) -> "PersistentVectorIndex":
        meta_path = Path(str(prefix) + ".meta.json")
        npz_path = Path(str(prefix) + ".npz")
        if not meta_path.exists() or not npz_path.exists():
            return cls()
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            with np.load(npz_path) as data:
                matrix = np.asarray(data["vectors"], dtype=np.float32)
            job_ids = list(meta["job_ids"])
            hashes = list(meta["hashes"])
            dimensions = int(meta["dimensions"])
            if matrix.ndim != 2 or matrix.shape != (len(job_ids), dimensions) or len(hashes) != len(job_ids):
                return cls()
            return cls(
                model=str(meta["model"]),
                dimensions=dimensions,
                job_ids=job_ids,
                hashes=hashes,
                matrix=matrix,
            )
        except Exception:
            return cls()

    def save(self, prefix: Path = DEFAULT_VECTOR_PREFIX) -> None:
        meta_path = Path(str(prefix) + ".meta.json")
        npz_path = Path(str(prefix) + ".npz")
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_npz = Path(str(prefix) + ".tmp.npz")
        np.savez_compressed(tmp_npz, vectors=self.matrix.astype(np.float32))
        tmp_npz.replace(npz_path)
        meta = {
            "model": self.model,
            "dimensions": self.dimensions,
            "count": len(self.job_ids),
            "job_ids": self.job_ids,
            "hashes": self.hashes,
        }
        tmp_meta = Path(str(prefix) + ".tmp.meta.json")
        tmp_meta.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        tmp_meta.replace(meta_path)


def rrf_fuse(
    rankings: list[list[str]],
    k: int = 60,
    weights: list[float] | tuple[float, ...] | None = None,
) -> dict[str, float]:
    """Reciprocal Rank Fusion across multiple ranked ID lists with optional per-list weights."""
    if weights is not None and len(weights) != len(rankings):
        raise ValueError(f"weights length ({len(weights)}) must match rankings length ({len(rankings)})")
    fused: dict[str, float] = defaultdict(float)
    for idx, ranking in enumerate(rankings):
        weight = 1.0 if weights is None else float(weights[idx])
        for rank, doc_id in enumerate(ranking, start=1):
            fused[doc_id] += weight / (k + rank)
    return dict(fused)


def absolute_cosine_score(similarity: float, low: float = 0.25, high: float = 0.85) -> float:
    """Map raw cosine similarity to [0, 100] absolute score without batch-relative distortion."""
    if similarity <= low:
        return 0.0
    if similarity >= high:
        return 100.0
    return 100.0 * (similarity - low) / (high - low)
