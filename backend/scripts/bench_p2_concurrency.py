"""Empirical concurrency sweep for llm_gate (3, 5, 8) on cold cache.

Runs the exact same 8 jobs (1 fixed resume x 8 jobs) across concurrency=3, 5, 8
with cold cache and a strict per-batch budget, logging exact HTTP status / rate-limit
(429) / timeout counts and wall-clock time.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
from fastapi import HTTPException

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

load_dotenv(BACKEND_DIR / ".env")
os.environ["MOCK_MODE"] = "false"

from app.routers import diagnose as diag_mod
from app.schemas import DiagnoseRequest
from scripts.bench_p2_speed import FIXED_RESUMES


async def run_batch(resume_text: str, jobs: list[dict], concurrency: int) -> dict:
    gate = asyncio.Semaphore(concurrency)
    t_batch = time.monotonic()
    error_categories: list[str] = []

    class DiagLogWatcher(logging.Handler):
        def emit(self, record):
            msg = record.getMessage()
            if "category=" in msg and "category=success" not in msg:
                error_categories.append(msg)

    watcher = DiagLogWatcher()
    diag_logger = logging.getLogger("app.routers.diagnose")
    diag_logger.addHandler(watcher)

    async def one(job: dict) -> dict:
        t0 = time.monotonic()
        wait_ms = 0
        try:
            async with gate:
                wait_ms = int((time.monotonic() - t0) * 1000)
                t_call = time.monotonic()
                report = await diag_mod.diagnose(DiagnoseRequest(resume_text=resume_text, jd_text=job["jd_text"]))
                call_ms = int((time.monotonic() - t_call) * 1000)
                return {
                    "job_id": job["job_id"],
                    "title": job["title"],
                    "ok": True,
                    "error_type": None,
                    "wait_ms": wait_ms,
                    "call_ms": call_ms,
                    "total_ms": int((time.monotonic() - t0) * 1000),
                    "score": report.overall_score,
                }
        except HTTPException as exc:
            return {
                "job_id": job["job_id"],
                "title": job["title"],
                "ok": False,
                "error_type": f"http_{exc.status_code}",
                "wait_ms": wait_ms,
                "call_ms": max(0, int((time.monotonic() - t0) * 1000) - wait_ms),
                "total_ms": int((time.monotonic() - t0) * 1000),
                "score": None,
            }
        except Exception as exc:
            return {
                "job_id": job["job_id"],
                "title": job["title"],
                "ok": False,
                "error_type": type(exc).__name__,
                "wait_ms": wait_ms,
                "call_ms": max(0, int((time.monotonic() - t0) * 1000) - wait_ms),
                "total_ms": int((time.monotonic() - t0) * 1000),
                "score": None,
            }

    try:
        items = await asyncio.gather(*(one(j) for j in jobs))
    finally:
        diag_logger.removeHandler(watcher)

    wall_ms = int((time.monotonic() - t_batch) * 1000)
    ok_count = sum(1 for i in items if i["ok"])
    fail_count = len(items) - ok_count
    rate_limit_count = sum(1 for m in error_categories if "RateLimitError" in m or "429" in m)
    timeout_count = sum(1 for i in items if i["error_type"] == "http_504")
    return {
        "concurrency": concurrency,
        "wall_ms": wall_ms,
        "total": len(items),
        "succeeded": ok_count,
        "failed": fail_count,
        "failure_rate": round(fail_count / max(1, len(items)), 4),
        "rate_limited": rate_limit_count,
        "timeouts": timeout_count,
        "error_logs": error_categories,
        "items": items,
    }


async def main():
    baseline = json.loads((BACKEND_DIR / "eval" / "p2_baseline.json").read_text(encoding="utf-8"))
    catalogue = {
        j["job_id"]: j
        for j in json.loads((BACKEND_DIR / "catalogue" / "jobs.v1.json").read_text(encoding="utf-8"))["items"]
    }
    resume_by_id = {r["id"]: r for r in FIXED_RESUMES}

    # Use bench_java_backend's 8 recalled jobs (clean, representative) for 3/5/8 sweep
    run_spec = baseline["runs"][1]
    rid = run_spec["resume_id"]
    rtext = resume_by_id[rid]["text"]
    jobs = [catalogue[it["job_id"]] for it in run_spec["items"][:8]]

    summary = {"resume_id": rid, "jobs_per_level": len(jobs), "levels": []}
    for conc in (3, 5, 8):
        print(f"[concurrency={conc}] Running {rid} x {len(jobs)} jobs...", flush=True)
        res = await run_batch(rtext, jobs, conc)
        summary["levels"].append(res)
        print(
            f"  -> wall={res['wall_ms']/1000:.2f}s ok={res['succeeded']}/{res['total']} "
            f"fail={res['failed']} ({res['failure_rate']:.1%}) 429={res['rate_limited']} timeout={res['timeouts']}",
            flush=True,
        )
        if res["error_logs"]:
            for log in res["error_logs"][:5]:
                print(f"     log: {log}", flush=True)
        await asyncio.sleep(2)

    out_path = BACKEND_DIR / "eval" / "p2_concurrency.json"
    out_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved concurrency sweep to {out_path}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
