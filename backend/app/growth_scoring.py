"""Validate evidence and calculate scores without relying on model arithmetic."""

from decimal import Decimal, ROUND_HALF_UP

from app.growth_schemas import ReportDraft, SpecificDirection
from typing import get_args

WEIGHTS = {
    "professional_knowledge": 20,
    "logical_thinking": 20,
    "communication": 15,
    "project_practice": 15,
    "problem_solving": 15,
    "job_fit": 15,
}


def validate_report(draft: ReportDraft, answers: list[str]) -> None:
    if len(answers) != 5:
        raise ValueError("five answers required")
    for dimension in draft.dimensions.values():
        for evidence in dimension.evidence:
            if len(evidence.quote) < 4 or evidence.quote not in answers[evidence.round - 1]:
                raise ValueError("invalid answer evidence")


def overall_score(draft: ReportDraft) -> float | None:
    valid = [(WEIGHTS[name], item.score) for name, item in draft.dimensions.items()
             if item.score is not None]
    if len(valid) < 4:
        return None
    weighted = sum(weight * score for weight, score in valid)
    result = Decimal(weighted) / Decimal(sum(weight for weight, _ in valid))
    return float(result.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def comparable(first, second) -> bool:
    if first.version != second.version or first.job_direction not in get_args(SpecificDirection) or first.job_direction != second.job_direction:
        return False
    return {key for key, value in first.dimensions.items() if value.score is not None} == {
        key for key, value in second.dimensions.items() if value.score is not None}
