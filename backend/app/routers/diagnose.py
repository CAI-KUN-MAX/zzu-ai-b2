"""Thin HTTP router for /api/diagnose with compatibility re-exports for existing callers/tests."""
from fastapi import APIRouter, HTTPException, Request
from openai import AsyncOpenAI

from app import diagnosis_service
from app.diagnosis_service import (
    ALTERNATIVE_SEPARATOR,
    ASCII_STOPWORDS,
    ASCII_TERM,
    CALL_TIMEOUT,
    CLAUSE_SEPARATOR,
    DIMENSIONS,
    EDUCATION_REQUIREMENT,
    EVIDENCE_DIMENSIONS,
    LANGUAGE_NAMES,
    MAX_TOKENS,
    MAX_TOTAL_CHARS,
    MIN_CHARS,
    MIN_RETRY_BUDGET,
    MODEL,
    NO_EVIDENCE_CAP,
    REPAIR_TEMPERATURE,
    REQUIREMENT_WORDS,
    REWRITE_PLACEHOLDER,
    SEVERITY_ORDER,
    SYSTEM_PROMPT,
    TERM_IMPLICATIONS,
    TOTAL_TIMEOUT,
    YEARS,
    apply_response_options,
    ascii_requirement_groups,
    build_user_message,
    clause_is_covered,
    contradicts_resume,
    fallback_summary,
    keyword_in_text,
    logger,
    parse_report,
    quoted_from,
    requirement_keywords,
    safe_rewrite_prompt,
    suggestions_enabled,
    validate_length,
)
from app.schemas import DiagnoseRequest, DiagnoseResponse, ErrorResponse

router = APIRouter()


async def diagnose(payload: DiagnoseRequest):
    return await diagnosis_service.diagnose(
        payload,
        client_cls=AsyncOpenAI,
        total_timeout=TOTAL_TIMEOUT,
        call_timeout=CALL_TIMEOUT,
    )


@router.post("/api/diagnose", response_model=DiagnoseResponse,
             responses={status: {"model": ErrorResponse} for status in (400, 413, 422, 429, 500, 504)})
async def diagnose_http(payload: DiagnoseRequest, request: Request):
    match_jobs = getattr(request.app.state, "match_jobs", None)
    return await diagnosis_service.diagnose_with_cache(payload, match_jobs, diagnose_fn=diagnose)
