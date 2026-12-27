import unittest

from pydantic import ValidationError

from app.growth_schemas import DeepReport, ReportDraft
from app.growth_scoring import WEIGHTS, comparable, overall_score, validate_report
from app.growth_service import GrowthService
from unittest.mock import MagicMock, patch


def sample(scores):
    return {
        "summary": "总结", "strengths": ["优势"], "weaknesses": ["不足"],
        "priorities": ["一", "二", "三"], "advice": ["建议"],
        "dimensions": {
            name: {"score": score, "reason": "依据", "evidence": [] if score is None else
                   [{"round": 1, "quote": "使用单元测试"}]}
            for name, score in zip(WEIGHTS, scores)
        },
        "rounds": [{"round": i, "analysis": "分析", "example": "示范", "rationale": "理由"}
                   for i in range(1, 6)],
    }


def complete(scores):
    data = sample(scores)
    for item in data["rounds"]:
        item.update(question="面试问题", answer="我使用单元测试验证接口")
    return data


class GrowthScoringTests(unittest.TestCase):
    def test_overview_validates_reports_linearly(self):
        repository = MagicMock()
        rows = [{"id": str(i), "status": "completed", "created_at": i, "title": "岗位"} for i in range(40)]
        repository.history.summaries.return_value = (rows, len(rows))
        repository.interview.return_value = {"id": "authorized"}
        report = complete([80] * 6)
        report.update(version="1", overall_score=80, generated_at="2026-01-01", job_direction="计算机 / 后端开发")
        repository.get.return_value = {"report": report}
        service = GrowthService(repository, None)
        original = DeepReport.model_validate
        with patch.object(DeepReport, "model_validate", wraps=original) as validate:
            result = service.overview("owner")
        self.assertEqual(len(result["reports"]), 40)
        self.assertLessEqual(validate.call_count, 82)

    def test_weighted_score_and_missing_dimensions(self):
        report = ReportDraft.model_validate(sample([100, 80, 60, 40, None, None]))
        self.assertEqual(overall_score(report), 72.9)
        report = ReportDraft.model_validate(sample([100, 80, 60, None, None, None]))
        self.assertIsNone(overall_score(report))

    def test_evidence_must_match_original_answer(self):
        report = ReportDraft.model_validate(sample([80] * 6))
        validate_report(report, ["我使用单元测试验证接口"] * 5)
        with self.assertRaises(ValueError):
            validate_report(report, ["不包含引用的回答"] * 5)
        data = sample([80] * 6)
        data["dimensions"]["communication"]["evidence"] = []
        with self.assertRaises(ValidationError):
            ReportDraft.model_validate(data)

    def test_comparison_requires_direction_version_and_same_valid_dimensions(self):
        first = DeepReport(**complete([80] * 6), overall_score=80, generated_at="2026-01-01", job_direction="计算机 / 后端开发")
        second = DeepReport(**complete([80] * 6), overall_score=80, generated_at="2026-01-02", job_direction="计算机 / 后端开发")
        self.assertTrue(comparable(first, second))
        first.job_direction = second.job_direction = "计算机"
        self.assertFalse(comparable(first, second))
        first.job_direction = "计算机 / 后端开发"
        second.job_direction = "计算机 / 数据分析"
        self.assertFalse(comparable(first, second))
        second.job_direction = "计算机 / 后端开发"
        self.assertTrue(comparable(first, second))
        second.job_direction = None
        self.assertFalse(comparable(first, second))
        third = DeepReport(**complete([80, 80, 80, 80, None, None]), overall_score=80,
                           generated_at="2026-01-03", job_direction="后端")
        self.assertFalse(comparable(first, third))


if __name__ == "__main__":
    unittest.main()
