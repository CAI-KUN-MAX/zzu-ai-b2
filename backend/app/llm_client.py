"""Shared OpenAI-compatible client pool, JSON fence stripping, and usage logging."""
import asyncio
import os
from contextlib import asynccontextmanager

from openai import APIConnectionError, APIStatusError, AsyncOpenAI

BASE_URL = "https://open.bigmodel.cn/api/paas/v4/"

# Pool AsyncOpenAI instances by (event_loop_id, api_key, base_url, timeout).
# Keying on loop id ensures separate event loops (e.g., unittest runs) never
# touch a client bound to a closed loop, while concurrent coroutines on the
# same loop safely share the underlying httpx.AsyncClient connection pool.
_POOLED_CLIENTS: dict[tuple[int, str, str, float], AsyncOpenAI] = {}


async def generate_completion(client, *, retry_transient, **kwargs):
    """One transport retry inside the caller's total deadline. Never retry a repair."""
    try:
        return await client.chat.completions.create(**kwargs)
    except (APIConnectionError, APIStatusError) as exc:
        if not retry_transient or getattr(exc, "status_code", None) not in {None, 502, 503, 504}:
            raise
    await asyncio.sleep(0.25)
    return await client.chat.completions.create(**kwargs)


def get_api_key(env_var: str = "LLM_API_KEY") -> str:
    return os.getenv(env_var, "").strip()


def strip_markdown_json(text: str) -> str:
    stripped = text.strip()
    lines = stripped.splitlines()
    if len(lines) >= 2 and lines[0].lower() in {"```json", "```"} and lines[-1] == "```":
        return "\n".join(lines[1:-1])
    return stripped


def log_llm_usage(logger, prefix: str, *, request_id: str, model: str, elapsed_ms: int, usage, attempt: int | None = None):
    prompt_tokens = getattr(usage, "prompt_tokens", None)
    completion_tokens = getattr(usage, "completion_tokens", None)
    total_tokens = getattr(usage, "total_tokens", None)
    if attempt is not None:
        logger.info(
            "%s request_id=%s category=success model=%s attempt=%s elapsed_ms=%s prompt_tokens=%s completion_tokens=%s total_tokens=%s",
            prefix, request_id, model, attempt, elapsed_ms, prompt_tokens, completion_tokens, total_tokens,
        )
    else:
        logger.info(
            "%s request_id=%s category=success model=%s elapsed_ms=%s prompt_tokens=%s completion_tokens=%s total_tokens=%s",
            prefix, request_id, model, elapsed_ms, prompt_tokens, completion_tokens, total_tokens,
        )


@asynccontextmanager
async def use_client(
    api_key: str,
    *,
    timeout: float,
    base_url: str = BASE_URL,
    client_cls=None,
):
    # Preserve monkeypatched AsyncOpenAI factories in tests without touching test code.
    if client_cls is not None and client_cls is not AsyncOpenAI:
        async with client_cls(api_key=api_key, base_url=base_url, timeout=timeout, max_retries=0) as client:
            yield client
        return

    loop_id = id(asyncio.get_running_loop())
    key = (loop_id, api_key, base_url, float(timeout))
    client = _POOLED_CLIENTS.get(key)
    if client is None:
        client = AsyncOpenAI(api_key=api_key, base_url=base_url, timeout=timeout, max_retries=0)
        _POOLED_CLIENTS[key] = client
    yield client


async def close_clients():
    clients = list(_POOLED_CLIENTS.values())
    _POOLED_CLIENTS.clear()
    for client in clients:
        try:
            await client.close()
        except Exception:
            pass
