"""Unit tests for backend/tools schemas, handlers, timeout/error envelopes, and Agent loop."""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from docx import Document

from app.ingestion import Store
from app.job_repository import JobRepository
from app.matching import MatchJobs
from tools import (
    TOOL_SCHEMAS,
    TOOL_TIMEOUTS,
    ToolContext,
    execute_tool,
    run_agent_loop,
)

SAMPLE_RESUME = (
    "张明，计算机科学与技术本科，2027届毕业生。\n"
    "求职意向：AI应用开发工程师。\n"
    "技能：熟练掌握 Python、FastAPI、SQLite、React、TypeScript、RAG、BM25 与向量检索。\n"
    "项目经历：独立完成智能求职匹配助手后端开发，实现 PDF/DOCX 简历解析与结构化 JSON 诊断。"
)


def _fake_response(*, content: str = "", tool_calls=None):
    msg = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(message=msg)])


def _fake_tc(tc_id: str, name: str, arguments: dict | str):
    args_str = arguments if isinstance(arguments, str) else json.dumps(arguments, ensure_ascii=False)
    return SimpleNamespace(
        id=tc_id,
        type="function",
        function=SimpleNamespace(name=name, arguments=args_str),
    )


class _ScriptedClient:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs):
        self.calls.append(kwargs)
        return self._responses.pop(0)


class ToolLayerTest(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmpdir = tempfile.TemporaryDirectory()
        cls.store = Store(Path(cls._tmpdir.name))
        cls.store.initialize()
        cls.repo = JobRepository(cls.store)
        cls.match_jobs = MatchJobs(cls.store)
        cls.ctx = ToolContext(store=cls.store, job_repository=cls.repo, match_jobs=cls.match_jobs)

    @classmethod
    def tearDownClass(cls):
        cls._tmpdir.cleanup()

    def test_schemas_structure_and_cases_file(self):
        names = [item["function"]["name"] for item in TOOL_SCHEMAS]
        self.assertEqual(names, ["parse_resume", "search_jobs", "diagnose_match", "get_job_detail"])
        for item in TOOL_SCHEMAS:
            self.assertEqual(item["type"], "function")
            fn = item["function"]
            self.assertIn("何时使用", fn["description"])
            self.assertIn("何时不要使用", fn["description"])
            self.assertEqual(fn["parameters"]["type"], "object")

        cases_path = Path(__file__).resolve().parent / "tool_cases.json"
        data = json.loads(cases_path.read_text(encoding="utf-8"))
        cases = data["cases"]
        self.assertEqual(len(cases), 20)
        counts = {}
        for c in cases:
            counts[c["category"]] = counts.get(c["category"], 0) + 1
        self.assertEqual(counts, {"should_call": 10, "should_not_call": 5, "error_prone_params": 5})

    async def test_param_validation_errors_never_raise(self):
        # City single-char & pinyin aliases are deterministically normalized on the server
        res_hz = await execute_tool("search_jobs", {"query": "AI 应用", "city": "杭", "top_k": 3}, self.ctx)
        self.assertTrue(res_hz["ok"])
        self.assertEqual(res_hz["data"]["normalized_city"], "杭州")
        self.assertGreater(res_hz["data"]["returned"], 0)

        res_sz = await execute_tool("search_jobs", {"query": "前端开发", "city": "sz", "top_k": 3}, self.ctx)
        self.assertTrue(res_sz["ok"])
        self.assertEqual(res_sz["data"]["normalized_city"], "深圳")
        self.assertGreater(res_sz["data"]["returned"], 0)

        # Tiered timeouts
        self.assertEqual(TOOL_TIMEOUTS["diagnose_match"], 90.0)
        self.assertEqual(TOOL_TIMEOUTS["parse_resume"], 30.0)
        self.assertEqual(TOOL_TIMEOUTS["search_jobs"], 30.0)
        self.assertEqual(TOOL_TIMEOUTS["get_job_detail"], 30.0)

        # top_k out of range still rejected by Pydantic for model self-correction
        res_k = await execute_tool("search_jobs", {"query": "Python 后端", "top_k": 100}, self.ctx)
        self.assertFalse(res_k["ok"])
        self.assertEqual(res_k["error_code"], "INVALID_PARAMS")
        self.assertTrue(res_k["retryable"])

        # Missing job_id
        res_diag = await execute_tool("diagnose_match", {"resume_text": SAMPLE_RESUME}, self.ctx)
        self.assertFalse(res_diag["ok"])
        self.assertEqual(res_diag["error_code"], "INVALID_PARAMS")

        # Malformed JSON string
        res_json = await execute_tool("search_jobs", "{not valid json", self.ctx)
        self.assertFalse(res_json["ok"])
        self.assertEqual(res_json["error_code"], "INVALID_PARAMS")

        # Unknown tool
        res_unknown = await execute_tool("delete_all", {}, self.ctx)
        self.assertFalse(res_unknown["ok"])
        self.assertEqual(res_unknown["error_code"], "INVALID_PARAMS")

    async def test_parse_resume_text_and_docx_file(self):
        res = await execute_tool("parse_resume", {"resume_text": SAMPLE_RESUME}, self.ctx)
        self.assertTrue(res["ok"])
        self.assertEqual(res["data"]["source"], "inline_text")
        self.assertGreaterEqual(res["data"]["chars"], 50)
        self.assertIsInstance(res["data"]["resume_id"], str)
        self.assertTrue(res["data"]["resume_id"].startswith("res_"))

        # Deterministic SHA-256 resume_id for identical text
        res_again = await execute_tool("parse_resume", {"resume_text": SAMPLE_RESUME}, self.ctx)
        self.assertEqual(res_again["data"]["resume_id"], res["data"]["resume_id"])

        docx_path = Path(self._tmpdir.name) / "sample_resume.docx"
        doc = Document()
        for line in SAMPLE_RESUME.splitlines():
            doc.add_paragraph(line)
        doc.save(docx_path)

        res_file = await execute_tool("parse_resume", {"file_id": str(docx_path)}, self.ctx)
        self.assertTrue(res_file["ok"])
        self.assertEqual(res_file["data"]["source"], "docx")
        self.assertIn("FastAPI", res_file["data"]["resume_text"])
        self.assertIsInstance(res_file["data"]["resume_id"], str)
        self.assertTrue(res_file["data"]["resume_id"].startswith("res_"))

        res_missing = await execute_tool("parse_resume", {"file_id": "nonexistent-id-123"}, self.ctx)
        self.assertFalse(res_missing["ok"])
        self.assertEqual(res_missing["error_code"], "EMPTY_RESULT")

    async def test_diagnose_match_resume_id_paths_and_validation(self):
        # 1. Neither resume_id nor resume_text -> INVALID_PARAMS
        res_empty = await execute_tool("diagnose_match", {"job_id": "richinfo-2027-ai-agent"}, self.ctx)
        self.assertFalse(res_empty["ok"])
        self.assertEqual(res_empty["error_code"], "INVALID_PARAMS")
        self.assertTrue(res_empty["retryable"])

        # 2. Invalid/expired resume_id -> RESUME_NOT_FOUND (retryable=False)
        res_invalid = await execute_tool(
            "diagnose_match",
            {"resume_id": "res_does_not_exist", "job_id": "richinfo-2027-ai-agent"},
            self.ctx,
        )
        self.assertFalse(res_invalid["ok"])
        self.assertEqual(res_invalid["error_code"], "RESUME_NOT_FOUND")
        self.assertFalse(res_invalid["retryable"])
        self.assertIn("parse_resume", res_invalid["message"])

        # 3. Both resume_id and resume_text passed -> resume_id takes precedence
        res_both_invalid_id = await execute_tool(
            "diagnose_match",
            {
                "resume_id": "res_does_not_exist",
                "resume_text": SAMPLE_RESUME,
                "job_id": "richinfo-2027-ai-agent",
            },
            self.ctx,
        )
        self.assertFalse(res_both_invalid_id["ok"])
        self.assertEqual(res_both_invalid_id["error_code"], "RESUME_NOT_FOUND")

        # 4. parse_resume -> diagnose_match(resume_id=...) succeeds using in-memory registry
        parsed = await execute_tool("parse_resume", {"resume_text": SAMPLE_RESUME}, self.ctx)
        self.assertTrue(parsed["ok"])
        inline_id = parsed["data"]["resume_id"]
        with patch.dict(os.environ, {"MOCK_MODE": "true"}):
            res_by_id = await execute_tool(
                "diagnose_match",
                {"resume_id": inline_id, "job_id": "richinfo-2027-ai-agent"},
                self.ctx,
            )
        self.assertTrue(res_by_id["ok"])
        self.assertEqual(res_by_id["data"]["resume_id"], inline_id)
        self.assertEqual(res_by_id["data"]["job_id"], "richinfo-2027-ai-agent")
        self.assertIn("cache_hit", res_by_id["data"])

        # 5. Durable Store resume_id takes precedence and works without in-memory registry
        store_resume_id = "store-resume-001"
        with self.store.connect() as db:
            db.execute(
                "INSERT INTO resumes (id,name,sha256,file_path,source,text,chars,pages,provider,elapsed_ms,status,created_at,low_conf,owner) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    store_resume_id,
                    "uploaded.pdf",
                    "deadbeef001",
                    "/tmp/uploaded.pdf",
                    "pdf_text",
                    SAMPLE_RESUME,
                    len(SAMPLE_RESUME),
                    1,
                    "local",
                    10,
                    "parsed",
                    "2026-12-14T00:00:00+00:00",
                    0,
                    "guest_test",
                ),
            )
        isolated_ctx = ToolContext(
            store=self.store,
            job_repository=self.repo,
            match_jobs=self.match_jobs,
            resume_registry={},
        )
        with patch.dict(os.environ, {"MOCK_MODE": "true"}):
            res_store = await execute_tool(
                "diagnose_match",
                {"resume_id": store_resume_id, "job_id": "richinfo-2027-ai-agent"},
                isolated_ctx,
            )
        self.assertTrue(res_store["ok"])
        self.assertEqual(res_store["data"]["resume_id"], store_resume_id)

    async def test_search_jobs_and_get_job_detail(self):
        res = await execute_tool(
            "search_jobs",
            {"query": "AI 应用开发 智能体", "city": "杭州", "top_k": 5},
            self.ctx,
        )
        self.assertTrue(res["ok"])
        self.assertGreater(res["data"]["returned"], 0)
        self.assertLessEqual(res["data"]["returned"], 5)
        first_id = res["data"]["jobs"][0]["job_id"]

        detail = await execute_tool("get_job_detail", {"job_id": first_id}, self.ctx)
        self.assertTrue(detail["ok"])
        self.assertEqual(detail["data"]["job_id"], first_id)
        self.assertIn("jd_text", detail["data"])

        missing = await execute_tool("get_job_detail", {"job_id": "does-not-exist"}, self.ctx)
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["error_code"], "EMPTY_RESULT")

    async def test_diagnose_match_mock_and_timeout(self):
        with patch.dict(os.environ, {"MOCK_MODE": "true"}):
            res = await execute_tool(
                "diagnose_match",
                {"resume_text": SAMPLE_RESUME, "job_id": "richinfo-2027-ai-agent"},
                self.ctx,
            )
        self.assertTrue(res["ok"])
        self.assertEqual(res["data"]["job_id"], "richinfo-2027-ai-agent")
        self.assertIn("overall_score", res["data"])

        async def _slow_handler(params, ctx):
            await asyncio.sleep(1.0)
            return {"ok": True, "data": {}}

        with patch.dict("tools.handlers.TOOL_REGISTRY", {"get_job_detail": (TOOL_SCHEMAS and __import__("tools.schemas", fromlist=["GetJobDetailInput"]).GetJobDetailInput, _slow_handler)}):
            res_timeout = await execute_tool(
                "get_job_detail",
                {"job_id": "richinfo-2027-ai-agent"},
                self.ctx,
                timeout_seconds=0.05,
            )
        self.assertFalse(res_timeout["ok"])
        self.assertEqual(res_timeout["error_code"], "TIMEOUT")
        self.assertTrue(res_timeout["retryable"])

    async def test_agent_loop_self_correction_and_max_rounds(self):
        client = _ScriptedClient([
            # Round 1: model passes top_k=100 -> INVALID_PARAMS
            _fake_response(tool_calls=[_fake_tc("tc_1", "search_jobs", {"query": "AI 应用", "city": "杭", "top_k": 100})]),
            # Round 2: model self-corrects to top_k=30 -> OK
            _fake_response(tool_calls=[_fake_tc("tc_2", "search_jobs", {"query": "AI 应用", "city": "杭", "top_k": 30})]),
            # Final answer
            _fake_response(content="已为您找到杭州的 AI 应用相关岗位。"),
        ])
        result = await run_agent_loop("帮我找杭的 AI 岗，返回 100 个", self.ctx, client=client, max_rounds=5)
        self.assertEqual(result.rounds, 2)
        self.assertEqual(len(result.traces), 2)
        self.assertFalse(result.traces[0].ok)
        self.assertEqual(result.traces[0].error_code, "INVALID_PARAMS")
        self.assertTrue(result.traces[1].ok)
        self.assertFalse(result.stopped_by_max_rounds)
        self.assertIn("杭州", result.final_answer)

        # Max rounds enforcement
        loop_client = _ScriptedClient([
            _fake_response(tool_calls=[_fake_tc("tc_a", "get_job_detail", {"job_id": "richinfo-2027-ai-agent"})]),
            _fake_response(tool_calls=[_fake_tc("tc_b", "get_job_detail", {"job_id": "richinfo-2027-ai-agent"})]),
            _fake_response(content="达到轮数上限，基于已有信息总结如下。"),
        ])
        capped = await run_agent_loop("查岗", self.ctx, client=loop_client, max_rounds=2)
        self.assertEqual(capped.rounds, 2)
        self.assertTrue(capped.stopped_by_max_rounds)
        self.assertIn("总结", capped.final_answer)


if __name__ == "__main__":
    unittest.main()
