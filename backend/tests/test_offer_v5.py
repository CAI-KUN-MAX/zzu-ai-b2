import unittest
from unittest.mock import AsyncMock, MagicMock
import httpx
from openai import APIStatusError
from app.llm_client import generate_completion
from app.interviews import scrub_ungrounded_claim
from app.job_matching import eligible_recommendation
from app.job_matching import final_rank
from app.job_sanitize import sanitize_jd_text
from app.resume_text import normalize_resume_text, clean_resume_record


class OfferV5Tests(unittest.TestCase):
    def test_stable_final_order_and_retry(self):
        items = [dict(job_id=str(i), score=n) for i, n in enumerate([48, 59, 59, 45, 56])]
        ranked = final_rank(items)
        self.assertEqual([i["job_id"] for i in ranked], ["1", "2", "4", "0", "3"])
        items[3]["score"] = 70
        self.assertIs(final_rank(ranked)[0], items[3])
        self.assertEqual(items[3]["rank_index"], 0)

    def test_clean_new_and_historical(self):
        text = "12/28/26, 12:33 AM\n⻔户⻚面开发\nﬁle:///tmp/test.pdf\n1/1"
        self.assertEqual(normalize_resume_text(text), "门户页面开发")
        self.assertEqual(clean_resume_record(dict(text=text))["text"], "门户页面开发")
        self.assertEqual(normalize_resume_text("⺀项目 1/1 验收"), "⺀项目 1/1 验收")

    def test_internal_notes_never_reinserted(self):
        text = "1.\n官方学历字段：本科\n二、\n：负责测试\n腾讯官方招聘公开 JSON API 实时拉取"
        cleaned = sanitize_jd_text(text)
        self.assertTrue(cleaned.startswith("负责测试"))
        self.assertNotRegex(cleaned, "官方|JSON|二、|1[.]")

    def test_campus_body_and_cohort(self):
        resume = "本科，2027届毕业生"
        for rule in ("招聘类型：社会招聘", "需带领后端团队", "3年以上开发经验", "限2025–2026届"):
            self.assertFalse(eligible_recommendation(resume, {"jd_text": "岗位详情" * 50 + rule}))
        self.assertTrue(eligible_recommendation(resume, {"jd_text": "面向2026至2027届毕业生"}))

    def test_feedback_does_not_invent_lock(self):
        self.assertNotIn("乐观锁", scrub_ungrounded_claim("你提到了数据库乐观锁。", "我用数据库唯一索引。"))


class RetryTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_retry_transient_once(self):
        client = MagicMock()
        def error(status):
            response = httpx.Response(status, request=httpx.Request("POST", "https://example.invalid"))
            return APIStatusError("fixture", response=response, body=None)
        for status, retry, calls in [(502, True, 2), (401, True, 1), (503, False, 1)]:
            create = AsyncMock(side_effect=error(status))
            client.chat.completions.create = create
            with self.assertRaises(APIStatusError):
                await generate_completion(client, retry_transient=retry, model="fixture")
            self.assertEqual(create.await_count, calls)
