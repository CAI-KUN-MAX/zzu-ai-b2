"""Multi-turn Function Calling Agent loop with trace logging, timeouts, and self-correction."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from dotenv import load_dotenv
from openai import AsyncOpenAI

from tools.handlers import DEFAULT_TOOL_TIMEOUT, ToolContext, execute_tool
from tools.schemas import TOOL_SCHEMAS

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

logger = logging.getLogger("offer.tools.agent")

DEFAULT_BASE_URL = "https://open.bigmodel.cn/api/paas/v4/"
DEFAULT_MODEL = os.getenv("DIAGNOSE_MODEL", "glm-4-flash").strip() or "glm-4-flash"
MAX_TOOL_ROUNDS = 5

DEFAULT_SYSTEM_PROMPT = (
    "你是 Offer 求职助手，负责帮助求职者解析简历、检索岗位、查看岗位详情并进行简历-岗位匹配诊断。\n"
    "请严格遵守以下规则：\n"
    "1. 仅在确实需要查询岗位库、解析简历或执行匹配诊断时调用工具；闲聊、求职概念问答或通用建议直接回答，不要调用工具。\n"
    "2. 调用 search_jobs 时 city 传完整中文城市名，top_k 在 1 到 30 之间；diagnose_match 与 get_job_detail 必须使用真实 job_id，不要编造。\n"
    "3. 调用 diagnose_match 时，若上下文已有 resume_id（由 parse_resume 返回或用户直接提供），务必优先传 resume_id，切勿在参数中复述简历全文；若返回 RESUME_NOT_FOUND，有简历文本时先调用 parse_resume 获取新的 resume_id，无简历文本时提示用户先提供简历再解析。\n"
    "4. 多步任务务必执行完整：例如用户要求诊断但没给 job_id 时，先调 search_jobs 获取最匹配的 job_id，再在下一轮立即调 diagnose_match 完成诊断。\n"
    "5. 如果工具返回 ok=false 且 retryable=true，请根据 message 提示修正参数后立即重新调用工具，不要直接把参数错误丢给用户。\n"
    "6. 最终回答要清晰、客观、基于工具返回的真实数据。"
)


@dataclass
class AgentTraceStep:
    round: int
    tool_call_id: str
    tool_name: str
    arguments: Any
    args_hash: str
    elapsed_ms: int
    ok: bool
    error_code: str | None = None
    retryable: bool | None = None
    error_message: str | None = None
    cache_hit: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AgentRunResult:
    user_input: str
    final_answer: str
    rounds: int
    traces: list[AgentTraceStep] = field(default_factory=list)
    total_elapsed_ms: int = 0
    model: str = DEFAULT_MODEL
    stopped_by_max_rounds: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "user_input": self.user_input,
            "final_answer": self.final_answer,
            "rounds": self.rounds,
            "total_elapsed_ms": self.total_elapsed_ms,
            "model": self.model,
            "stopped_by_max_rounds": self.stopped_by_max_rounds,
            "traces": [t.to_dict() for t in self.traces],
        }


def _hash_args(raw_arguments: Any) -> str:
    if isinstance(raw_arguments, str):
        canonical = raw_arguments
    else:
        canonical = json.dumps(raw_arguments, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]


def _safe_parse_args(raw_arguments: Any) -> Any:
    if isinstance(raw_arguments, str):
        try:
            return json.loads(raw_arguments)
        except json.JSONDecodeError:
            return raw_arguments
    return raw_arguments


def _normalize_tool_call(tc: Any) -> tuple[str, str, str]:
    """Support both OpenAI SDK ChatCompletionMessageToolCall objects and plain dicts."""
    if isinstance(tc, dict):
        tc_id = str(tc.get("id") or "")
        fn = tc.get("function") or {}
        return tc_id, str(fn.get("name") or ""), str(fn.get("arguments") or "{}")
    return str(tc.id), str(tc.function.name), str(tc.function.arguments or "{}")


def _assistant_message_dict(message: Any) -> dict[str, Any]:
    tool_calls = getattr(message, "tool_calls", None)
    if isinstance(message, dict):
        return message
    payload: dict[str, Any] = {
        "role": "assistant",
        "content": getattr(message, "content", None) or "",
    }
    if tool_calls:
        payload["tool_calls"] = [
            {
                "id": tc.id,
                "type": getattr(tc, "type", "function") or "function",
                "function": {
                    "name": tc.function.name,
                    "arguments": tc.function.arguments or "{}",
                },
            }
            for tc in tool_calls
        ]
    return payload


async def run_agent_loop(
    user_input: str,
    ctx: ToolContext,
    *,
    client: Any | None = None,
    model: str | None = None,
    system_prompt: str = DEFAULT_SYSTEM_PROMPT,
    tool_schemas: list[dict[str, Any]] | None = None,
    max_rounds: int = MAX_TOOL_ROUNDS,
    tool_timeout: float | None = None,
    llm_timeout: float = 60.0,
    temperature: float = 0.1,
    on_trace: Callable[[AgentTraceStep], None] | None = None,
) -> AgentRunResult:
    """Run natural-language input through model tool_calls -> validate -> execute -> tool role feedback."""
    selected_model = (model or os.getenv("DIAGNOSE_MODEL") or DEFAULT_MODEL).strip() or DEFAULT_MODEL
    schemas = tool_schemas if tool_schemas is not None else TOOL_SCHEMAS
    started_all = time.monotonic()

    owns_client = client is None
    if owns_client:
        api_key = os.getenv("LLM_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("环境变量 LLM_API_KEY 未配置，无法调用大模型")
        base_url = os.getenv("LLM_BASE_URL", DEFAULT_BASE_URL).strip() or DEFAULT_BASE_URL
        client = AsyncOpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=llm_timeout,
            max_retries=1,
        )

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_input},
    ]
    traces: list[AgentTraceStep] = []
    tool_rounds_used = 0
    final_answer = ""
    stopped_by_max_rounds = False

    try:
        for step_idx in range(1, max_rounds + 1):
            response = await client.chat.completions.create(
                model=selected_model,
                messages=messages,
                tools=schemas,
                tool_choice="auto",
                temperature=temperature,
            )
            choice = response.choices[0]
            msg = choice.message
            tool_calls = getattr(msg, "tool_calls", None) if not isinstance(msg, dict) else msg.get("tool_calls")

            if not tool_calls:
                content = getattr(msg, "content", None) if not isinstance(msg, dict) else msg.get("content")
                final_answer = (content or "").strip()
                break

            tool_rounds_used += 1
            messages.append(_assistant_message_dict(msg))

            for tc in tool_calls:
                tc_id, tool_name, raw_args = _normalize_tool_call(tc)
                call_start = time.monotonic()
                result = await execute_tool(
                    tool_name,
                    raw_args,
                    ctx,
                    timeout_seconds=tool_timeout,
                )
                elapsed_ms = int((time.monotonic() - call_start) * 1000)

                res_data = result.get("data") if result.get("ok") else None
                cache_hit = (
                    res_data.get("cache_hit")
                    if isinstance(res_data, dict) and "cache_hit" in res_data
                    else None
                )
                trace = AgentTraceStep(
                    round=step_idx,
                    tool_call_id=tc_id,
                    tool_name=tool_name,
                    arguments=_safe_parse_args(raw_args),
                    args_hash=_hash_args(raw_args),
                    elapsed_ms=elapsed_ms,
                    ok=bool(result.get("ok")),
                    error_code=None if result.get("ok") else result.get("error_code"),
                    retryable=None if result.get("ok") else result.get("retryable"),
                    error_message=None if result.get("ok") else result.get("message"),
                    cache_hit=cache_hit,
                )
                traces.append(trace)
                logger.info(
                    "tool_trace round=%s tool=%s args_hash=%s elapsed_ms=%s ok=%s error_code=%s",
                    trace.round,
                    trace.tool_name,
                    trace.args_hash,
                    trace.elapsed_ms,
                    trace.ok,
                    trace.error_code,
                )
                if on_trace is not None:
                    on_trace(trace)

                messages.append({
                    "role": "tool",
                    "tool_call_id": tc_id,
                    "content": json.dumps(result, ensure_ascii=False),
                })
        else:
            # 达到最大工具调用轮数上限，做一次不带 tools 的最终收尾回答
            stopped_by_max_rounds = True
            messages.append({
                "role": "user",
                "content": "已达到工具调用轮数上限，请直接基于以上已有工具结果给出完整、客观的最终回答。",
            })
            final_resp = await client.chat.completions.create(
                model=selected_model,
                messages=messages,
                temperature=temperature,
            )
            final_msg = final_resp.choices[0].message
            content = getattr(final_msg, "content", None) if not isinstance(final_msg, dict) else final_msg.get("content")
            final_answer = (content or "").strip()
    finally:
        if owns_client and hasattr(client, "close"):
            await client.close()

    return AgentRunResult(
        user_input=user_input,
        final_answer=final_answer,
        rounds=tool_rounds_used,
        traces=traces,
        total_elapsed_ms=int((time.monotonic() - started_all) * 1000),
        model=selected_model,
        stopped_by_max_rounds=stopped_by_max_rounds,
    )
