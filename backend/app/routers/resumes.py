import asyncio
import hashlib
import json
import os
import tempfile
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Request, UploadFile

from app.errors import fail
from app.ingestion import IngestError, clean_text, detect_type
from app.resume_content import classify_resume
from app.resume_text import clean_resume_record

router = APIRouter()


@router.post("/api/resumes/batch", status_code=202)
async def upload_batch(
    request: Request,
    files: list[UploadFile] = File(
        default=[],
        description="简历文件列表，与前端 FormData 的 files 字段一致",
        # Explicit binary format keeps Swagger's file picker compatible with
        # Pydantic versions that emit only contentMediaType for UploadFile.
        json_schema_extra={"items": {"type": "string", "format": "binary"}},
    ),
    legacy_files: list[UploadFile] = File(
        default=[],
        alias="files[]",
        description="兼容原有客户端；与 files 合计最多 20 份",
        json_schema_extra={"items": {"type": "string", "format": "binary"}},
    ),
):
    files = [*files, *legacy_files]
    paths = []
    uploads = []
    try:
        if not files:
            fail(422, "VALIDATION_ERROR", "请通过 files 或 files[] 字段至少上传一份简历")
        if len(files) > 20:
            fail(400, "TOO_MANY_RESUMES", "每次最多上传 20 份简历")
        limit = min(15, max(1, int(os.getenv("MAX_UPLOAD_MB", "15")))) * 1024 * 1024
        for file in files:
            # Never trust filenames as paths or extensions as file types.
            name = (file.filename or "简历").replace("\\", "/").rsplit("/", 1)[-1][:255] or "简历"
            digest = hashlib.sha256()
            size = 0
            with tempfile.NamedTemporaryFile(dir=request.app.state.store.directory, suffix=".tmp", delete=False) as stream:
                path = Path(stream.name)
                paths.append(path)
                while chunk := await file.read(64 * 1024):
                    size += len(chunk)
                    if size > limit:
                        fail(413, "FILE_TOO_LARGE", f"单份文件不得超过 {limit // (1024 * 1024)}MB")
                    digest.update(chunk)
                    stream.write(chunk)
            if not size:
                fail(400, "INVALID_INPUT", "不能上传空文件")
            kind = await asyncio.to_thread(detect_type, path)
            uploads.append(dict(name=name, sha256=digest.hexdigest(), path=path, kind=kind))
        identifier = request.app.state.store.enqueue(uploads, request.state.owner)
        request.app.state.ingest_jobs.submit(identifier)
        return {"task_id": identifier}
    except IngestError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from None
    finally:
        for path in paths:
            path.unlink(missing_ok=True)
        for file in files:
            await file.close()


@router.get("/api/tasks/{task_id}")
async def get_task(task_id: str, request: Request):
    store = request.app.state.store
    task = store.get("tasks", task_id)
    if not task or task["kind"] != "ingest":
        fail(404, "TASK_NOT_FOUND", "任务不存在")
    items = []
    for resume_id in json.loads(task["payload"])["resume_ids"]:
        row = store.get("resumes", resume_id)
        # The frontend only renders terminal item states. Overall stage/progress
        # still reflect queued/running work, without pretending parsing is ready.
        if row["status"] == "parsing":
            continue
        row = clean_resume_record(row, store)
        preview = clean_text(row["text"] or "")
        items.append(dict(resume_id=row["id"], name=row["name"], chars=len(preview),
                          status=row["status"], preview=preview[:60],
                          error=json.loads(row["error"]) if row["error"] else None))
        items[-1]["low_conf"] = row["low_conf"]
    error = json.loads(task["error"]) if task["error"] else None
    return dict(status=task["status"], stage=task["stage"], progress=task["progress"],
                error=error["message"] if isinstance(error, dict) else error,
                error_code=error.get("code") if isinstance(error, dict) else None, items=items)


@router.get("/api/resumes/{resume_id}/text")
async def get_text(resume_id: str, request: Request):
    row = request.app.state.store.get("resumes", resume_id)
    if not row:
        fail(404, "RESUME_NOT_FOUND", "简历不存在")
    if row["status"] == "parsing":
        fail(409, "RESUME_NOT_READY", "简历正在解析，请稍后重试")
    if row["status"] in {"failed", "not_resume"}:
        error = json.loads(row["error"])
        status = {"OCR_UNAVAILABLE": 503, "UNSUPPORTED_FILE": 415, "OCR_FAILED": 422,
                  "CONTENT_MISMATCH": 422}.get(error["code"], 400)
        raise HTTPException(status_code=status, detail=error)
    row = clean_resume_record(row, request.app.state.store)
    text = clean_text(row["text"] or "")
    status = row["status"]
    if status == "need_review" and classify_resume(text, low_conf=row.get("low_conf") or 0).status == "ready":
        status = "ready"
        request.app.state.store.update("resumes", resume_id, status=status, text=text, chars=len(text), error=None)
    return dict(resume_id=row["id"], name=row["name"], chars=len(text), text=text)
