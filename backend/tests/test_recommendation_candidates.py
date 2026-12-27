import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from app.job_matching import JobMatchService


class RecommendationCandidatesTests(unittest.TestCase):
    def test_embedding_can_promote_candidate_beyond_original_top_eight(self):
        async def check():
            jobs = [dict(job_id=f"job-{index:02}", title="测试岗位", education="本科",
                         jd_text="岗位职责：使用 Python 开发系统。任职要求：本科，熟悉 Python。")
                    for index in range(12)]
            snapshot = dict(resume_id="r", resume_text="本科，使用 Python 开发系统。",
                            jobs=jobs, top_k=0, embedding_enabled=True, recommendation=True)
            state = dict(status="running", stage="", progress=0, payload=json.dumps(snapshot),
                         result="[]", error=None)
            repository = MagicMock()
            repository.task.side_effect = lambda identifier: state
            def update(identifier, **fields):
                for key, value in fields.items():
                    state[key] = json.dumps(value) if key in {"payload", "result", "error"} else value
            repository.update.side_effect = update
            shared = SimpleNamespace(task_gate=asyncio.Semaphore(1), llm_gate=asyncio.Semaphore(1))
            service = JobMatchService(repository, shared)
            with patch("app.job_embedding.similarities", new=AsyncMock(return_value=[0.0] * 11 + [1.0])):
                await service.run("t", snapshot)
            result = service.result("t")
            self.assertEqual(result["status"], "succeeded")
            self.assertEqual(result["items"][0]["job_id"], "job-11")
            self.assertEqual(len(result["items"]), 12)
        asyncio.run(check())

    def test_explicit_ux_intent_does_not_exclude_unrecognized_candidates(self):
        repository = MagicMock()
        repository.resume.return_value = {"id": "r", "status": "ready", "text": "本科。求职意向：用户体验设计。"}
        jobs = [dict(job_id="ux", title="用户洞察岗", education="本科", jd_text="负责用户研究。"),
                dict(job_id="unrecognized", title="体验策略师", education="本科", jd_text="分析乘客痛点。")]
        repository.recommendation_candidates.return_value = [
            SimpleNamespace(model_dump=lambda job=job, **kwargs: job) for job in jobs]
        service = JobMatchService(repository, None)
        service.create = MagicMock(return_value={"task_id": "t"})
        result = asyncio.run(service.recommend(SimpleNamespace(resume_id="r", category=None, city=None)))
        self.assertEqual(result, {"task_id": "t"})
        self.assertEqual(set(service.create.call_args.args[0].job_ids), {"ux", "unrecognized"})

    def test_larger_candidate_pool_and_top_eight_response(self):
        repository = MagicMock()
        repository.resume.return_value = {"id": "r", "status": "ready", "text": "本科，Python 项目经历。"}
        jobs = [dict(job_id=f"job-{index:02}", title="测试岗位", education="本科",
                     jd_text="岗位职责：使用 Python 开发系统。任职要求：本科，熟悉 Python。")
                for index in range(12)]
        repository.recommendation_candidates.return_value = [
            SimpleNamespace(model_dump=lambda **kwargs: job) for job in jobs
        ]
        # Bind each model dump to its own value rather than the last loop value.
        for wrapper, job in zip(repository.recommendation_candidates.return_value, jobs):
            wrapper.model_dump = lambda job=job, **kwargs: job
        service = JobMatchService(repository, None)
        service.create = MagicMock(return_value={"task_id": "t"})
        result = asyncio.run(service.recommend(SimpleNamespace(resume_id="r", category=None, city=None)))
        self.assertEqual(result, {"task_id": "t"})
        self.assertEqual(len(service.create.call_args.args[0].job_ids), 12)
        self.assertTrue(service.create.call_args.kwargs["recommendation"])

        items = [{"job_id": f"job-{index:02}", "analysis_status": "degraded",
                  "degraded_reason": "ai_disabled"} for index in range(25)]
        repository.task.return_value = dict(status="succeeded", stage="完成", progress=100,
            payload=json.dumps({"recommendation": True}), result=json.dumps(items), error=None)
        self.assertEqual(len(service.result("t")["items"]), 20)
        repository.task.return_value["payload"] = json.dumps({"recommendation": False})
        self.assertEqual(len(service.result("t")["items"]), 25)

    def test_recommend_recall_uses_embed_gate_instead_of_blocked_llm_gate(self):
        import os
        from app.hybrid_index import BM25Index
        from app.job_matching import RECALL_EMBEDDING_TIMEOUT

        repository = MagicMock()
        repository.resume.return_value = {"id": "r", "status": "ready", "text": "本科，熟悉 Python 和 FastAPI 后端开发。"}
        jobs = [dict(job_id=f"job-{index:02}", title="后端开发工程师", education="本科",
                     jd_text=f"岗位职责：使用 Python 和 FastAPI 开发第 {index} 个后端服务。任职要求：本科，熟悉 Python。")
                for index in range(35)]
        repository.recommendation_candidates.return_value = [
            SimpleNamespace(job_id=job["job_id"], model_dump=lambda job=job, **kwargs: job) for job in jobs
        ]
        repository.job_dict.side_effect = lambda jid: next(j for j in jobs if j["job_id"] == jid)
        repository.bm25_index = BM25Index.build({j["job_id"]: j["jd_text"] for j in jobs})
        repository.vector_index = SimpleNamespace(available=True, search=MagicMock(return_value=[("job-34", 0.99)]))

        # Simulate llm_gate completely occupied by slow diagnose calls
        llm_gate = asyncio.Semaphore(0)
        embed_gate = asyncio.Semaphore(2)
        shared = SimpleNamespace(task_gate=asyncio.Semaphore(1), llm_gate=llm_gate, embed_gate=embed_gate)
        service = JobMatchService(repository, shared)
        service.create = MagicMock(return_value={"task_id": "t"})

        captured = {}
        async def fake_embed_single(text, gate, *, timeout=30, **kwargs):
            captured["gate"] = gate
            captured["timeout"] = timeout
            return [1.0, 0.0]

        with patch.dict(os.environ, {"JOB_EMBEDDING_ENABLED": "true", "HYBRID_RECALL_ENABLED": "true"}), \
             patch("app.job_embedding.embed_single", side_effect=fake_embed_single):
            result = asyncio.run(service.recommend(SimpleNamespace(resume_id="r", category=None, city=None)))

        self.assertEqual(result, {"task_id": "t"})
        self.assertIs(captured["gate"], embed_gate)
        self.assertEqual(captured["timeout"], RECALL_EMBEDDING_TIMEOUT)
        self.assertEqual(len(service.create.call_args.args[0].job_ids), 20)

    def test_base_scores_matches_uncached_score_resume_exactly(self):
        from app import matching
        from app.job_matching import base_scores

        resume = {
            "id": "r",
            "name": "",
            "text": "硕士学历。求职意向：后端开发。熟悉 Python、FastAPI、用户访谈，不熟悉 Docker，无 Kubernetes 经验，JavaSpringBootMySQLRedis。",
        }
        jobs = [
            dict(job_id="j1", title="后端开发工程师", education="本科",
                 jd_text="岗位职责：使用 Python、FastAPI、Docker、Kubernetes 开发服务。任职要求：本科，熟悉用户访谈和 MySQL。"),
            dict(job_id="j2", title="产品经理", education="硕士",
                 jd_text="岗位职责：负责用户研究、可用性测试和 SQL 数据分析。任职要求：硕士学历，熟悉 Python。"),
        ]
        fast = base_scores(resume, jobs, recommendation=False)
        by_id = {item["job_id"]: item for item in fast}
        for job in jobs:
            terms = [t for t in matching.jd_terms(job["jd_text"]) if t not in {"原型", "文档", "流程", "测试", "验证"}]
            expected = matching.score_resume(
                job["jd_text"], resume, terms, matching.profile2gram(job["jd_text"]),
                required_education=job["education"],
            )
            actual = by_id[job["job_id"]]
            self.assertEqual(actual["score"], expected["score"])
            self.assertEqual(actual["matched"], expected["matched"])
            self.assertEqual(actual["missing"], expected["missing"])
            self.assertEqual(actual["subscores"], expected["subscores"])


if __name__ == "__main__":
    unittest.main()
