"""Opt-in live model check with synthetic interview data; prints no model content."""
import asyncio

import app.diagnosis_service  # Loads the existing backend environment configuration.
from app.growth_service import GrowthService


async def main():
    answers = [
        "我设计接口并使用单元测试验证报名功能和重复提交处理。",
        "我先分析需求，再划分步骤并验证每一步的预期结果。",
        "我在团队中说明接口约定，收集反馈并调整实现方式。",
        "我用数据库唯一约束处理重复数据，并编写测试验证结果。",
        "我根据岗位需求学习接口设计，并复盘已完成的项目。",
    ]
    turns = [{"question": {"text": "请具体说明你的思路和验证方法"}, "answer": answer} for answer in answers]
    row = {"resume_text": "计算机专业学生，参与校园活动报名接口开发。",
           "jd_text": "招聘后端开发实习生，需要 Python、接口设计与测试能力。"}
    try:
        report = await GrowthService(None, asyncio.Semaphore(1)).generate(row, {"turns": turns})
    except Exception as exc:
        print("LIVE_FAILED", type(exc).__name__)
        return 1
    print("LIVE_OK", "dimensions", len(report["dimensions"]), "rounds", len(report["rounds"]),
          "scored", sum(item["score"] is not None for item in report["dimensions"].values()))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
