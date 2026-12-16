"""Offline P2 targeted generic-long-JD suppression ablation on top of P1 + P3 (1.5, 1.0, 1.0).

Applies multiplicative penalty ONLY to RRF fused scores of jobs matching BOTH:
  1. Generic title (no INTENT_DIRECTIONS hit + matches GENERIC_TITLE_PATTERN)
  2. len(jd_text) > min_jd_len

Does NOT modify BM25 parameters, JD index, or production defaults.
Metrics use rule-based pre-labeling (+ 6 human spot-check overrides) for internal reference ONLY.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

load_dotenv(BACKEND_DIR / ".env")
if not os.getenv("ZHIPUAI_API_KEY") and os.getenv("LLM_API_KEY"):
    os.environ["ZHIPUAI_API_KEY"] = os.environ["LLM_API_KEY"]

from app import job_embedding
from app.hybrid_index import rrf_fuse
from app.ingestion import Store
from app.job_matching import base_scores, is_generic_long_jd
from app.job_repository import JobRepository
from scripts.generate_p3_eval import SYNTHETIC_RESUMES, pre_label_pair
from scripts.run_p3_ablation import load_baseline

RRF_WEIGHTS = (1.5, 1.0, 1.0)
THRESHOLDS = (2000, 2500, 3000)
FACTORS = (0.9, 0.8, 0.7)


async def main() -> None:
    label_map, baseline_p5, baseline_top5 = load_baseline()
    p1p3_report = json.loads((BACKEND_DIR / "eval" / "p3_ablation_report.json").read_text(encoding="utf-8"))
    p1p3_entry = next(g for g in p1p3_report["grid_results"] if g["weights_key"] == "(1.5,1.0,1.0)")
    p1p3_p5 = {rid: v["strong_top5"] for rid, v in p1p3_entry["per_resume"].items()}

    with tempfile.TemporaryDirectory(prefix="p2_ablation_") as tmp:
        store = Store(Path(tmp))
        store.initialize()
        repo = JobRepository(store)

    candidates = repo.recommendation_candidates(category=None, city=None)
    jobs = [repo.job_dict(j.job_id) for j in candidates]
    jobs_by_id = {j["job_id"]: j for j in jobs}
    candidate_ids = set(jobs_by_id.keys())
    gate = asyncio.Semaphore(4)

    print(f"[P2 Ablation] Loaded {len(jobs)} jobs, vector_index={repo.vector_index.available}", flush=True)

    # Audit penalized catalogue jobs per threshold
    penalized_by_threshold: dict[int, list[dict]] = {}
    for thr in THRESHOLDS:
        matched_jobs = [
            {"job_id": j["job_id"], "title": j["title"], "company": j["company"], "jd_len": len(j["jd_text"])}
            for j in jobs
            if is_generic_long_jd(j, min_jd_len=thr)
        ]
        penalized_by_threshold[thr] = matched_jobs
        print(f"  Threshold > {thr}: {len(matched_jobs)} jobs in full catalogue match generic-long-JD", flush=True)
        for mj in matched_jobs:
            print(f"    - {mj['title']} ({mj['company']}, jd_len={mj['jd_len']})", flush=True)

    # Precompute base P1+P3 fused scores once per resume
    per_resume_base: dict[str, dict] = {}
    for res in SYNTHETIC_RESUMES:
        rid = res["resume_id"]
        row_obj = {"id": rid, "name": res["direction"], "text": res["text"]}
        scored = base_scores(row_obj, jobs, recommendation=True)
        scored_by_id = {item["job_id"]: item for item in scored}
        rule_rank = [item["job_id"] for item in scored]

        bm25_scores = repo.bm25_index.score(res["text"], candidate_ids)
        bm25_rank = [jid for jid, _ in sorted(bm25_scores.items(), key=lambda kv: (-kv[1], kv[0]))]

        resume_vec = await job_embedding.embed_single(res["text"], gate, timeout=15)
        vec_hits = repo.vector_index.search(resume_vec, candidate_ids, top_k=len(candidate_ids))
        vec_sim_by_id = {jid: sim for jid, sim in vec_hits}
        vec_rank = [jid for jid, _ in vec_hits[:60]]

        rankings = [rule_rank]
        weights = [RRF_WEIGHTS[0]]
        if bm25_rank:
            rankings.append(bm25_rank)
            weights.append(RRF_WEIGHTS[1])
        if vec_rank:
            rankings.append(vec_rank)
            weights.append(RRF_WEIGHTS[2])

        base_fused = rrf_fuse(rankings, weights=weights)
        base_ranked = sorted(
            candidate_ids,
            key=lambda jid: (-base_fused.get(jid, 0.0), -scored_by_id[jid]["stage1_score"], jid),
        )
        base_rank_map = {jid: idx for idx, jid in enumerate(base_ranked, start=1)}

        per_resume_base[rid] = {
            "res": res,
            "scored_by_id": scored_by_id,
            "vec_sim_by_id": vec_sim_by_id,
            "base_fused": base_fused,
            "base_rank_map": base_rank_map,
        }

    grid_results = []
    for thr in THRESHOLDS:
        penalized_ids = {m["job_id"] for m in penalized_by_threshold[thr]}
        for factor in FACTORS:
            per_resume_out = {}
            regressions = []
            go_cpp_top5 = []
            embedded_top5 = []
            spot_check_top5 = {}
            penalized_rank_changes = []

            for res in SYNTHETIC_RESUMES:
                rid = res["resume_id"]
                sig = per_resume_base[rid]
                scored_by_id = sig["scored_by_id"]
                vec_sim_by_id = sig["vec_sim_by_id"]
                base_fused = sig["base_fused"]
                base_rank_map = sig["base_rank_map"]

                adj_fused = {
                    jid: (score * factor if jid in penalized_ids else score)
                    for jid, score in base_fused.items()
                }
                full_ranked = sorted(
                    candidate_ids,
                    key=lambda jid: (-adj_fused.get(jid, 0.0), -scored_by_id[jid]["stage1_score"], jid),
                )
                new_rank_map = {jid: idx for idx, jid in enumerate(full_ranked, start=1)}

                # Track rank changes for penalized jobs that were in Top30 before
                for jid in penalized_ids:
                    old_r = base_rank_map.get(jid)
                    new_r = new_rank_map.get(jid)
                    if old_r is not None and old_r <= 30:
                        job = jobs_by_id[jid]
                        penalized_rank_changes.append({
                            "resume_id": rid,
                            "direction": res["direction"],
                            "job_id": jid,
                            "title": job["title"],
                            "company": job["company"],
                            "jd_len": len(job["jd_text"]),
                            "rank_before": old_r,
                            "rank_after": new_r,
                        })

                top5_items = []
                strong_top5 = 0
                for rank, jid in enumerate(full_ranked[:5], start=1):
                    job = jobs_by_id[jid]
                    item = scored_by_id[jid]
                    vec_sim = round(vec_sim_by_id.get(jid, 0.0), 4)
                    if (rid, jid) in label_map:
                        lbl = label_map[(rid, jid)]
                    else:
                        lbl, _ = pre_label_pair(res, job, item["matched"], item["missing"], vec_sim)
                    if lbl == "强相关":
                        strong_top5 += 1
                    top5_items.append({
                        "rank": rank,
                        "job_id": jid,
                        "title": job["title"],
                        "company": job["company"],
                        "label": lbl,
                        "rule_score": item["stage1_score"],
                        "intent_bonus": item["intent_bonus"],
                        "vector_sim": vec_sim,
                        "jd_len": len(job["jd_text"]),
                    })

                if rid == "syn_04_go_cpp_backend":
                    go_cpp_top5 = top5_items
                elif rid == "syn_09_embedded":
                    embedded_top5 = top5_items
                if rid in ("syn_01_ai_app", "syn_03_java_backend"):
                    spot_check_top5[rid] = top5_items

                base_s5 = baseline_p5[rid]
                p1p3_s5 = p1p3_p5[rid]
                per_resume_out[rid] = {
                    "direction": res["direction"],
                    "baseline_strong_top5": base_s5,
                    "p1p3_strong_top5": p1p3_s5,
                    "strong_top5": strong_top5,
                    "precision_at_5": round(strong_top5 / 5.0, 4),
                }
                if rid not in ("syn_04_go_cpp_backend", "syn_09_embedded") and strong_top5 < p1p3_s5:
                    regressions.append({"resume_id": rid, "p1p3": p1p3_s5, "new": strong_top5})

            total_strong = sum(v["strong_top5"] for v in per_resume_out.values())
            macro_p5 = round(total_strong / 75.0, 4)
            go_s5 = per_resume_out["syn_04_go_cpp_backend"]["strong_top5"]
            emb_s5 = per_resume_out["syn_09_embedded"]["strong_top5"]
            meets = (go_s5 >= 4 and emb_s5 >= 4 and len(regressions) == 0 and macro_p5 >= 0.8933)

            grid_results.append({
                "min_jd_len": thr,
                "penalty_factor": factor,
                "penalized_catalogue_count": len(penalized_ids),
                "macro_precision_at_5": macro_p5,
                "total_strong_top5": total_strong,
                "go_cpp_strong_top5": go_s5,
                "embedded_strong_top5": emb_s5,
                "other_13_regressions": regressions,
                "meets_threshold": meets,
                "per_resume": per_resume_out,
                "go_cpp_top5": go_cpp_top5,
                "embedded_top5": embedded_top5,
                "penalized_rank_changes_top30": penalized_rank_changes,
                "spot_check_top5": spot_check_top5,
            })
            print(
                f"[P2 thr>{thr} x {factor:.1f}] Macro P@5={macro_p5:.1%} ({total_strong}/75) | "
                f"Go/C++={go_s5}/5 | Embedded={emb_s5}/5 | Reg={len(regressions)} | Pass={meets}",
                flush=True,
            )

    out_path = BACKEND_DIR / "eval" / "p2_ablation_report.json"
    out_path.write_text(
        json.dumps(
            {
                "disclaimer": "规则预标注口径（含6条人工抽查修正）、内部工程参考，禁止对外宣称为人工标注准确率。",
                "rrf_weights": {"rule": RRF_WEIGHTS[0], "bm25": RRF_WEIGHTS[1], "vec": RRF_WEIGHTS[2]},
                "penalized_catalogue_by_threshold": penalized_by_threshold,
                "baseline_top5_spot_check": {
                    "syn_01_ai_app": baseline_top5["syn_01_ai_app"],
                    "syn_03_java_backend": baseline_top5["syn_03_java_backend"],
                },
                "grid_results": grid_results,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"\n[P2 Ablation] Saved full report to {out_path}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
