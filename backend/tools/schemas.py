"""Pydantic input models, unified tool response envelope, and OpenAI-compatible JSON Schemas."""
from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ErrorCode = Literal["PARSE_FAILED", "EMPTY_RESULT", "INVALID_PARAMS", "TIMEOUT", "RESUME_NOT_FOUND"]

# 常见城市单字简称与拼音缩写 -> 标准中文城市名（服务端确定性归一化）
CITY_ALIAS_MAP: dict[str, str] = {
    "京": "北京",
    "沪": "上海",
    "津": "天津",
    "渝": "重庆",
    "穗": "广州",
    "深": "深圳",
    "杭": "杭州",
    "宁": "南京",
    "蓉": "成都",
    "汉": "武汉",
    "苏": "苏州",
    "厦": "厦门",
    "镐": "西安",
    "bj": "北京",
    "sh": "上海",
    "gz": "广州",
    "sz": "深圳",
    "hz": "杭州",
    "cd": "成都",
    "nj": "南京",
    "wh": "武汉",
    "xa": "西安",
    "tj": "天津",
    "cq": "重庆",
    "xm": "厦门",
}


def normalize_city_alias(city: str) -> str:
    cleaned = city.strip()
    mapped = CITY_ALIAS_MAP.get(cleaned.lower())
    return mapped if mapped is not None else cleaned


def ok_result(data: Any) -> dict[str, Any]:
    return {"ok": True, "data": data}


def error_result(
    error_code: ErrorCode,
    message: str,
    *,
    retryable: bool,
) -> dict[str, Any]:
    return {
        "ok": False,
        "error_code": error_code,
        "message": message,
        "retryable": retryable,
    }


class ParseResumeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_id: str | None = Field(
        default=None,
        description="已上传简历的 resume_id 或本地 PDF/DOCX/图片文件路径",
    )
    resume_text: str | None = Field(
        default=None,
        description="用户直接提供的纯文本简历内容",
    )

    @field_validator("file_id", "resume_text", mode="before")
    @classmethod
    def _strip_optional_str(cls, value: Any) -> Any:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("必须为字符串")
        stripped = value.strip()
        return stripped or None

    @model_validator(mode="after")
    def _require_one_input(self) -> "ParseResumeInput":
        if not self.file_id and not self.resume_text:
            raise ValueError("file_id 和 resume_text 至少提供一项且不能为空")
        return self


class SearchJobsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(
        ...,
        min_length=2,
        max_length=500,
        description="岗位搜索关键词或求职方向，如 'AI 应用开发 智能体 Python'",
    )
    city: str | None = Field(
        default=None,
        description="可选，city 传完整中文城市名（如 '杭州'、'北京'、'上海'、'深圳'）",
    )
    top_k: int = Field(
        default=10,
        ge=1,
        le=30,
        description="返回岗位数量，默认 10，范围 1 到 30",
    )

    @field_validator("query", mode="before")
    @classmethod
    def _clean_query(cls, value: Any) -> Any:
        if not isinstance(value, str):
            raise ValueError("query 必须为字符串")
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("query 至少需要 2 个有效字符")
        return cleaned

    @field_validator("city", mode="before")
    @classmethod
    def _validate_city(cls, value: Any) -> Any:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("city 必须为字符串")
        cleaned = value.strip()
        if not cleaned:
            return None
        return normalize_city_alias(cleaned)


class DiagnoseMatchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resume_id: str | None = Field(
        default=None,
        max_length=128,
        description="优先传入由 parse_resume 返回或系统已上传的 resume_id，避免复述简历全文",
    )
    resume_text: str | None = Field(
        default=None,
        max_length=18000,
        description="可选，仅在没有 resume_id 时传入候选人简历纯文本（不少于 30 字）；与 resume_id 同传时以 resume_id 为准",
    )
    job_id: str = Field(
        ...,
        min_length=1,
        max_length=128,
        description="目标岗位的 job_id（需来自岗位库或 search_jobs 返回结果）",
    )

    @field_validator("resume_id", "resume_text", mode="before")
    @classmethod
    def _strip_optional_str(cls, value: Any) -> Any:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("必须为字符串")
        stripped = value.strip()
        return stripped or None

    @field_validator("job_id", mode="before")
    @classmethod
    def _clean_job_id(cls, value: Any) -> Any:
        if not isinstance(value, str):
            raise ValueError("job_id 必须为非空字符串")
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("job_id 不能为空，请先调用 search_jobs 获取具体岗位的 job_id")
        return cleaned

    @model_validator(mode="after")
    def _validate_resume_source(self) -> "DiagnoseMatchInput":
        if not self.resume_id and not self.resume_text:
            raise ValueError("resume_id 和 resume_text 至少提供一项且不能为空")
        if not self.resume_id and self.resume_text is not None and len(self.resume_text) < 30:
            raise ValueError("resume_text 至少需要 30 个字才能进行匹配诊断")
        return self


class GetJobDetailInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str = Field(
        ...,
        min_length=1,
        max_length=128,
        description="岗位唯一标识 job_id",
    )

    @field_validator("job_id", mode="before")
    @classmethod
    def _clean_job_id(cls, value: Any) -> Any:
        if not isinstance(value, str):
            raise ValueError("job_id 必须为非空字符串")
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("job_id 不能为空")
        return cleaned


# OpenAI-compatible Function Calling tool definitions (v1 baseline; iterable based on eval)
TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "parse_resume",
            "description": (
                "解析并清洗简历内容，校验其是否为有效简历，提取纯文本、字数、解析来源并生成/返回可复用的 resume_id。"
                "【何时使用】当用户提供了简历 file_id（系统简历ID或本地文件路径）需要读取文本，或用户明确要求解析/检查一份简历内容是否合规有效、需要获取 resume_id 供后续诊断使用时调用。"
                "【何时不要使用】用户只是普通聊天、咨询求职通用概念、或仅查询岗位而没有提供简历时不要调用；"
                "如果上下文中已经拿到了有效的 resume_id，无需重复调用。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "file_id": {
                        "type": "string",
                        "description": "已上传简历的 resume_id 或本地 PDF/DOCX/图片文件路径（与 resume_text 二选一）。",
                    },
                    "resume_text": {
                        "type": "string",
                        "description": "用户直接粘贴的纯文本简历内容（与 file_id 二选一）。",
                    },
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_jobs",
            "description": (
                "按关键词、技术栈或求职方向检索岗位库（BM25 文本召回，开启向量开关时融合语义向量召回），支持按城市筛选并返回岗位摘要列表与 job_id。"
                "【何时使用】当用户想找岗位、问某城市有哪些相关岗位、根据技能或简历方向推荐岗位，或尚未知道具体 job_id 需要先检索时使用。"
                "【何时不要使用】用户已经给出了明确的 job_id 只需要看该岗位详情时（应调用 get_job_detail）；"
                "用户只是问概念性问题（如什么是 RAG、Function Calling 原理、简历怎么写、面试技巧）或闲聊时不要调用。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "岗位搜索关键词、岗位名称或核心技能词（如 'AI 应用开发 Python 智能体'），至少 2 个字。",
                    },
                    "city": {
                        "type": "string",
                        "description": "可选，city 传完整中文城市名。",
                    },
                    "top_k": {
                        "type": "integer",
                        "description": "返回的岗位数量，默认 10，最小 1，最大 30。",
                        "default": 10,
                        "minimum": 1,
                        "maximum": 30,
                    },
                },
                "required": ["query"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "diagnose_match",
            "description": (
                "使用大模型对一份简历（优先传 resume_id，也可传 resume_text）和指定 job_id 的岗位 JD 进行深度结构化匹配诊断，输出四维评分、综合分数、亮点证据、能力缺口和简历改写建议。"
                "【何时使用】当拥有 resume_id 或完整简历文本（>=30字）且有明确 job_id，用户要求评估匹配度、分析差距/短板或给出针对性改写建议时使用。"
                "若上下文中已有 resume_id（如 parse_resume 返回或用户提供），务必优先传 resume_id、不要在参数中复述简历全文，以大幅缩短生成耗时。"
                "如果用户要求诊断但未给 job_id，应先调用 search_jobs 查出最匹配的真实 job_id，再在下一轮紧接着调用本工具完成诊断，不要只查岗就结束。"
                "【何时不要使用】还没有具体 job_id 时不要凭空编造 job_id；"
                "如果用户没有提供简历内容或 resume_id，或只是想看岗位 JD 详情，不要调用本工具。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "resume_id": {
                        "type": "string",
                        "description": "优先传入！由 parse_resume 返回或已上传的简历 resume_id。传此参数时无需再传 resume_text，不要复述简历全文。",
                    },
                    "resume_text": {
                        "type": "string",
                        "description": "可选，仅在没有 resume_id 时传入候选人完整简历纯文本（不少于 30 字）；与 resume_id 同传时以 resume_id 为准。",
                    },
                    "job_id": {
                        "type": "string",
                        "description": "目标岗位的真实 job_id（由用户提供或通过 search_jobs 查得）。",
                    },
                },
                "required": ["job_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_job_detail",
            "description": (
                "根据 job_id 查询单个岗位的完整详情，包括公司、岗位名称、完整 JD 文本、工作城市、薪资、学历要求、发布日期和投递链接。"
                "【何时使用】当用户提供了具体 job_id 想查看完整岗位要求/JD，或在 search_jobs 后需要查看某个候选岗位的完整详情时使用。"
                "【何时不要使用】用户只说了岗位名称或城市而没有 job_id 时（应先调用 search_jobs）；"
                "用户需要做简历与岗位的匹配度诊断时（应调用 diagnose_match）；普通问答与闲聊不要调用。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "job_id": {
                        "type": "string",
                        "description": "岗位唯一标识 job_id。",
                    },
                },
                "required": ["job_id"],
                "additionalProperties": False,
            },
        },
    },
]
