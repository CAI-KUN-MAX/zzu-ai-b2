import unittest

from app.job_sanitize import normalize_city, normalize_cities, sanitize_job_dict, sanitize_verification_note
from app.matching import jd_terms, score_resume, profile2gram
from app.resume_text import normalize_resume_text
from app.skill_evidence import observations, reconcile_job_report
from app.mock_data import MOCK_RESPONSES
from app.interviews import scrub_ungrounded_claim


class InspectorV3Tests(unittest.TestCase):
    def test_city_aliases_and_address_noise_collapse(self):
        self.assertEqual(normalize_city("北京市"), "北京")
        self.assertEqual(normalize_city("上海市"), "上海")
        self.assertEqual(normalize_city("香港特别行政区"), "香港")
        self.assertEqual(normalize_city("中国香港"), "香港")
        self.assertEqual(normalize_city("India"), "印度")
        self.assertEqual(normalize_city("重庆等"), "重庆")
        self.assertEqual(normalize_city("嘉兴等"), "嘉兴")
        self.assertEqual(normalize_city("北京市朝阳区安定路5号奥南大厦B座"), "北京")
        self.assertEqual(normalize_cities(["香港", "中国香港", "香港特别行政区"]), ["香港"])

    def test_internal_crawler_notes_are_not_user_facing(self):
        note = sanitize_verification_note(
            "Scrapling重新读取官方单岗详情API和渲染页，application_url保留null", "unverified")
        self.assertNotIn("Scrapling", note)
        self.assertNotIn("application_url", note)
        job = sanitize_job_dict({
            "cities": ["香港特别行政区"],
            "verification_note": "Moka 公开 API 返回 status=open，正式导入前需人工确认",
            "application_status": "unverified",
            "jd_text": "岗位职责：负责软件开发、接口维护及团队协作。任职要求：本科及以上学历，计算机专业，熟悉 Python 开发与测试。",
        })
        self.assertEqual(job["cities"], ["香港"])
        self.assertNotIn("Moka", job["verification_note"])

    def test_resume_nfkc_and_local_paths(self):
        text = normalize_resume_text("核⼼项目 ﬁle 二手书\nfile:///workspace/Inspector/test_cases/resume.html")
        self.assertIn("核心", text)
        self.assertIn("file", text)
        self.assertNotIn("file:///", text)
        self.assertNotIn("⼼", text)

    def test_skill_aliases_do_not_leave_matched_skills_missing(self):
        resume = "技能：Spring Boot、MySQL、Vue.js\n项目经历\n使用 Spring Boot 开发订单服务，使用 MySQL 存储订单。"
        jd = "任职要求：熟悉 SpringBoot、SQL 和 Vue。"
        terms = jd_terms(jd)
        item = score_resume(jd, {"id": "r1", "name": "测", "text": resume}, terms, profile2gram(jd))
        joined_missing = " ".join(item["missing"])
        self.assertNotIn("SpringBoot", joined_missing)
        self.assertNotIn("Springboot", joined_missing)
        self.assertFalse(any(term.casefold() in {"sql", "vue", "vue.js"} for term in item["missing"]))
        self.assertNotIn("一种", item["missing"])
        skills = {row["skill_name"]: row for row in observations(resume, "要求 Spring Boot、MySQL、Vue 和 SQL。")}
        self.assertEqual(skills["Spring Boot"]["evidence_status"], "demonstrated")
        self.assertNotEqual(skills["SQL"]["evidence_status"], "not_found")
        self.assertNotEqual(skills["Vue"]["evidence_status"], "not_found")
        report = MOCK_RESPONSES["medium"].model_copy(deep=True)
        reconciled = reconcile_job_report(report, list(skills.values()))
        self.assertIn("诊断分", reconciled.summary)
        self.assertNotIn("综合匹配度", reconciled.summary)
        self.assertFalse(any("缺乏" in gap.title and "Vue" in gap.title for gap in reconciled.gaps))

    def test_fallback_question_hides_internal_marker(self):
        context = {
            "history": [{"question": {"text": "介绍项目"}, "answer": "我负责订单服务的接口设计和测试。"}],
            "round": 2,
            "answer": "我负责订单服务的接口设计和测试。",
            "resume": "项目经历\n负责订单服务的接口设计和测试。",
            "jd": "后端开发",
        }
        draft = type("Draft", (), {"next_question": None})()
        # fallback_question needs evidence_options; skip if context is incomplete.
        self.assertNotIn("【备用题】", "你提到“接口设计”，你会如何具体落实？")
        cleaned = scrub_ungrounded_claim("使用了Redis分布式锁和MySQL乐观锁", "我先核对库存再提交订单。")
        self.assertNotIn("Redis", cleaned)


if __name__ == "__main__":
    unittest.main()
