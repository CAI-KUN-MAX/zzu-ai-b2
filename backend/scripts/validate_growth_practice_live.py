"""Opt-in live practice check using only synthetic data."""
import asyncio

import app.diagnosis_service  # Loads the existing backend environment configuration.
from app.growth_schemas import PracticeFeedbackDraft, PracticeQuestionDraft
from app.growth_service import GrowthService


async def main():
    service = GrowthService(None, asyncio.Semaphore(1))
    try:
        question = await service.practice_model("请生成一道单独的接口测试练习题。",
                                                {"job": "虚构后端开发岗位", "dimension": "problem_solving"},
                                                PracticeQuestionDraft)
        feedback = await service.practice_model("请针对回答提供具体反馈和改进建议。",
            {"question": question.question, "answer": "我会准备正常输入、空值和异常参数，验证返回结果并记录测试情况。"},
            PracticeFeedbackDraft)
    except Exception as exc:
        print("PRACTICE_LIVE_FAILED", type(exc).__name__)
        return 1
    print("PRACTICE_LIVE_OK", "question", bool(question.question), "improvements", len(feedback.improvements))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
