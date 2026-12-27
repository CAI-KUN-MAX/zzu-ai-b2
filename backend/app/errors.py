"""Shared HTTP error helper and resume readability validation."""
from fastapi import HTTPException


def fail(status: int, code: str, message: str):
    raise HTTPException(status_code=status, detail={"code": code, "message": message})


def validate_readable_resume(
    row,
    *,
    not_resume_message: str = "文件内容不是可用于匹配的简历，请重新上传",
    not_ready_message: str = "简历尚未解析完成或解析失败，请重新上传",
    empty_message: str = "简历文本为空，请重新上传",
):
    if not row:
        fail(404, "RESUME_NOT_FOUND", "简历不存在，请重新上传")
    if row["status"] == "not_resume":
        fail(422, "CONTENT_MISMATCH", not_resume_message)
    if row["status"] not in {"ready", "need_review"}:
        fail(409, "RESUME_NOT_READY", not_ready_message)
    if not row["text"].strip():
        fail(400, "INVALID_INPUT", empty_message)
    return row
