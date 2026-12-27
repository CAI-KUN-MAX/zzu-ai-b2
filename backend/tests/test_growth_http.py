import json
import os
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch

from app.main import app
from app.growth_schemas import PracticeFeedbackDraft, PracticeQuestionDraft
from app.interview_schemas import AnswerDraft
from fixture_client import CsrfClient
from test_growth_scoring import complete


class GrowthHttpTests(unittest.TestCase):
    def setUp(self):
        # Keep the isolated fixture directory; this suite never deletes files.
        self.directory = tempfile.mkdtemp(prefix="growth-http-")
        self.environment = patch.dict(os.environ, {"DATA_DIR": self.directory, "ENABLE_DOCS": "false"})
        self.environment.start()
        self.context = CsrfClient(app)
        self.client = self.context.__enter__()
        self.client.get("/api/history")
        self.owner = "guest:" + self.client.cookies.get("resume_guest")
        self.stranger = CsrfClient(app)
        self.stranger.get("/api/history")
        turns = [{"question": {"id": str(i), "text": "面试问题", "focus": "能力", "source": "llm"},
                  "answer": "我使用单元测试验证接口", "response": {"feedback": {"strengths": [], "improvements": [], "reference_points": []}}}
                 for i in range(5)]
        state = {"status": "completed", "round": 5, "question": None, "turns": turns}
        with app.state.store.connect() as db:
            db.execute("INSERT INTO resumes (id,name,sha256,file_path,source,text,chars,status,created_at,owner) VALUES ('r','简历','hash','unused','docx','测试简历',4,'ready','2020-01-01',?)", (self.owner,))
            db.execute("INSERT INTO interviews (id,resume_id,resume_text,jd_text,state,created_at,expires_at) VALUES ('i','r','测试简历','测试岗位',?,1,2)", (json.dumps(state),))
        app.state.store.grant_guest(self.owner, ["r", "i"])
        self.report = complete([80] * 6)
        self.report.update(version="1", overall_score=80, generated_at="2026-01-01", job_direction="计算机")

    def tearDown(self):
        self.stranger.close()
        self.context.__exit__(None, None, None)
        self.environment.stop()

    def test_history_generation_and_cross_user_isolation(self):
        with patch.object(app.state.growth, "generate", new=AsyncMock(return_value=self.report)):
            self.assertEqual(self.stranger.get("/api/interviews/i/deep-report").status_code, 404)
            self.assertEqual(self.client.get("/api/interviews/i/deep-report").json()["status"], "not_started")
            response = self.client.post("/api/interviews/i/deep-report")
            self.assertEqual(response.status_code, 200, response.text)
            for _ in range(20):
                result = self.client.get("/api/interviews/i/deep-report")
                if result.json()["status"] == "succeeded":
                    break
            self.assertEqual(result.json()["status"], "succeeded", result.text)
            self.assertEqual(result.headers["cache-control"], "no-store")
            self.assertEqual(self.stranger.get("/api/growth/compare?first=i&second=i").status_code, 404)
            self.assertEqual(self.stranger.get("/api/growth").json()["reports"], [])
            pdf = self.client.get("/api/interviews/i/deep-report.pdf")
            self.assertEqual(pdf.status_code, 200, pdf.text[:200] if pdf.status_code != 200 else "")
            self.assertTrue(pdf.content.startswith(b"%PDF"))
            self.assertEqual(self.stranger.get("/api/interviews/i/deep-report.pdf").status_code, 404)

    def test_interview_grant_alone_does_not_grant_resume(self):
        stranger_owner = "guest:" + self.stranger.cookies.get("resume_guest")
        app.state.store.grant_guest(stranger_owner, ["i"])
        self.assertEqual(self.stranger.get("/api/interviews/i/deep-report").status_code, 404)

    def test_practice_round_trip_and_isolation(self):
        token = app.state.growth.repository.claim("i")
        app.state.growth.repository.finish("i", token, self.report)
        mocked = AsyncMock(side_effect=[PracticeQuestionDraft(question="请说明接口测试方法"),
                                       PracticeFeedbackDraft(feedback="思路清晰", improvements=["补充边界条件"])])
        with patch.object(app.state.growth, "practice_model", new=mocked):
            created = self.client.post("/api/growth/practices", json={"interview_id": "i", "dimension": "problem_solving"})
            self.assertEqual(created.status_code, 200, created.text)
            identifier = created.json()["id"]
            answer = "我会编写单元测试验证接口的正常流程与边界条件。"
            finished = self.client.post(f"/api/growth/practices/{identifier}/answer", json={"answer": answer})
            self.assertEqual(finished.status_code, 200, finished.text)
            self.assertEqual(finished.json()["feedback"]["feedback"], "思路清晰")
            self.assertEqual(self.client.post(f"/api/growth/practices/{identifier}/answer", json={"answer": answer}).status_code, 200)
            self.assertEqual(mocked.await_count, 2)
            self.assertEqual(len(self.client.get("/api/growth/practices").json()["items"]), 1)
            self.assertEqual(self.stranger.get("/api/growth/practices").json()["items"], [])
            self.assertEqual(self.stranger.post(f"/api/growth/practices/{identifier}/answer", json={"answer": answer}).status_code, 404)

    def test_fifth_answer_replay_does_not_retry_failed_report(self):
        with app.state.store.connect() as db:
            row = db.execute("SELECT state FROM interviews WHERE id='i'").fetchone()
            state = json.loads(row["state"])
            state.update(status="active", round=5,
                         question={"id": "q5", "text": "请说明如何验证接口？", "focus": "测试", "source": "llm"},
                         turns=state["turns"][:4])
            db.execute("UPDATE interviews SET state=?,expires_at=? WHERE id='i'",
                       (json.dumps(state, ensure_ascii=False), time.time() + 600))
        draft = AnswerDraft.model_validate({"feedback": {"strengths": [], "improvements": ["补充边界条件"],
                                                          "reference_points": ["验证异常输入"]}, "next_question": None})
        answer = "我会使用单元测试验证正常流程和异常输入，并检查接口返回结果。"
        interview_model = AsyncMock(return_value=(draft, "llm"))
        report_model = AsyncMock(side_effect=RuntimeError("synthetic failure"))
        with patch.object(app.state.interviews, "generate", interview_model), patch.object(app.state.growth, "generate", report_model):
            first = self.client.post("/api/interviews/i/answers", json={"question_id": "q5", "answer_text": answer})
            self.assertEqual(first.status_code, 200, first.text)
            self.assertEqual(first.json()["status"], "completed")
            for _ in range(20):
                status = self.client.get("/api/interviews/i/deep-report").json()["status"]
                if status == "failed":
                    break
            self.assertEqual(status, "failed")
            replay = self.client.post("/api/interviews/i/answers", json={"question_id": "q5", "answer_text": answer})
            self.assertEqual(replay.json(), first.json())
            self.assertEqual(interview_model.await_count, 1)
            self.assertEqual(report_model.await_count, 1)
            self.assertEqual(self.client.post("/api/interviews/i/deep-report").status_code, 200)
            for _ in range(20):
                if report_model.await_count == 2:
                    break
                self.client.get("/api/interviews/i/deep-report")
            self.assertEqual(report_model.await_count, 2)


if __name__ == "__main__":
    unittest.main()
