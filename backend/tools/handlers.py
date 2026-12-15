"""Tool execution handlers wrapping existing backend services without duplicating business logic."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from pydantic import ValidationError

from app import job_embedding
from app.hybrid_index import rrf_fuse
from app.ingestion import IngestError, Store, clean_text, data_directory, detect_type, extract_text
from app.job_repository import JobRepository
from app.matching import LlmError, MatchJobs, cache_key
from app.resume_content import classify_resume
from tools.schemas import (
    DiagnoseMatchInput,
    GetJobDetailInput,
    ParseResumeInput,
    SearchJobsInput,
    error_result,
    ok_result,
)

DEFAULT_TOOL_TIMEOUT = 30.0
TOOL_TIMEOUTS: dict[str, float] = {
    "parse_resume": 30.0,
    "search_jobs": 30.0,
    "get_job_detail": 30.0,
    "diagnose_match": 90.0,
}
_RECALL_EMBEDDING_TIMEOUT = 8
# 单进程内纯文本/本地文件简历注册表（SHA-256 派生键 -> 清洗后文本）；跨进程重启会清空
_IN_MEMORY_RESUME_REGISTRY: dict[str, str] = {}


def make_inline_resume_id(text: str) -> str:
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    return f"res_{digest}"


class ToolContext:
    """Shared container for existing backend services (no new DB tables or schema changes)."""

    def __init__(
        self,
        store: Store | None = None,
        job_repository: JobRepository | None = None,
        match_jobs: MatchJobs | None = None,
        resume_registry: dict[str, str] | None = None,
    ):
        self._store = store
        self._job_repository = job_repository
        self._match_jobs = match_jobs
        self.resume_registry: dict[str, str] = (
            resume_registry if resume_registry is not None else _IN_MEMORY_RESUME_REGISTRY
        )

    def register_resume(self, text: str) -> str:
        """Register inline/local-file resume text in the process-local SHA-256 registry."""
        resume_id = make_inline_resume_id(text)
        self.resume_registry[resume_id] = text
        return resume_id

    def resolve_resume_id(self, resume_id: str) -> tuple[str | None, dict[str, Any] | None]:
        """Resolve resume_id from durable Store first, then process-local registry."""
        row = self.store.get("resumes", resume_id)
        if row is not None:
            status = row["status"]
            if status == "parsing":
                return None, error_result("PARSE_FAILED", "简历仍在解析中，请稍后重试", retryable=True)
            if status in {"failed", "not_resume"}:
                return None, error_result(
                    "PARSE_FAILED",
                    "该简历解析失败或不是有效简历，请重新上传或调用 parse_resume",
                    retryable=False,
                )
            text = (row["text"] or "").strip()
            if text:
                return text, None
            return None, error_result(
                "RESUME_NOT_FOUND",
                f"未找到 resume_id='{resume_id}' 对应的有效简历文本，请先调用 parse_resume 解析简历获取新的 resume_id",
                retryable=False,
            )

        cached_text = self.resume_registry.get(resume_id)
        if cached_text and cached_text.strip():
            return cached_text.strip(), None

        return None, error_result(
            "RESUME_NOT_FOUND",
            f"未找到 resume_id='{resume_id}' 对应的简历（可能无效或已过期），请先调用 parse_resume 解析简历获取有效的 resume_id",
            retryable=False,
        )

    @property
    def store(self) -> Store:
        if self._store is None:
            self._store = Store(data_directory())
            self._store.initialize()
        return self._store

    @property
    def job_repository(self) -> JobRepository:
        if self._job_repository is None:
            self._job_repository = JobRepository(self.store)
        return self._job_repository

    @property
    def match_jobs(self) -> MatchJobs:
        if self._match_jobs is None:
            self._match_jobs = MatchJobs(self.store)
        return self._match_jobs


def _format_validation_error(exc: ValidationError) -> str:
    parts: list[str] = []
    for err in exc.errors(include_url=False):
        loc = ".".join(str(x) for x in err.get("loc", ()) if x != "__root__")
        msg = err.get("msg", "参数不合法")
        if msg.startswith("Value error, "):
            msg = msg[len("Value error, "):]
        parts.append(f"{loc}: {msg}" if loc else msg)
    return "；".join(parts) or "参数校验失败"


async def handle_parse_resume(params: ParseResumeInput, ctx: ToolContext) -> dict[str, Any]:
    if params.file_id:
        row = ctx.store.get("resumes", params.file_id)
        if row is not None:
            status = row["status"]
            if status == "parsing":
                return error_result("PARSE_FAILED", "简历仍在解析中，请稍后重试", retryable=True)
            if status in {"failed", "not_resume"}:
                err_info = json.loads(row["error"]) if row["error"] else {}
                msg = err_info.get("message") if isinstance(err_info, dict) else "简历解析失败或内容不是有效简历"
                return error_result("PARSE_FAILED", str(msg), retryable=False)
            text = (row["text"] or "").strip()
            if not text:
                return error_result("PARSE_FAILED", "简历解析文本为空", retryable=False)
            return ok_result({
                "resume_id": row["id"],
                "name": row["name"],
                "source": row["source"],
                "provider": row["provider"],
                "status": status,
                "chars": row["chars"] or len(text),
                "pages": row["pages"],
                "low_conf": row["low_conf"],
                "resume_text": text,
            })

        in_mem_text = ctx.resume_registry.get(params.file_id)
        if in_mem_text:
            return ok_result({
                "resume_id": params.file_id,
                "name": "inline_resume",
                "source": "inline_text",
                "provider": "local",
                "status": "parsed",
                "chars": len(in_mem_text),
                "pages": 1,
                "low_conf": 0,
                "resume_text": in_mem_text,
            })

        candidate_path = Path(params.file_id)
        if candidate_path.is_file():
            try:
                max_pages = max(1, min(30, int(os.getenv("MAX_RESUME_PAGES", "10"))))
                kind = await asyncio.to_thread(detect_type, candidate_path)
                extracted = await asyncio.to_thread(extract_text, candidate_path, kind, max_pages)
            except IngestError as exc:
                msg = exc.detail.get("message") if isinstance(exc.detail, dict) else str(exc)
                code = exc.detail.get("code") if isinstance(exc.detail, dict) else ""
                return error_result(
                    "PARSE_FAILED",
                    str(msg or "文件解析失败"),
                    retryable=(code == "OCR_UNAVAILABLE"),
                )
            if extracted["status"] == "not_resume":
                err = extracted.get("error") or {}
                return error_result(
                    "PARSE_FAILED",
                    str(err.get("message", "文件内容不是有效简历")),
                    retryable=False,
                )
            resume_id = ctx.register_resume(extracted["text"])
            return ok_result({
                "resume_id": resume_id,
                "name": candidate_path.name,
                "source": extracted["source"],
                "provider": extracted["provider"],
                "status": extracted["status"],
                "chars": extracted["chars"],
                "pages": extracted["pages"],
                "low_conf": extracted["low_conf"],
                "resume_text": extracted["text"],
            })

        return error_result(
            "EMPTY_RESULT",
            f"未找到 file_id='{params.file_id}' 对应的已上传简历或本地文件，请确认 file_id 或改传 resume_text",
            retryable=True,
        )

    assert params.resume_text is not None
    cleaned = clean_text(params.resume_text)
    if not cleaned:
        return error_result("PARSE_FAILED", "清洗后的简历文本为空", retryable=False)
    classification = classify_resume(cleaned)
    if classification.status == "not_resume":
        err_msg = (classification.error or {}).get("message", "输入文本不是有效简历")
        return error_result("PARSE_FAILED", str(err_msg), retryable=False)
    resume_id = ctx.register_resume(cleaned)
    return ok_result({
        "resume_id": resume_id,
        "name": "inline_resume",
        "source": "inline_text",
        "provider": "local",
        "status": classification.status,
        "chars": len(cleaned),
        "pages": 1,
        "low_conf": 0,
        "resume_text": cleaned,
    })


async def handle_search_jobs(params: SearchJobsInput, ctx: ToolContext) -> dict[str, Any]:
    repo = ctx.job_repository
    candidates = repo.recommendation_candidates(city=params.city)
    if not candidates:
        city_hint = f"（城市：{params.city}）" if params.city else ""
        return error_result(
            "EMPTY_RESULT",
            f"未找到符合筛选条件的岗位{city_hint}，可尝试更换城市或去掉城市限制后重试",
            retryable=True,
        )

    candidate_id_set = {job.job_id for job in candidates}
    bm25_scores = await asyncio.to_thread(repo.bm25_index.score, params.query, candidate_id_set)
    rankings: list[list[str]] = []
    if bm25_scores:
        bm25_rank = [jid for jid, _ in sorted(bm25_scores.items(), key=lambda kv: (-kv[1], kv[0]))]
        rankings.append(bm25_rank)

    recall_mode = "bm25"
    vector_index = getattr(repo, "vector_index", None)
    if (
        os.getenv("JOB_EMBEDDING_ENABLED", "false").lower() == "true"
        and vector_index is not None
        and getattr(vector_index, "available", False)
    ):
        try:
            recall_gate = getattr(ctx.match_jobs, "embed_gate", None) or ctx.match_jobs.llm_gate
            query_vec = await job_embedding.embed_single(
                params.query, recall_gate, timeout=_RECALL_EMBEDDING_TIMEOUT
            )
            vec_hits = await asyncio.to_thread(vector_index.search, query_vec, candidate_id_set, max(60, params.top_k * 3))
            if vec_hits:
                rankings.append([jid for jid, _ in vec_hits])
                recall_mode = "bm25+embedding_rrf"
        except job_embedding.EmbeddingError:
            pass

    if not rankings:
        return error_result(
            "EMPTY_RESULT",
            f"在候选岗位中未检索到与 '{params.query}' 匹配的岗位，请尝试更通用的关键词或放宽城市条件",
            retryable=True,
        )

    if len(rankings) > 1:
        fused = rrf_fuse(rankings)
        ordered_ids = sorted(
            fused.keys(),
            key=lambda jid: (-fused[jid], -bm25_scores.get(jid, 0.0), jid),
        )[:params.top_k]
        score_map = {jid: round(fused[jid], 6) for jid in ordered_ids}
    else:
        ordered_ids = rankings[0][:params.top_k]
        score_map = {jid: round(bm25_scores.get(jid, 0.0), 4) for jid in ordered_ids}

    items = []
    for jid in ordered_ids:
        job = repo.job_dict(jid)
        if not job:
            continue
        jd_text = job.get("jd_text", "")
        items.append({
            "job_id": job["job_id"],
            "title": job["title"],
            "company": job["company"],
            "cities": job.get("cities", []),
            "category": job.get("category"),
            "education": job.get("education"),
            "salary": job.get("salary"),
            "application_status": job.get("application_status"),
            "published_at": job.get("published_at") or "未说明",
            "recall_score": score_map.get(jid, 0.0),
            "jd_preview": jd_text[:160] + ("..." if len(jd_text) > 160 else ""),
        })

    return ok_result({
        "query": params.query,
        "city": params.city,
        "normalized_city": params.city,
        "recall_mode": recall_mode,
        "total_candidates_in_scope": len(candidates),
        "returned": len(items),
        "jobs": items,
    })


async def handle_diagnose_match(params: DiagnoseMatchInput, ctx: ToolContext) -> dict[str, Any]:
    if params.resume_id:
        resolved_text, err = ctx.resolve_resume_id(params.resume_id)
        if err is not None:
            return err
        assert resolved_text is not None
        if len(resolved_text) < 30:
            return error_result(
                "INVALID_PARAMS",
                "resume_id 对应的简历文本不足 30 字，无法进行匹配诊断",
                retryable=False,
            )
        resume_text = resolved_text
    else:
        assert params.resume_text is not None
        resume_text = params.resume_text

    job = ctx.job_repository.jobs.get(params.job_id)
    if job is None:
        return error_result(
            "EMPTY_RESULT",
            f"未找到 job_id='{params.job_id}' 对应的岗位，请先调用 search_jobs 获取真实 job_id",
            retryable=True,
        )

    cache_hit = ctx.match_jobs.cache_get(cache_key(resume_text, job.jd_text)) is not None

    try:
        report = await ctx.match_jobs.report_for(resume_text, job.jd_text)
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, dict) else {"message": str(exc.detail)}
        msg = str(detail.get("message") or "诊断参数不符合要求")
        if exc.status_code in (400, 413, 422):
            return error_result("INVALID_PARAMS", msg, retryable=False)
        if exc.status_code == 504:
            return error_result("TIMEOUT", "模型诊断超时，请稍后重试", retryable=True)
        return error_result("PARSE_FAILED", msg, retryable=True)
    except LlmError as exc:
        reason = str(exc)
        if reason in {"diagnose_timeout", "diagnose_http_504"}:
            return error_result("TIMEOUT", "模型诊断超时，请稍后重试", retryable=True)
        if reason in {"diagnose_http_400", "diagnose_http_413", "diagnose_http_422"}:
            return error_result(
                "INVALID_PARAMS",
                "简历文本不符合诊断要求（需为有效简历且长度合法）",
                retryable=False,
            )
        return error_result(
            "PARSE_FAILED",
            f"模型结构化诊断失败（{reason}），可稍后重试",
            retryable=True,
        )

    data = report.model_dump(mode="json")
    data["job_id"] = job.job_id
    data["job_title"] = job.title
    data["company"] = job.company
    data["cache_hit"] = cache_hit
    if params.resume_id:
        data["resume_id"] = params.resume_id
    return ok_result(data)


async def handle_get_job_detail(params: GetJobDetailInput, ctx: ToolContext) -> dict[str, Any]:
    job = ctx.job_repository.job_dict(params.job_id)
    if job is None:
        return error_result(
            "EMPTY_RESULT",
            f"未找到 job_id='{params.job_id}' 对应的岗位，请先调用 search_jobs 查询有效 job_id",
            retryable=True,
        )
    detail = dict(job)
    detail["published_at_display"] = detail.get("published_at") or "未说明"
    return ok_result(detail)


TOOL_REGISTRY: dict[str, tuple[type, Any]] = {
    "parse_resume": (ParseResumeInput, handle_parse_resume),
    "search_jobs": (SearchJobsInput, handle_search_jobs),
    "diagnose_match": (DiagnoseMatchInput, handle_diagnose_match),
    "get_job_detail": (GetJobDetailInput, handle_get_job_detail),
}


async def execute_tool(
    name: str,
    raw_arguments: str | dict[str, Any] | None,
    ctx: ToolContext,
    *,
    timeout_seconds: float | None = None,
) -> dict[str, Any]:
    """Validate arguments with Pydantic, enforce tiered timeout, and never raise uncaught exceptions."""
    entry = TOOL_REGISTRY.get(name)
    if entry is None:
        return error_result(
            "INVALID_PARAMS",
            f"未知工具 '{name}'，可用工具为：{', '.join(TOOL_REGISTRY.keys())}",
            retryable=True,
        )

    input_model, handler = entry
    effective_timeout = (
        timeout_seconds if timeout_seconds is not None else TOOL_TIMEOUTS.get(name, DEFAULT_TOOL_TIMEOUT)
    )

    if raw_arguments is None or raw_arguments == "":
        parsed_args: dict[str, Any] = {}
    elif isinstance(raw_arguments, str):
        try:
            loaded = json.loads(raw_arguments)
        except json.JSONDecodeError as exc:
            return error_result(
                "INVALID_PARAMS",
                f"工具参数不是合法 JSON（{exc.msg}），请输出合法的 JSON 对象",
                retryable=True,
            )
        if not isinstance(loaded, dict):
            return error_result(
                "INVALID_PARAMS",
                "工具参数必须是一个 JSON 对象",
                retryable=True,
            )
        parsed_args = loaded
    elif isinstance(raw_arguments, dict):
        parsed_args = raw_arguments
    else:
        return error_result(
            "INVALID_PARAMS",
            "工具参数格式不支持，请传入 JSON 对象",
            retryable=True,
        )

    try:
        validated = input_model.model_validate(parsed_args)
    except ValidationError as exc:
        return error_result(
            "INVALID_PARAMS",
            _format_validation_error(exc),
            retryable=True,
        )

    try:
        async with asyncio.timeout(effective_timeout):
            return await handler(validated, ctx)
    except TimeoutError:
        return error_result(
            "TIMEOUT",
            f"工具 {name} 执行超过 {effective_timeout:.0f} 秒超时，请稍后重试或缩小查询范围",
            retryable=True,
        )
    except Exception as exc:
        return error_result(
            "PARSE_FAILED",
            f"工具 {name} 执行发生内部错误（{type(exc).__name__}）",
            retryable=False,
        )
