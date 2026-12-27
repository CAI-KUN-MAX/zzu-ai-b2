"""Evaluate Function Calling accuracy, first-pass param rate, and average rounds on 20 cases.

Usage (from repository root):
  .\\.venv\\Scripts\\python.exe backend/scripts/eval_tools.py
  .\\.venv\\Scripts\\python.exe backend/scripts/eval_tools.py --out backend/data/eval_v1.json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from tools import (  # noqa: E402
    DEFAULT_SYSTEM_PROMPT,
    TOOL_SCHEMAS,
    ToolContext,
    run_agent_loop,
)

DEFAULT_CASES_PATH = BACKEND_DIR / "tests" / "tool_cases.json"

# Baseline (v0) minimal tool descriptions without "何时使用 / 何时不要使用" guidance,
# used to measure before/after improvement when optimizing tool descriptions.
BASELINE_V0_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "parse_resume",
            "description": "解析简历文件或简历文本。",
            "parameters": TOOL_SCHEMAS[0]["function"]["parameters"],
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_jobs",
            "description": "搜索岗位。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "关键词"},
                    "city": {"type": "string", "description": "城市"},
                    "top_k": {"type": "integer", "description": "数量"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "diagnose_match",
            "description": "对简历和岗位进行匹配诊断。",
            "parameters": {
                "type": "object",
                "properties": {
                    "resume_text": {"type": "string", "description": "简历文本"},
                    "job_id": {"type": "string", "description": "岗位 ID"},
                },
                "required": ["resume_text", "job_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_job_detail",
            "description": "获取岗位详情。",
            "parameters": {
                "type": "object",
                "properties": {
                    "job_id": {"type": "string", "description": "岗位 ID"},
                },
                "required": ["job_id"],
            },
        },
    },
]

BASELINE_V0_SYSTEM_PROMPT = "你是求职助手，可以根据需要调用提供的工具来回答用户问题。"


def _evaluate_case_result(case: dict[str, Any], run_dict: dict[str, Any]) -> dict[str, Any]:
    category = case["category"]
    expected_tools: list[str] = case["expected_tools"]
    traces: list[dict[str, Any]] = run_dict["traces"]
    called_tools = [t["tool_name"] for t in traces]

    # 1. Tool selection accuracy
    if category == "should_not_call":
        tool_selection_ok = len(called_tools) == 0
    else:
        # All expected tools must appear in the call sequence (and order preserved for multi-step)
        idx = 0
        for name in called_tools:
            if idx < len(expected_tools) and name == expected_tools[idx]:
                idx += 1
        tool_selection_ok = idx == len(expected_tools)

    # 2. First-pass param validation rate (only meaningful when at least 1 tool was called)
    had_tool_call = len(traces) > 0
    first_call_param_ok: bool | None = None
    had_invalid_param = any(t.get("error_code") == "INVALID_PARAMS" for t in traces)
    self_corrected = False
    if had_tool_call:
        first_call_param_ok = traces[0].get("error_code") != "INVALID_PARAMS"
        if had_invalid_param and traces[-1].get("ok"):
            self_corrected = True

    # 3. Overall execution success
    expected_error_code: str | None = case.get("expected_error_code")
    require_arg_keys: dict[str, list[str]] = case.get("require_arg_keys") or {}
    forbid_arg_keys: dict[str, list[str]] = case.get("forbid_arg_keys") or {}

    arg_contract_ok = True
    arg_contract_issues: list[str] = []
    for tool_name, keys in require_arg_keys.items():
        matching_traces = [t for t in traces if t["tool_name"] == tool_name]
        if not matching_traces:
            arg_contract_ok = False
            arg_contract_issues.append(f"missing_tool({tool_name})")
        else:
            for key in keys:
                if not any(isinstance(t.get("arguments"), dict) and t["arguments"].get(key) for t in matching_traces):
                    arg_contract_ok = False
                    arg_contract_issues.append(f"missing_arg({tool_name}.{key})")
    for tool_name, keys in forbid_arg_keys.items():
        matching_traces = [t for t in traces if t["tool_name"] == tool_name]
        for key in keys:
            if any(isinstance(t.get("arguments"), dict) and t["arguments"].get(key) for t in matching_traces):
                arg_contract_ok = False
                arg_contract_issues.append(f"forbidden_arg({tool_name}.{key})")

    if category == "should_not_call":
        final_ok = tool_selection_ok and bool(run_dict.get("final_answer"))
    elif expected_error_code:
        matched_err = any(
            (not t.get("ok")) and t.get("error_code") == expected_error_code and t.get("retryable") is False
            for t in traces
        )
        final_ok = tool_selection_ok and matched_err and arg_contract_ok and bool(run_dict.get("final_answer"))
    else:
        final_ok = (
            tool_selection_ok
            and any(t.get("ok") for t in traces)
            and arg_contract_ok
            and bool(run_dict.get("final_answer"))
        )

    failure_reasons: list[str] = []
    if not tool_selection_ok:
        failure_reasons.append(f"tool_mismatch(expected={expected_tools}, actual={called_tools})")
    if had_tool_call and not first_call_param_ok:
        first_err = traces[0].get("error_message") or traces[0].get("error_code")
        failure_reasons.append(
            f"first_param_invalid({first_err}; self_corrected={self_corrected})"
        )
    if expected_error_code:
        if not any((not t.get("ok")) and t.get("error_code") == expected_error_code for t in traces):
            failure_reasons.append(f"missing_expected_error({expected_error_code})")
    elif category != "should_not_call" and had_tool_call and not any(t.get("ok") for t in traces):
        failure_reasons.append("all_tool_calls_failed")
    if arg_contract_issues:
        failure_reasons.extend(arg_contract_issues)

    return {
        "id": case["id"],
        "category": category,
        "expected_tools": expected_tools,
        "called_tools": called_tools,
        "rounds": run_dict["rounds"],
        "elapsed_ms": run_dict["total_elapsed_ms"],
        "tool_selection_ok": tool_selection_ok,
        "had_tool_call": had_tool_call,
        "first_call_param_ok": first_call_param_ok,
        "self_corrected": self_corrected,
        "final_ok": final_ok,
        "failure_reasons": failure_reasons,
        "traces": traces,
    }


async def run_evaluation(
    cases_path: Path,
    *,
    profile: str = "optimized",
    model: str | None = None,
    tool_timeout: float | None = None,
) -> dict[str, Any]:
    raw = json.loads(cases_path.read_text(encoding="utf-8"))
    cases: list[dict[str, Any]] = raw["cases"]

    schemas = BASELINE_V0_SCHEMAS if profile == "baseline" else TOOL_SCHEMAS
    sys_prompt = BASELINE_V0_SYSTEM_PROMPT if profile == "baseline" else DEFAULT_SYSTEM_PROMPT

    ctx = ToolContext()
    results: list[dict[str, Any]] = []
    started = time.monotonic()

    for idx, case in enumerate(cases, start=1):
        print(f"[{idx:02d}/{len(cases)}] Running {case['id']} ({case['category']})...", flush=True)
        try:
            run_res = await run_agent_loop(
                case["prompt"],
                ctx,
                model=model,
                system_prompt=sys_prompt,
                tool_schemas=schemas,
                tool_timeout=tool_timeout,
            )
            evaluated = _evaluate_case_result(case, run_res.to_dict())
        except Exception as exc:
            evaluated = {
                "id": case["id"],
                "category": case["category"],
                "expected_tools": case["expected_tools"],
                "called_tools": [],
                "rounds": 0,
                "elapsed_ms": 0,
                "tool_selection_ok": False,
                "had_tool_call": False,
                "first_call_param_ok": None,
                "self_corrected": False,
                "final_ok": False,
                "failure_reasons": [f"exception({type(exc).__name__}: {exc})"],
                "traces": [],
            }
        results.append(evaluated)
        status_tag = "PASS" if evaluated["tool_selection_ok"] and evaluated["final_ok"] else "FAIL"
        print(
            f"    -> {status_tag} | called={evaluated['called_tools']} | "
            f"rounds={evaluated['rounds']} | first_param_ok={evaluated['first_call_param_ok']} | "
            f"self_corrected={evaluated['self_corrected']} | {evaluated['elapsed_ms']}ms",
            flush=True,
        )

    total = len(results)
    sel_ok_count = sum(1 for r in results if r["tool_selection_ok"])
    called_cases = [r for r in results if r["had_tool_call"]]
    first_param_ok_count = sum(1 for r in called_cases if r["first_call_param_ok"])
    self_corrected_count = sum(1 for r in results if r["self_corrected"])
    avg_rounds_all = round(sum(r["rounds"] for r in results) / total, 2) if total else 0.0
    avg_rounds_called = (
        round(sum(r["rounds"] for r in called_cases) / len(called_cases), 2)
        if called_cases
        else 0.0
    )

    summary = {
        "profile": profile,
        "total_cases": total,
        "tool_selection_accuracy": round(sel_ok_count / total, 4) if total else 0.0,
        "tool_selection_passed": sel_ok_count,
        "first_pass_param_rate": round(first_param_ok_count / len(called_cases), 4) if called_cases else 0.0,
        "first_pass_param_passed": first_param_ok_count,
        "cases_with_tool_calls": len(called_cases),
        "self_corrected_cases": self_corrected_count,
        "avg_rounds_all": avg_rounds_all,
        "avg_rounds_when_called": avg_rounds_called,
        "total_elapsed_s": round(time.monotonic() - started, 1),
        "failures": [r for r in results if r["failure_reasons"]],
        "results": results,
    }
    return summary


async def _main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate Offer Function Calling tools on 20 cases")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES_PATH, help="Path to tool_cases.json")
    parser.add_argument(
        "--profile",
        choices=["baseline", "optimized"],
        default="optimized",
        help="Tool description profile: baseline (v0 minimal) vs optimized (with when-to-use/not-to-use)",
    )
    parser.add_argument("--model", type=str, default=None, help="Override model name")
    parser.add_argument("--out", type=Path, default=None, help="Optional JSON report output path")
    args = parser.parse_args()

    summary = await run_evaluation(args.cases, profile=args.profile, model=args.model)
    print("\n================ EVALUATION SUMMARY ================")
    print(f"Profile                 : {summary['profile']}")
    print(
        f"Tool Selection Accuracy : {summary['tool_selection_passed']}/{summary['total_cases']} "
        f"({summary['tool_selection_accuracy'] * 100:.1f}%)"
    )
    print(
        f"First-Pass Param Rate   : {summary['first_pass_param_passed']}/{summary['cases_with_tool_calls']} "
        f"({summary['first_pass_param_rate'] * 100:.1f}%)"
    )
    print(f"Self-Corrected Cases    : {summary['self_corrected_cases']}")
    print(
        f"Average Tool Rounds     : {summary['avg_rounds_all']} (all 20) / "
        f"{summary['avg_rounds_when_called']} (tool-calling cases)"
    )
    print(f"Total Elapsed           : {summary['total_elapsed_s']}s")
    if summary["failures"]:
        print("\n--- Failures / Param Retries ---")
        for item in summary["failures"]:
            print(f"  - {item['id']} ({item['category']}): {', '.join(item['failure_reasons'])}")

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nSaved JSON report to: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
