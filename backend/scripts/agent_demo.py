"""Interactive/CLI demo for Offer Function Calling Agent loop.

Usage (from repository root):
  .\\.venv\\Scripts\\python.exe backend/scripts/agent_demo.py
  .\\.venv\\Scripts\\python.exe backend/scripts/agent_demo.py --prompt "帮我找杭州的 AI 应用开发岗位"
  .\\.venv\\Scripts\\python.exe backend/scripts/agent_demo.py --resume-file path/to/resume.pdf
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from tools import (  # noqa: E402
    DEFAULT_TOOL_TIMEOUT,
    MAX_TOOL_ROUNDS,
    AgentTraceStep,
    ToolContext,
    execute_tool,
    run_agent_loop,
)

DEFAULT_DEMO_RESUME = (
    "张明，计算机科学与技术本科，2027 届应届生。\n"
    "求职意向：AI 应用开发工程师 / 大模型应用开发。\n"
    "技能：熟练使用 Python、FastAPI、SQLite、React、TypeScript；熟悉 OpenAI SDK Function Calling、"
    "RAG 检索增强生成、BM25 与向量混合召回、Prompt Engineering。\n"
    "项目经历：\n"
    "1. 智能求职匹配助手（独立开发）：基于 FastAPI + React 构建，实现 PDF/DOCX 简历解析与 RapidOCR 兜底、"
    "BM25 + embedding-3 向量混合召回、结构化 JSON 诊断报告和 SHA-256 缓存限流。\n"
    "2. 企业知识库问答系统（课程项目）：使用 Python 搭建文档切分与检索链路，设计评测集验证召回准确率。\n"
)

DEFAULT_DEMO_PROMPT = (
    "帮我看看下面这份简历适合投杭州哪些 AI 应用岗，先帮我搜 3 个最相关的杭州岗位，"
    "再挑其中最匹配的一个岗位做深度匹配诊断并给出改进建议。\n\n"
    "简历内容：\n"
    + DEFAULT_DEMO_RESUME
)


def _print_trace(step: AgentTraceStep) -> None:
    status = "OK" if step.ok else f"ERR({step.error_code}, retryable={step.retryable})"
    cache_suffix = f" cache_hit={step.cache_hit}" if step.cache_hit is not None else ""
    args_str = json.dumps(step.arguments, ensure_ascii=False)
    if len(args_str) > 200:
        args_str = args_str[:200] + "...(truncated)"
    print(
        f"[TRACE round={step.round}] tool={step.tool_name} "
        f"args_hash={step.args_hash} elapsed_ms={step.elapsed_ms}{cache_suffix} status={status}\n"
        f"  args: {args_str}"
    )
    if step.error_message:
        print(f"  error: {step.error_message}")


async def _main() -> int:
    parser = argparse.ArgumentParser(description="Offer Function Calling Agent Demo")
    parser.add_argument("--prompt", type=str, default=None, help="自然语言用户输入")
    parser.add_argument("--resume-file", type=str, default=None, help="可选，本地简历文件路径（PDF/DOCX/PNG/JPG）")
    parser.add_argument("--model", type=str, default=None, help="覆盖默认模型（默认 glm-4-flash）")
    parser.add_argument("--max-rounds", type=int, default=MAX_TOOL_ROUNDS, help="最大工具调用轮数（默认 5）")
    parser.add_argument(
        "--tool-timeout",
        type=float,
        default=None,
        help="可选，覆盖单工具超时秒数（默认按分级超时：diagnose_match 90s，其余 30s）",
    )
    parser.add_argument("--json-out", type=str, default=None, help="可选，将完整 trace 与结果写入 JSON 文件")
    parser.add_argument(
        "--legacy-text",
        action="store_true",
        help="可选，默认演示不预注册 resume_id，按旧纯文本路径运行",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    ctx = ToolContext()
    if args.prompt:
        user_input = args.prompt
    elif args.resume_file:
        user_input = (
            f"请先帮我解析本地简历文件 {args.resume_file}，"
            "然后帮我找杭州适合的 AI 应用或后端岗位，并挑最合适的一个岗位做匹配诊断。"
        )
    elif args.legacy_text:
        user_input = DEFAULT_DEMO_PROMPT
    else:
        parsed = await execute_tool("parse_resume", {"resume_text": DEFAULT_DEMO_RESUME}, ctx)
        resume_id = parsed["data"]["resume_id"]
        user_input = (
            "帮我看看下面这份简历适合投杭州哪些 AI 应用岗，先帮我搜 3 个最相关的杭州岗位，"
            "再挑其中最匹配的一个岗位做深度匹配诊断并给出改进建议。\n\n"
            f"已解析简历 ID：{resume_id}\n"
            "简历内容：\n"
            + DEFAULT_DEMO_RESUME
        )

    print("=== User Input ===")
    print(user_input)
    print("\n=== Tool Execution Trace ===")
    result = await run_agent_loop(
        user_input,
        ctx,
        model=args.model,
        max_rounds=args.max_rounds,
        tool_timeout=args.tool_timeout,
        on_trace=_print_trace,
    )
    print("\n=== Final Answer ===")
    print(result.final_answer)
    print(
        f"\n=== Summary ===\n"
        f"model={result.model} tool_rounds={result.rounds} "
        f"tool_calls={len(result.traces)} total_elapsed_ms={result.total_elapsed_ms} "
        f"stopped_by_max_rounds={result.stopped_by_max_rounds}"
    )

    if args.json_out:
        out_path = Path(args.json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(result.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Trace written to: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
