"""Offline incremental builder for persistent JD embedding index (Zhipu embedding-3).

Supports resumable batched computation and SHA-256 change detection so unchanged JDs
are never re-encoded. Writes backend/catalogue/job_embeddings.v1.{npz,meta.json}.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
from dotenv import load_dotenv
from openai import APIStatusError, APITimeoutError, AsyncOpenAI

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import job_embedding
from app.hybrid_index import DEFAULT_VECTOR_PREFIX, PersistentVectorIndex, jd_sha256

CATALOGUE_PATH = BACKEND_DIR / "catalogue" / "jobs.v1.json"


async def encode_batch(client: AsyncOpenAI, jobs: list[dict]) -> dict[str, np.ndarray]:
    groups = [job_embedding.chunks(job["jd_text"]) for job in jobs]
    flat = [chunk for group in groups for chunk in group]
    vectors: list[list[float]] = []
    for offset in range(0, len(flat), job_embedding.BATCH_SIZE):
        batch = flat[offset:offset + job_embedding.BATCH_SIZE]
        resp = await client.embeddings.create(
            model=job_embedding.MODEL,
            input=batch,
            dimensions=job_embedding.DIMENSIONS,
        )
        data = sorted(resp.data, key=lambda item: item.index)
        vectors.extend(item.embedding for item in data)
    result: dict[str, np.ndarray] = {}
    offset = 0
    for job, group in zip(jobs, groups):
        combined = job_embedding.combine(vectors[offset:offset + len(group)], [len(t) for t in group])
        result[job["job_id"]] = np.asarray(combined, dtype=np.float32)
        offset += len(group)
    return result


async def build(args: argparse.Namespace) -> dict:
    load_dotenv(BACKEND_DIR / ".env")
    api_key = os.getenv("ZHIPUAI_API_KEY", "").strip()
    if not api_key and args.fallback_llm_key:
        api_key = os.getenv("LLM_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("Missing ZHIPUAI_API_KEY (or pass --fallback-llm-key to reuse LLM_API_KEY)")

    catalogue = json.loads(args.catalogue.read_text(encoding="utf-8"))
    items = catalogue["items"]

    existing = PersistentVectorIndex.load(args.output)
    cached_vecs: dict[str, tuple[str, np.ndarray]] = {}
    if existing.available and existing.model == job_embedding.MODEL and existing.dimensions == job_embedding.DIMENSIONS:
        for idx, jid in enumerate(existing.job_ids):
            cached_vecs[jid] = (existing.hashes[idx], existing.matrix[idx])

    pending: list[dict] = []
    for job in items:
        h = jd_sha256(job["jd_text"])
        hit = cached_vecs.get(job["job_id"])
        if hit is None or hit[0] != h:
            pending.append(job)

    if args.limit is not None:
        pending = pending[:args.limit]

    encoded = 0
    stopped_reason = None
    started = time.monotonic()

    if pending:
        async with AsyncOpenAI(
            api_key=api_key,
            base_url=job_embedding.BASE_URL,
            timeout=job_embedding.TIMEOUT,
            max_retries=0,
        ) as client:
            for offset in range(0, len(pending), args.jobs_per_batch):
                batch = pending[offset:offset + args.jobs_per_batch]
                try:
                    batch_vecs = await encode_batch(client, batch)
                except (APIStatusError, APITimeoutError, TimeoutError, job_embedding.EmbeddingError) as exc:
                    stopped_reason = f"{type(exc).__name__}: {exc}"
                    break
                for job in batch:
                    cached_vecs[job["job_id"]] = (jd_sha256(job["jd_text"]), batch_vecs[job["job_id"]])
                encoded += len(batch)
                if args.sleep > 0:
                    await asyncio.sleep(args.sleep)

    # Persist all currently valid vectors in catalogue order
    out_ids: list[str] = []
    out_hashes: list[str] = []
    out_rows: list[np.ndarray] = []
    for job in items:
        h = jd_sha256(job["jd_text"])
        hit = cached_vecs.get(job["job_id"])
        if hit is not None and hit[0] == h:
            out_ids.append(job["job_id"])
            out_hashes.append(h)
            out_rows.append(hit[1])

    if out_rows:
        matrix = np.vstack(out_rows).astype(np.float32)
        index = PersistentVectorIndex(
            model=job_embedding.MODEL,
            dimensions=job_embedding.DIMENSIONS,
            job_ids=out_ids,
            hashes=out_hashes,
            matrix=matrix,
        )
        index.save(args.output)

    return {
        "catalogue_total": len(items),
        "indexed_total": len(out_ids),
        "newly_encoded": encoded,
        "remaining": len(items) - len(out_ids),
        "elapsed_sec": round(time.monotonic() - started, 2),
        "stopped_reason": stopped_reason,
        "output_prefix": str(args.output),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalogue", type=Path, default=CATALOGUE_PATH)
    parser.add_argument("--output", type=Path, default=DEFAULT_VECTOR_PREFIX)
    parser.add_argument("--jobs-per-batch", type=int, default=20)
    parser.add_argument("--limit", type=int, default=None, help="Max pending jobs to encode in this run")
    parser.add_argument("--sleep", type=float, default=0.1, help="Delay between batches in seconds")
    parser.add_argument("--fallback-llm-key", action="store_true", help="Fallback to LLM_API_KEY if ZHIPUAI_API_KEY is unset")
    args = parser.parse_args()
    print(json.dumps(asyncio.run(build(args)), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
