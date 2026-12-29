import json
import os
import tempfile
import unittest
from unittest.mock import patch

from fixture_client import FixtureClient as TestClient

from app.ingestion import clean_text
from app.job_matching import apply_campus_preference, eligible_recommendation, public_match_reason
from app.job_sanitize import sanitize_job_dict
from app.main import app
from app.matching import jd_terms, score_resume, profile2gram
from app.mock_data import MOCK_RESPONSES
from app.resume_content import classify_resume
from app.resume_text import normalize_resume_text
from app.skill_evidence import observations, reconcile_job_report
from app.interviews import is_off_topic, planned_followup
from test_job_matching import TEXT, fixture_job


JAVA_RESUME = (
    "姓名：测试同学\n电话：13800000000\n邮箱：qa-test@example.com\n"
    "教育经历\n某大学 计算机科学与技术 本科 2027届\n"
    "专业技能\nJava、Spring Boot、SpringMVC、Vue、JavaScript、MySQL\n"
    "实习经历\n某科技公司 Java 开发实习，负责订单接口。\n"
    "项目经历\n校园二手书平台：使用 Spring Boot 与 Vue 开发，接口耗时从 320ms 降至 45ms，并补充 40+ 单元测试。\n"
)


class ResumeCleaningTests(unittest.TestCase):
    def test_nfkc_runs_before_local_path_stripping(self):
        raw = "项目：oﬀer 平台\n核⼼模块⼯作\nﬁle:///workspace/Inspector/test_cases/resume.html\n第 1 页"
        text = normalize_resume_text(raw)
        self.assertIn("offer", text)
        self.assertIn("核心", text)
        self.assertIn("工作", text)
        self.assertNotIn("file:///", text)
        self.assertNotIn("ﬁle:///", text)
        self.assertNotIn(" workspace/", text)
        self.assertNotIn("⼯", text)
        cleaned = clean_text(raw)
        self.assertNotIn("file:///", cleaned)

    def test_clean_pdf_text_is_ready_without_review(self):
        text = clean_text(JAVA_RESUME.replace("工作", "⼯作"))
        result = classify_resume(text)
        self.assertEqual(result.status, "ready")


class JobWhitelistTests(unittest.TestCase):
    def test_public_job_hides_internal_notes_and_education_prefix(self):
        job = sanitize_job_dict({
            "cities": ["北京市"],
            "education_requirement": "官方结构化学历：本科及以上\n1. 本科以上学历，计算机软件类相关专业；",
            "verification_note": "用户于2026-11-04要求标记为open；系统未逐条核实投递跳转或实际接收申请。",
            "application_status": "open",
            "jd_text": "：岗位职责：负责软件开发、接口维护及团队协作。\n任职要求：本科及以上学历，计算机专业，熟悉 Python 开发与测试。",
            "majors": ["计算机"],
        })
        self.assertNotIn("官方结构化学历", job["education_requirement"])
        self.assertTrue(job["education_requirement"].startswith("本科"))
        self.assertNotIn("用户于2026-11-04", job["verification_note"])
        self.assertNotIn("系统未逐条核实", job["verification_note"])
        self.assertFalse(job["jd_text"].startswith("："))
        self.assertFalse(job["jd_text"].startswith(":"))

    def test_unverified_note_is_single_public_sentence(self):
        job = sanitize_job_dict({
            "cities": ["武汉"],
            "education_requirement": "官方结构化学历：本科",
            "verification_note": "Scrapling重新读取官方单岗详情API和渲染页。投递状态待核验，仅供匹配参考。",
            "application_status": "unverified",
            "jd_text": "岗位职责：负责软件开发、接口维护及团队协作。任职要求：本科及以上学历，计算机专业，熟悉 Python 开发与测试。",
        })
        self.assertEqual(job["verification_note"].count("投递状态待核验"), 1)
        self.assertNotIn("Scrapling", job["verification_note"])
        self.assertNotIn("官方结构化学历", job["education_requirement"])


class DiagnosisConsistencyTests(unittest.TestCase):
    def test_aliases_fragments_and_matched_skills_stay_consistent(self):
        resume = JAVA_RESUME
        jd = ("任职要求：熟悉 SpringMVC、SpringBoot、Vue 和 JavaScript。"
              "文档以需求说明为准，例如协助测试，根据领导安排完成开发。")
        terms = jd_terms(jd)
        joined = " ".join(terms)
        for junk in ("文档以", "例如", "协助", "根据领导"):
            self.assertNotIn(junk, terms)
            self.assertNotIn(junk, joined)
        item = score_resume(jd, {"id": "r1", "name": "测", "text": resume}, terms, profile2gram(jd))
        missing = " ".join(item["missing"])
        self.assertNotIn("SpringMVC", missing)
        self.assertNotIn("SpringBoot", missing)
        self.assertFalse(any(term.casefold() in {"vue", "javascript"} for term in item["missing"]))
        skills = {row["skill_name"]: row for row in observations(resume, "要求 Spring MVC、Vue、JavaScript 和 Spring Boot。")}
        self.assertNotEqual(skills["Spring MVC"]["evidence_status"], "not_found")
        self.assertNotEqual(skills["Vue"]["evidence_status"], "not_found")
        report = MOCK_RESPONSES["medium"].model_copy(deep=True)
        report.gaps = []
        reconciled = reconcile_job_report(report, list(skills.values()))
        blob = " ".join(gap.title + gap.suggestion for gap in reconciled.gaps)
        self.assertNotIn("未体现 Vue", blob)
        self.assertNotIn("未体现 JavaScript", blob)
        self.assertNotIn("未体现 Spring Boot", blob)

    def test_skill_evidence_skips_contact_fragments(self):
        resume = JAVA_RESUME
        skills = observations(resume, "要求 Java 和 Spring Boot。")
        snippets = [piece for row in skills for piece in row["resume_evidence"]]
        joined = " ".join(snippets)
        self.assertNotIn("qa-test-", joined)
        self.assertNotIn("13800000000", joined)
        self.assertTrue(any("Spring Boot" in piece or "Java" in piece for piece in snippets))

    def test_rewrite_and_highlights_use_resume_facts_without_placeholders(self):
        report = MOCK_RESPONSES["medium"].model_copy(deep=True)
        skills = observations(JAVA_RESUME, "要求 Java、Spring Boot、Docker。")
        reconciled = reconcile_job_report(report, skills)
        rewrites = " ".join(gap.rewrite_suggestion for gap in reconciled.gaps)
        highlights = " ".join(item.title + item.evidence for item in reconciled.highlights)
        for token in ("【真实任务】", "【真实成果】", "【真实项目】", "【项目名称】"):
            self.assertNotIn(token, rewrites)
        self.assertTrue("320ms" in highlights or "45ms" in highlights or "40+" in highlights or "实习" in highlights)


class RecommendationFilterTests(unittest.TestCase):
    def test_campus_java_resume_excludes_master_and_senior_roles(self):
        resume = JAVA_RESUME
        master = fixture_job("master", education="硕士")
        master["title"] = "算法工程师"
        master["education_requirement"] = "硕士及以上"
        senior = fixture_job("senior")
        senior["title"] = "高级Java开发工程师"
        senior["jd_text"] = "岗位职责：负责核心系统。任职要求：本科及以上，5年以上 Java 开发经验，熟悉高并发。"
        campus = fixture_job("campus")
        campus["title"] = "Java后端开发工程师"
        campus["jd_text"] = "岗位职责：参与后端服务开发。任职要求：本科及以上，2027届，熟悉 Java 与 Spring Boot。"
        self.assertFalse(eligible_recommendation(resume, master))
        self.assertFalse(eligible_recommendation(resume, senior))
        self.assertTrue(eligible_recommendation(resume, campus))

    def test_reason_cites_resume_project_not_only_keywords(self):
        item = {"score": 72, "matched": ["Java", "Spring Boot"], "title": "Java后端开发工程师"}
        job = {"title": "Java后端开发工程师"}
        reason = public_match_reason(item, job, resume_text=JAVA_RESUME)
        self.assertIn("72", reason)
        self.assertTrue("320ms" in reason or "实习" in reason or "二手书" in reason)
        self.assertNotEqual(reason, "Java后端开发工程师 与简历中的Java、Spring Boot较为契合，综合匹配度为 72 分。")


class ScoreContractTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.environment = patch.dict(os.environ, {"DATA_DIR": self.directory.name,
                                                   "MATCH_LLM_TOP_K": "0", "MOCK_MODE": "false",
                                                   "JOB_EMBEDDING_ENABLED": "false",
                                                   "OCR_PROVIDER": "stub"})
        self.environment.start()
        self.client_context = TestClient(app)
        self.client = self.client_context.__enter__()
        jobs = [fixture_job("java", "岗位职责：开发后端。任职要求：本科及以上，熟悉 Java 与 Spring Boot。")]
        from app.job_schemas import Job
        app.state.job_repository.jobs = {job["job_id"]: Job.model_validate(job) for job in jobs}
        app.state.job_repository.job_dicts = {job["job_id"]: sanitize_job_dict(job) for job in jobs}
        with app.state.store.connect() as db:
            db.execute("INSERT INTO resumes (id,name,sha256,file_path,source,text,chars,status,created_at) "
                       "VALUES ('r','原简历.docx','r','unused','docx',?,?,'ready','now')", (TEXT, len(TEXT)))

    def tearDown(self):
        self.client_context.__exit__(None, None, None)
        self.environment.stop()
        self.directory.cleanup()

    def wait(self, task_id):
        for _ in range(80):
            data = self.client.get(f"/api/job-matches/{task_id}").json()
            if data["status"] in {"succeeded", "failed"}:
                return data
        self.fail("task did not finish")

    def test_history_resume_text_is_cleaned_on_read(self):
        dirty = "项目：oﬀer\nﬁle:///workspace/Inspector/resume.html\n" + TEXT
        app.state.store.update("resumes", "r", text=dirty, chars=len(dirty), status="need_review")
        body = self.client.get("/api/resumes/r/text").json()
        self.assertNotIn("file:///", body["text"])
        self.assertIn("offer", body["text"])
        self.assertEqual(body["chars"], len(body["text"]))

    def test_estimated_score_before_diagnosis_and_stable_rank_after(self):
        created = self.client.post("/api/job-matches", json={"resume_id": "r", "job_ids": ["java"]}).json()
        result = self.wait(created["task_id"])
        item = result["items"][0]
        self.assertEqual(item["score_kind"], "estimated")
        self.assertEqual(item["score"], item["stage1_score"])


class InterviewOffTopicTests(unittest.TestCase):
    def test_off_topic_answers_are_detected_and_followups_return_to_plan(self):
        context = {
            "question": {"text": "请介绍你在订单服务中的接口设计。"},
            "jd": "Java 后端开发，熟悉 Spring Boot 与接口设计。",
            "resume": JAVA_RESUME,
            "history": [],
            "round": 3,
        }
        for answer in ("我周末喜欢打篮球，经常和同学比赛到很晚。",
                       "今天天气不错，适合出去散步晒太阳。",
                       "先把鸡蛋打散，热锅凉油，再慢慢炒熟即可。"):
            self.assertTrue(is_off_topic(answer, context["question"]["text"], context["jd"], context["resume"]))
            follow = planned_followup({**context, "answer": answer, "off_topic": True})
            self.assertIsNotNone(follow)
            self.assertNotIn("篮球", follow.text)
            self.assertNotIn("天气", follow.text)
            self.assertNotIn("鸡蛋", follow.text)
            self.assertTrue(any(token in follow.text for token in ("订单", "Java", "Spring", "接口", "项目", "实习")))


class GrowthStateTests(unittest.TestCase):
    def test_report_status_distinguishes_queued_running_failed(self):
        from app.growth_repository import GrowthRepository
        from app.storage import Store
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        from pathlib import Path
        store = Store(Path(directory.name))
        store.initialize()
        repo = GrowthRepository(store)
        token = repo.claim("iv-1")
        self.assertTrue(token)
        status = repo.get("iv-1")
        self.assertIn(status["status"], {"queued", "running"})
        repo.mark_running("iv-1", token)
        self.assertEqual(repo.get("iv-1")["status"], "running")
        repo.finish("iv-1", token, error="生成超时，请重试")
        failed = repo.get("iv-1")
        self.assertEqual(failed["status"], "failed")
        retry = repo.claim("iv-1")
        self.assertTrue(retry)
        self.assertNotEqual(retry, token)


if __name__ == "__main__":
    unittest.main()
