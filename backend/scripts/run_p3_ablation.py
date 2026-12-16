"""Offline P1 + P3 weighted RRF ablation over 15 synthetic resumes.

Does NOT modify production ranking defaults or deploy anything.
Metrics use rule-based pre-labeling (+ 6 human spot-check overrides) for
internal engineering reference ONLY.
"""
from __future__ import annotations

import asyncio
import csv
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
from app.job_matching import base_scores
from app.job_repository import JobRepository
from scripts.generate_p3_eval import SYNTHETIC_RESUMES, pre_label_pair

# (rule_weight, bm25_weight, vec_weight)
WEIGHT_GRID: list[tuple[float, float, float]] = [
    (1.0, 1.0, 1.0),
    (1.3, 0.8, 1.0),
    (1.5, 0.8, 1.0),
    (1.3, 0.6, 1.0),
    (1.5, 1.0, 1.0),
]

ZTE_LONG_IDS = {
    "zte-5a6b8c4e4a1f8b67b1f09a9b",  # will also match by company + title prefix
}


def load_baseline() -> tuple[dict[tuple[str, str], str], dict[str, int], dict[str, list[dict]]]:
    """Load reviewed labels, baseline P@5 counts, and baseline Top5 items."""
    reviewed_path = BACKEND_DIR / "eval" / "p3_annotation_reviewed.csv"
    label_map: dict[tuple[str, str], str] = {}
    by_resume: dict[str, list[dict]] = {}
    with reviewed_path.open("r", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            rid = r["resume_id"]
            jid = r["job_id"]
            lbl = (r.get("human_label") or "").strip() or r["pre_label"]
            label_map[(rid, jid)] = lbl
            by_resume.setdefault(rid, []).append(r)

    baseline_p5: dict[str, int] = {}
    baseline_top5: dict[str, list[dict]] = {}
    for rid, rows in by_resume.items():
        rows.sort(key=lambda x: int(x["rank"]))
        top5 = rows[:5]
        baseline_p5[rid] = sum(1 for x in top5 if ((x.get("human_label") or "").strip() or x["pre_label"]) == "强相关")
        baseline_top5[rid] = [
            {
                "rank": int(x["rank"]),
                "job_id": x["job_id"],
                "title": x["job_title"],
                "company": x["company"],
                "label": (x.get("human_label") or "").strip() or x["pre_label"],
            }
            for x in top5
        ]
    return label_map, baseline_p5, baseline_top5


def is_zte_long(job: dict) -> bool:
    return "中兴通讯" in job["company"] and len(job["jd_text"]) >= 3000


async def main() -> None:
    label_map, baseline_p5, baseline_top5 = load_baseline()

    with tempfile.TemporaryDirectory(prefix="p3_ablation_") as tmp:
        store = Store(Path(tmp))
        store.initialize()
        repo = JobRepository(store)

    candidates = repo.recommendation_candidates(category=None, city=None)
    jobs = [repo.job_dict(j.job_id) for j in candidates]
    jobs_by_id = {j["job_id"]: j for j in jobs}
    candidate_ids = set(jobs_by_id.keys())
    gate = asyncio.Semaphore(4)

    print(f"[Ablation] Loaded {len(jobs)} jobs, vector_index={repo.vector_index.available}", flush=True)

    # Precompute rule, bm25, and vector rankings once per resume
    per_resume_signals: dict[str, dict] = {}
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

        per_resume_signals[rid] = {
            "res": res,
            "scored_by_id": scored_by_id,
            "rule_rank": rule_rank,
            "bm25_rank": bm25_rank,
            "vec_rank": vec_rank,
            "vec_sim_by_id": vec_sim_by_id,
        }
        print(f"  Prepared signals for {rid}", flush=True)

    grid_results = []
    for w_rule, w_bm25, w_vec in WEIGHT_GRID:
        w_key = f"({w_rule},{w_bm25},{w_vec})"
        per_resume_out = {}
        regressions = []
        go_cpp_top5 = []
        embedded_top5 = []
        zte_ranks = {"syn_04_go_cpp_backend": [], "syn_09_embedded": []}
        spot_check_top5 = {}

        for res in SYNTHETIC_RESUMES:
            rid = res["resume_id"]
            sig = per_resume_signals[rid]
            scored_by_id = sig["scored_by_id"]
            vec_sim_by_id = sig["vec_sim_by_id"]

            rankings = [sig["rule_rank"]]
            weights = [w_rule]
            if sig["bm25_rank"]:
                rankings.append(sig["bm25_rank"])
                weights.append(w_bm25)
            if sig["vec_rank"]:
                rankings.append(sig["vec_rank"])
                weights.append(w_vec)

            fused = rrf_fuse(rankings, weights=weights)
            full_ranked = sorted(
                candidate_ids,
                key=lambda jid: (-fused.get(jid, 0.0), -scored_by_id[jid]["stage1_score"], jid),
            )
            top20_ids = full_ranked[:20]

            top5_items = []
            strong_top5 = 0
            for rank, jid in enumerate(top20_ids, start=1):
                job = jobs_by_id[jid]
                item = scored_by_id[jid]
                vec_sim = round(vec_sim_by_id.get(jid, 0.0), 4)
                if (rid, jid) in label_map:
                    lbl = label_map[(rid, jid)]
                else:
                    lbl, _ = pre_label_pair(res, job, item["matched"], item["missing"], vec_sim)

                if rank <= 5:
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

            if rid in zte_ranks:
                for idx, jid in enumerate(full_ranked[:50], start=1):
                    job = jobs_by_id[jid]
                    if is_zte_long(job):
                        zte_ranks[rid].append({
                            "rank": idx,
                            "title": job["title"],
                            "jd_len": len(job["jd_text"]),
                        })

            if rid == "syn_04_go_cpp_backend":
                go_cpp_top5 = top5_items
            elif rid == "syn_09_embedded":
                embedded_top5 = top5_items
            if rid in ("syn_01_ai_app", "syn_03_java_backend"):
                spot_check_top5[rid] = top5_items

            base_s5 = baseline_p5[rid]
            per_resume_out[rid] = {
                "direction": res["direction"],
                "baseline_strong_top5": base_s5,
                "strong_top5": strong_top5,
                "delta": strong_top5 - base_s5,
                "precision_at_5": round(strong_top5 / 5.0, 4),
            }
            if rid not in ("syn_04_go_cpp_backend", "syn_09_embedded") and strong_top5 < base_s5:
                regressions.append({"resume_id": rid, "baseline": base_s5, "new": strong_top5})

        total_strong_top5 = sum(v["strong_top5"] for v in per_resume_out.values())
        macro_p5 = round(total_strong_top5 / (15 * 5), 4)
        go_s5 = per_resume_out["syn_04_go_cpp_backend"]["strong_top5"]
        emb_s5 = per_resume_out["syn_09_embedded"]["strong_top5"]
        l2_dist = round(((w_rule - 1.0) ** 2 + (w_bm25 - 1.0) ** 2 + (w_vec - 1.0) ** 2) ** 0.5, 4)

        entry = {
            "weights": {"rule": w_rule, "bm25": w_bm25, "vec": w_vec},
            "weights_key": w_key,
            "l2_dist_from_equal": l2_dist,
            "macro_precision_at_5": macro_p5,
            "total_strong_top5": total_strong_top5,
            "go_cpp_strong_top5": go_s5,
            "embedded_strong_top5": emb_s5,
            "other_13_regressions": regressions,
            "meets_threshold": (go_s5 >= 4 and emb_s5 >= 4 and len(regressions) == 0 and macro_p5 > 0.8533),
            "per_resume": per_resume_out,
            "go_cpp_top5": go_cpp_top5,
            "embedded_top5": embedded_top5,
            "zte_long_ranks_top50": zte_ranks,
            "spot_check_top5": spot_check_top5,
        }
        grid_results.append(entry)
        print(
            f"[Grid {w_key:15s}] Macro P@5={macro_p5:.1%} ({total_strong_top5}/75) | "
            f"Go/C++={go_s5}/5 | Embedded={emb_s5}/5 | Regressions={len(regressions)} | Pass={entry['meets_threshold']}",
            flush=True,
        )

    out_path = BACKEND_DIR / "eval" / "p3_ablation_report.json"
    out_path.write_text(
        json.dumps(
            {
                "disclaimer": "规则预标注口径（含6条人工抽查修正）、内部工程参考，禁止对外宣称为人工标注准确率。",
                "baseline_macro_p5": 0.8533,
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
    print(f"\n[Ablation] Saved full report to {out_path}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
