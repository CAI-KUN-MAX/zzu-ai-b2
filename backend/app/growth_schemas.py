"""Contracts for evidence-grounded interview growth reports."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from app.job_schemas import Category


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


Text = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=2000)]
DimensionName = Literal["professional_knowledge", "logical_thinking", "communication",
                        "project_practice", "problem_solving", "job_fit"]
SpecificDirection = Literal["计算机 / 后端开发", "计算机 / 前端开发", "计算机 / 数据分析", "计算机 / 算法", "计算机 / 测试"]


class Evidence(StrictModel):
    round: int = Field(strict=True, ge=1, le=5)
    quote: Text


class Dimension(StrictModel):
    score: int | None = Field(ge=0, le=100, strict=True)
    reason: Text
    evidence: list[Evidence] = Field(max_length=5)

    @model_validator(mode="after")
    def require_evidence_for_score(self):
        if self.score is not None and not self.evidence:
            raise ValueError("scored dimension requires evidence")
        return self


class RoundReview(StrictModel):
    round: int = Field(strict=True, ge=1, le=5)
    analysis: Text
    example: Text
    rationale: Text


class ReportRound(RoundReview):
    question: str
    answer: str


class ReportDraft(StrictModel):
    summary: Text
    strengths: list[Text] = Field(min_length=1, max_length=5)
    weaknesses: list[Text] = Field(min_length=1, max_length=5)
    priorities: list[Text] = Field(min_length=3, max_length=3)
    advice: list[Text] = Field(min_length=1, max_length=5)
    dimensions: dict[DimensionName, Dimension]
    rounds: list[RoundReview] = Field(min_length=5, max_length=5)

    @model_validator(mode="after")
    def complete_dimensions_and_rounds(self):
        names = {"professional_knowledge", "logical_thinking", "communication",
                 "project_practice", "problem_solving", "job_fit"}
        if set(self.dimensions) != names or {item.round for item in self.rounds} != set(range(1, 6)):
            raise ValueError("six dimensions and five distinct rounds are required")
        return self


class DeepReport(ReportDraft):
    rounds: list[ReportRound] = Field(min_length=5, max_length=5)
    version: Literal["1"] = "1"
    overall_score: float | None
    generated_at: str
    job_direction: str | None = None


class DeepReportStatus(StrictModel):
    interview_id: str
    status: Literal["not_started", "queued", "running", "succeeded", "failed"]
    report: DeepReport | None = None
    error: str | None = None


class DirectionUpdate(StrictModel):
    direction: SpecificDirection | Category | None


class GoalUpdate(StrictModel):
    goal: Literal["auto", "professional_knowledge", "logical_thinking", "communication",
                  "project_practice", "problem_solving", "job_fit"]


class PracticeCreate(StrictModel):
    interview_id: str
    dimension: DimensionName


class PracticeAnswer(StrictModel):
    answer: Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=20, max_length=3000)]


class PracticeQuestionDraft(StrictModel):
    question: Text


class PracticeFeedbackDraft(StrictModel):
    feedback: Text
    improvements: list[Text] = Field(min_length=1, max_length=5)
