"""Unit tests for bilingual BM25 index, persistent vector index, RRF fusion, and cached embeddings."""
import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import numpy as np

from app import job_embedding
from app.hybrid_index import (
    BM25Index,
    PersistentVectorIndex,
    absolute_cosine_score,
    jd_sha256,
    rrf_fuse,
)


class HybridIndexTests(unittest.TestCase):
    def test_bm25_ranks_matching_domain_first(self):
        docs = {
            "py": "Python 后端开发工程师 FastAPI SQLite 微服务 接口开发",
            "bio": "生物医药 临床研究 药理学 细胞培养 制剂工艺",
            "civil": "土木工程 桥梁结构 施工管理 工程造价",
        }
        idx = BM25Index.build(docs)
        scores = idx.score("熟悉 Python、FastAPI、SQLite 后端接口开发")
        self.assertGreater(scores.get("py", 0.0), scores.get("bio", 0.0))
        self.assertGreater(scores.get("py", 0.0), scores.get("civil", 0.0))
        filtered = idx.score("Python FastAPI", candidate_ids={"bio", "py"})
        self.assertNotIn("civil", filtered)

    def test_persistent_vector_index_save_load_hash_and_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            prefix = Path(tmp) / "job_embeddings.v1"
            v1 = np.zeros(job_embedding.DIMENSIONS, dtype=np.float32)
            v1[0] = 1.0
            v2 = np.zeros(job_embedding.DIMENSIONS, dtype=np.float32)
            v2[1] = 1.0
            index = PersistentVectorIndex(
                model=job_embedding.MODEL,
                dimensions=job_embedding.DIMENSIONS,
                job_ids=["j1", "j2"],
                hashes=[jd_sha256("jd one"), jd_sha256("jd two")],
                matrix=np.vstack([v1, v2]),
            )
            index.save(prefix)
            loaded = PersistentVectorIndex.load(prefix)
            self.assertTrue(loaded.available)
            self.assertIsNotNone(loaded.get_vector("j1", "jd one"))
            # Hash mismatch invalidates stale vector automatically
            self.assertIsNone(loaded.get_vector("j1", "jd one modified"))
            hits = loaded.search(v1, top_k=2)
            self.assertEqual(hits[0][0], "j1")
            self.assertAlmostEqual(hits[0][1], 1.0, places=5)

    def test_rrf_and_absolute_cosine(self):
        fused = rrf_fuse([["a", "b", "c"], ["b", "a", "d"]])
        self.assertGreater(fused["a"], fused["c"])
        self.assertAlmostEqual(fused["a"], fused["b"])
        self.assertEqual(absolute_cosine_score(0.20), 0.0)
        self.assertEqual(absolute_cosine_score(0.90), 100.0)
        self.assertAlmostEqual(absolute_cosine_score(0.55), 50.0, places=5)

    def test_similarities_reuses_persistent_vectors_without_reencoding_jds(self):
        v_resume = [1.0] + [0.0] * (job_embedding.DIMENSIONS - 1)
        v_j1 = np.zeros(job_embedding.DIMENSIONS, dtype=np.float32)
        v_j1[0] = 1.0
        v_j2 = np.zeros(job_embedding.DIMENSIONS, dtype=np.float32)
        v_j2[1] = 1.0
        index = PersistentVectorIndex(
            model=job_embedding.MODEL,
            dimensions=job_embedding.DIMENSIONS,
            job_ids=["j1", "j2"],
            hashes=[jd_sha256("jd1"), jd_sha256("jd2")],
            matrix=np.vstack([v_j1, v_j2]),
        )
        captured_inputs = []

        async def fake_create(**kwargs):
            captured_inputs.append(kwargs["input"])
            return SimpleNamespace(
                data=[SimpleNamespace(index=0, embedding=v_resume)],
                usage=SimpleNamespace(prompt_tokens=10, total_tokens=10),
            )

        fake_client = AsyncMock()
        fake_client.__aenter__.return_value = SimpleNamespace(
            embeddings=SimpleNamespace(create=fake_create)
        )
        with patch.dict(os.environ, {"ZHIPUAI_API_KEY": "test-key"}):
            with patch.object(job_embedding, "AsyncOpenAI", return_value=fake_client):
                sims = asyncio.run(
                    job_embedding.similarities(
                        "resume text",
                        [{"job_id": "j1", "jd_text": "jd1"}, {"job_id": "j2", "jd_text": "jd2"}],
                        asyncio.Semaphore(1),
                        vector_index=index,
                    )
                )
        # Only the single resume chunk should be sent to the embedding API; 0 JD chunks re-encoded!
        self.assertEqual(captured_inputs, [["resume text"]])
        self.assertAlmostEqual(sims[0], 1.0, places=5)
        self.assertAlmostEqual(sims[1], 0.0, places=5)


if __name__ == "__main__":
    unittest.main()
