"""HTTP endpoints for deep interview reports."""

from fastapi import APIRouter, Request, Response
from starlette.concurrency import run_in_threadpool

from fastapi import HTTPException
from app.growth_schemas import DeepReportStatus, DirectionUpdate, GoalUpdate, PracticeAnswer, PracticeCreate

router = APIRouter()


@router.get("/api/interviews/{interview_id}/deep-report", response_model=DeepReportStatus)
async def report_status(interview_id: str, request: Request):
    return request.app.state.growth.status(request.state.owner, interview_id)


@router.post("/api/interviews/{interview_id}/deep-report", response_model=DeepReportStatus)
async def generate_report(interview_id: str, request: Request):
    return request.app.state.growth.start(request.state.owner, interview_id)


@router.get("/api/growth")
async def overview(request: Request):
    return await run_in_threadpool(request.app.state.growth.overview, request.state.owner)


@router.get("/api/growth/compare")
async def compare(request: Request, first: str, second: str):
    return request.app.state.growth.compare(request.state.owner, first, second)


@router.post("/api/growth/goal")
async def update_goal(payload: GoalUpdate, request: Request):
    return {"goal": request.app.state.growth.repository.goal(request.state.owner, payload.goal)}


@router.post("/api/interviews/{interview_id}/job-direction")
async def update_direction(interview_id: str, payload: DirectionUpdate, request: Request):
    request.app.state.growth.authorized(request.state.owner, interview_id)
    if not request.app.state.growth.repository.direction(interview_id, payload.direction):
        raise HTTPException(409, detail={"code": "REPORT_NOT_READY", "message": "请先生成复盘报告"})
    return {"direction": payload.direction}


@router.get("/api/growth/practices")
async def list_practices(request: Request):
    return {"items": request.app.state.growth.list_practices(request.state.owner)}


@router.post("/api/growth/practices")
async def create_practice(payload: PracticeCreate, request: Request):
    return await request.app.state.growth.create_practice(request.state.owner, payload.interview_id, payload.dimension)


@router.post("/api/growth/practices/{practice_id}/answer")
async def answer_practice(practice_id: str, payload: PracticeAnswer, request: Request):
    return await request.app.state.growth.answer_practice(request.state.owner, practice_id, payload.answer)


@router.get("/api/interviews/{interview_id}/deep-report.pdf")
async def download_report(interview_id: str, request: Request):
    growth = request.app.state.growth
    interview = growth.authorized(request.state.owner, interview_id)
    saved = growth.repository.get(interview_id)
    if not saved or not saved["report"]:
        raise HTTPException(409, detail={"code": "REPORT_NOT_READY", "message": "请先生成复盘报告"})
    try:
        from app.growth_pdf import render_pdf
        from app.growth_schemas import DeepReport
        from app.growth_scoring import comparable
        from datetime import datetime, timezone
        timestamp = datetime.fromtimestamp(interview["created_at"], timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        target = interview["jd_text"].strip().splitlines()[0][:200] if interview["jd_text"].strip() else "未说明"
        current = DeepReport.model_validate(saved["report"])
        history = "暂无可比较记录"
        reports = growth.overview(request.state.owner)["reports"]
        for index, entry in enumerate(reports):
            if entry["interview_id"] != interview_id:
                continue
            for older in reports[index + 1:]:
                previous = DeepReport.model_validate(older["report"])
                if comparable(previous, current) and previous.overall_score is not None and current.overall_score is not None:
                    history = f"相较上一次可比面试，综合分变化 {current.overall_score - previous.overall_score:+.1f} 分。"
                    break
            break
        content = render_pdf(saved["report"], target=target, interview_date=timestamp, history=history)
    except ImportError:
        raise HTTPException(503, detail={"code": "PDF_UNAVAILABLE", "message": "PDF 生成组件暂不可用"}) from None
    return Response(content, media_type="application/pdf", headers={"Content-Disposition": "attachment; filename=interview-report.pdf", "Cache-Control": "no-store"})
