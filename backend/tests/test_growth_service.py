import asyncio
import json
import unittest
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException

from app.growth_pdf import render_pdf
from app.growth_schemas import PracticeFeedbackDraft, PracticeQuestionDraft
from app.growth_service import GrowthService, parse_practice_output, redact
from test_growth_scoring import complete, sample


class GrowthServiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.repository = MagicMock()
        self.service = GrowthService(self.repository, asyncio.Semaphore(1))

    async def test_stale_worker_and_timeout(self):
        self.service.generate = AsyncMock(side_effect=TimeoutError)
        self.repository.mark_running.return_value = False
        await self.service.run("i", {}, {}, "stale")
        self.service.generate.assert_not_awaited()
        self.repository.mark_running.return_value = True
        await self.service.run("i", {}, {}, "current")
        self.repository.finish.assert_called_once_with("i", "current", error="深度复盘生成超时，请重试")

    async def test_checks_resource_access_and_five_turns(self):
        self.repository.interview.return_value = None
        with self.assertRaises(HTTPException) as denied:
            self.service.start("guest:a", "other")
        self.assertEqual(denied.exception.status_code, 404)
        self.repository.interview.return_value = {"state": json.dumps({"status": "completed", "turns": []})}
        with self.assertRaises(HTTPException) as incomplete:
            self.service.start("guest:a", "own")
        self.assertEqual(incomplete.exception.status_code, 409)
        self.repository.claim.assert_not_called()

    async def test_practice_requires_owner_and_linked_interview(self):
        self.repository.practice.return_value = None
        with self.assertRaises(HTTPException) as denied:
            await self.service.answer_practice("guest:b", "private", "我的回答内容" * 8)
        self.assertEqual(denied.exception.status_code, 404)
        self.repository.practice.return_value = {"interview_id": "interview"}
        self.repository.interview.return_value = None
        with self.assertRaises(HTTPException) as linked:
            await self.service.answer_practice("guest:b", "private", "我的回答内容" * 8)
        self.assertEqual(linked.exception.status_code, 404)
        self.repository.claim_practice.assert_not_called()

    async def test_model_error_does_not_persist_fake_feedback(self):
        self.repository.practice.return_value = {"interview_id": "interview"}
        self.repository.interview.return_value = {"id": "interview"}
        self.repository.claim_practice.return_value = ("token", {"question": "问题"})
        self.repository.finish_practice.return_value = {}
        self.service.practice_model = AsyncMock(side_effect=HTTPException(503))
        with self.assertRaises(HTTPException):
            await self.service.answer_practice("guest:a", "practice", "我的回答内容" * 8)
        self.assertIsNone(self.repository.finish_practice.call_args.args[-1])

    async def test_model_repair_then_validated_score(self):
        def response(value):
            return SimpleNamespace(choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content=json.dumps(value, ensure_ascii=False)))])
        client = MagicMock()
        client.chat.completions.create = AsyncMock(side_effect=[response({}), response(sample([80] * 6))])

        @asynccontextmanager
        async def fake_client(*args, **kwargs):
            yield client

        turns = [{"question": {"text": "如何验证接口？"}, "answer": "我使用单元测试验证接口。"} for _ in range(5)]
        row = {"resume_text": "测试简历", "jd_text": "测试岗位"}
        with patch("app.growth_service.get_api_key", return_value="fixture"), patch("app.growth_service.use_client", fake_client):
            report = await self.service.generate(row, {"turns": turns})
        self.assertEqual(client.chat.completions.create.await_count, 2)
        self.assertEqual(report["overall_score"], 80)
        self.assertEqual(len(report["rounds"]), 5)
        self.assertEqual(report["rounds"][0]["answer"], turns[0]["answer"])
        self.assertIn(turns[0]["answer"], report["rounds"][0]["example"])
        self.assertNotEqual(report["rounds"][0]["example"], "示范")

    async def test_unverified_examples_are_replaced(self):
        for fabricated in ("我提高了 300%", "我主导火星项目", "我获得全国冠军", "我使用单元测试验证接口"):
            draft = sample([80] * 6)
            draft["rounds"][0]["example"] = fabricated
            response = SimpleNamespace(choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content=json.dumps(draft, ensure_ascii=False)))])
            client = MagicMock()
            client.chat.completions.create = AsyncMock(return_value=response)
            @asynccontextmanager
            async def fake_client(*args, **kwargs):
                yield client
            turns = [{"question": {"text": "问题"}, "answer": "我使用单元测试验证接口。"} for _ in range(5)]
            with patch("app.growth_service.get_api_key", return_value="fixture"), patch("app.growth_service.use_client", fake_client):
                report = await self.service.generate({"resume_text": "简历", "jd_text": "岗位"}, {"turns": turns})
            self.assertEqual(report["rounds"][0]["example"], "原回答节选：我使用单元测试验证接口。\n待补充：请根据真实经历补充具体行动与结果。")

    async def test_report_repair_identifies_missing_priority_and_weakness_counts(self):
        def response(value):
            return SimpleNamespace(choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content=json.dumps(value, ensure_ascii=False)))])
        invalid = sample([80] * 6)
        invalid["priorities"] = ["补充测试"]
        invalid["weaknesses"] = []
        client = MagicMock()
        client.chat.completions.create = AsyncMock(side_effect=[response(invalid), response(sample([80] * 6))])

        @asynccontextmanager
        async def fake_client(*args, **kwargs):
            yield client

        turns = [{"question": {"text": "问题"}, "answer": "我使用单元测试验证接口。"} for _ in range(5)]
        with patch("app.growth_service.get_api_key", return_value="fixture"), patch("app.growth_service.use_client", fake_client):
            await self.service.generate({"resume_text": "简历", "jd_text": "岗位"}, {"turns": turns})
        repair = client.chat.completions.create.await_args_list[1].kwargs["messages"][-1]["content"]
        self.assertIn("priorities 必须恰好三条", repair)
        self.assertIn("weaknesses 至少一条", repair)

    async def test_practice_model_repairs_invalid_shape(self):
        def response(value):
            return SimpleNamespace(choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content=json.dumps(value, ensure_ascii=False)))])
        client = MagicMock()
        client.chat.completions.create = AsyncMock(side_effect=[response({}), response({"question": "请说明接口测试方法？"})])

        @asynccontextmanager
        async def fake_client(*args, **kwargs):
            yield client

        with patch("app.growth_service.get_api_key", return_value="fixture"), patch("app.growth_service.use_client", fake_client):
            result = await self.service.practice_model("生成题目", {"job": "虚构岗位"}, PracticeQuestionDraft)
        self.assertEqual(result.question, "请说明接口测试方法？")
        self.assertEqual(client.chat.completions.create.await_count, 2)

    async def test_practice_extra_fields_are_not_exposed_and_required_fields_are_checked(self):
        result = parse_practice_output('{"question":"请说明测试方法？","unused":"不应保存"}', PracticeQuestionDraft)
        self.assertEqual(result.model_dump(), {"question": "请说明测试方法？"})
        feedback = parse_practice_output('{"feedback":"回答清晰","improvements":["补充边界"],"extra":1}', PracticeFeedbackDraft)
        self.assertEqual(set(feedback.model_dump()), {"feedback", "improvements"})
        for invalid in ('{"extra":"缺少问题"}', '{"question":123}', '[]', '{"properties":{}}'):
            with self.assertRaises(ValueError):
                parse_practice_output(invalid, PracticeQuestionDraft)
        for raw, schema in [('{"question":"一道具体的练习题"}', PracticeQuestionDraft),
                            ('{"feedback":"针对回答的具体反馈","improvements":["补充背景"]}', PracticeFeedbackDraft),
                            ('{"feedback":"回答清晰","improvements":["一条改进建议"]}', PracticeFeedbackDraft),
                            ('{"feedback":"回答清晰","improvements":"错误类型"}', PracticeFeedbackDraft)]:
            with self.assertRaises(ValueError):
                parse_practice_output(raw, schema)

    async def test_redaction_and_chinese_pdf(self):
        import fitz
        self.assertNotIn("13800138000", redact("电话13800138000"))
        self.assertNotIn("138-0013-8000", redact("电话138-0013-8000"))
        self.assertNotIn("138 0013 8000", redact("电话138 0013 8000"))
        self.assertNotIn("010-12345678", redact("电话：010-12345678"))
        self.assertNotIn("12345678", redact("电话：12345678"))
        self.assertNotIn("sample-contact", redact("微信: sample-contact"))
        self.assertNotIn("sample-contact", redact("WeChat sample-contact"))
        self.assertNotIn("test@example.com", redact("test@example.com"))
        report = complete([80] * 6)
        report.update(version="1", overall_score=80, generated_at="2026-01-01", job_direction="计算机")
        report["summary"] = "中文测试 联系 test@example.com 微信: user.name 电话：+1 (415) 555-2671 Python 3.11"
        report["rounds"][0]["question"] = "很长的中文面试问题" * 20 + "微信: sample-contact 电话：010-12345678"
        doc = fitz.open(stream=render_pdf(report), filetype="pdf")
        text = "".join(page.get_text() for page in doc)
        self.assertIn("中文测试", text)
        self.assertNotIn("test@example.com", text)
        self.assertNotIn("user.name", text)
        self.assertNotIn("415", text)
        self.assertIn("Python 3.11", text.replace("\n", ""))
        self.assertNotIn("sample-contact", text)
        self.assertNotIn("010-12345678", text)
        self.assertGreaterEqual(len(doc), 2)
        for page in doc:
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    for span in line["spans"]:
                        self.assertLessEqual(span["bbox"][2], 551)
        doc.close()
