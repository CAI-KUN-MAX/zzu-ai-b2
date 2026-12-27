"""Compute internal P3 reference metrics from reviewed annotation CSV and perform
root-cause failure analysis for Go/C++ and Embedded directions.

NOTE: Pre-labels were rule-based (title keywords + skill overlap, sharing signal with
recall) and spot-checked only. Metrics are for internal engineering reference ONLY
and must NOT be presented externally as human-annotated accuracy.
"""
from __future__ import annotations

import csv
import json
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.ingestion import Store
from app.job_matching import base_scores
from app.job_repository import JobRepository


def load_reviewed(csv_path: Path) -> list[dict]:
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def analyze_direction_failure(repo: JobRepository, resume_spec: dict, reviewed_rows: list[dict]) -> dict:
    """Compare full-catalogue recall vs ranking for a low-Precision@5 direction."""
    candidates = repo.recommendation_candidates(category=None, city=None)
    jobs = [repo.job_dict(j.job_id) for j in candidates]
    jobs_by_id = {j["job_id"]: j for j in jobs}
    candidate_ids = set(jobs_by_id.keys())

    scored = base_scores({"id": resume_spec["resume_id"], "name": "", "text": resume_spec["text"]}, jobs, recommendation=True)
    rule_rank = {item["job_id"]: idx for idx, item in enumerate(scored, start=1)}
    rule_score_by_id = {item["job_id"]: item["stage1_score"] for item in scored}
    intent_bonus_by_id = {item["job_id"]: item["intent_bonus"] for item in scored}

    bm25_scores = repo.bm25_index.score(resume_spec["text"], candidate_ids)
    bm25_sorted = sorted(bm25_scores.items(), key=lambda kv: (-kv[1], kv[0]))
    bm25_rank = {jid: idx for idx, (jid, _) in enumerate(bm25_sorted, start=1)}

    # Identify all strong-title jobs in full 3130 catalogue for this direction
    if resume_spec["resume_id"] == "syn_04_go_cpp_backend":
        strong_title_kw = ("go", "golang", "c++", "后端", "后台", "服务端")
        exclude_kw = ("前端", "ai应用", "大模型", "算法", "测试", "嵌入式", "java")
    else:
        strong_title_kw = ("嵌入式", "驱动", "mcu", "单片机", "固件", "bios", "bmc")
        exclude_kw = ("前端", "算法", "测试", "产品", "ai应用")

    catalogue_strong = []
    for j in jobs:
        tl = j["title"].lower()
        if any(k in tl for k in strong_title_kw) and not any(e in tl for e in exclude_kw):
            catalogue_strong.append(j["job_id"])

    top20_ids = {r["job_id"] for r in reviewed_rows}
    top5_rows = [r for r in reviewed_rows if int(r["rank"]) <= 5]
    rank6_20_strong = [r for r in reviewed_rows if int(r["rank"]) > 5 and r["human_label"] == "强相关"]

    top5_detail = []
    for r in top5_rows:
        jid = r["job_id"]
        job = jobs_by_id[jid]
        top5_detail.append({
            "rank": int(r["rank"]),
            "job_id": jid,
            "title": r["job_title"],
            "company": r["company"],
            "human_label": r["human_label"],
            "jd_len": len(job["jd_text"]),
            "rule_rank": rule_rank.get(jid),
            "rule_score": rule_score_by_id.get(jid),
            "intent_bonus": intent_bonus_by_id.get(jid),
            "bm25_rank": bm25_rank.get(jid),
            "vector_sim": float(r["vector_sim"]),
            "rrf_score": float(r["rrf_score"]),
        })

    missed_top5_strong = []
    for r in rank6_20_strong:
        jid = r["job_id"]
        job = jobs_by_id[jid]
        missed_top5_strong.append({
            "rank": int(r["rank"]),
            "job_id": jid,
            "title": r["job_title"],
            "company": r["company"],
            "jd_len": len(job["jd_text"]),
            "rule_rank": rule_rank.get(jid),
            "rule_score": rule_score_by_id.get(jid),
            "intent_bonus": intent_bonus_by_id.get(jid),
            "bm25_rank": bm25_rank.get(jid),
            "vector_sim": float(r["vector_sim"]),
            "rrf_score": float(r["rrf_score"]),
        })

    top20_detail = []
    for r in sorted(reviewed_rows, key=lambda x: int(x["rank"])):
        jid = r["job_id"]
        job = jobs_by_id[jid]
        top20_detail.append({
            "rank": int(r["rank"]),
            "job_id": jid,
            "title": r["job_title"],
            "company": r["company"],
            "human_label": r["human_label"],
            "jd_len": len(job["jd_text"]),
            "rule_rank": rule_rank.get(jid),
            "rule_score": rule_score_by_id.get(jid),
            "intent_bonus": intent_bonus_by_id.get(jid),
            "bm25_rank": bm25_rank.get(jid),
            "vector_sim": float(r["vector_sim"]),
            "rrf_score": float(r["rrf_score"]),
        })

    return {
        "resume_id": resume_spec["resume_id"],
        "direction": resume_spec["direction"],
        "catalogue_strong_title_count": len(catalogue_strong),
        "strong_in_top20_count": sum(1 for r in reviewed_rows if r["human_label"] == "强相关"),
        "weak_in_top20_count": sum(1 for r in reviewed_rows if r["human_label"] == "弱相关"),
        "irrel_in_top20_count": sum(1 for r in reviewed_rows if r["human_label"] == "不相关"),
        "strong_in_top5_count": sum(1 for r in top5_rows if r["human_label"] == "强相关"),
        "top5_detail": top5_detail,
        "rank6_20_strong_sample": missed_top5_strong,
        "top20_detail": top20_detail,
    }


def main():
    csv_path = BACKEND_DIR / "eval" / "p3_annotation_reviewed.csv"
    resumes = {
        r["resume_id"]: r
        for r in json.loads((BACKEND_DIR / "eval" / "p3_synthetic_resumes.json").read_text(encoding="utf-8"))
    }
    rows = load_reviewed(csv_path)

    by_resume: dict[str, list[dict]] = defaultdict(list)
    modifications = []
    label_totals = Counter()

    for r in rows:
        h = (r.get("human_label") or "").strip() or r["pre_label"]
        r["human_label"] = h
        by_resume[r["resume_id"]].append(r)
        label_totals[h] += 1
        if h != r["pre_label"]:
            modifications.append({
                "resume_id": r["resume_id"],
                "rank": int(r["rank"]),
                "job_title": r["job_title"],
                "pre_label": r["pre_label"],
                "human_label": h,
                "human_note": r.get("human_note", ""),
            })

    per_resume = []
    for rid, items in sorted(by_resume.items()):
        items.sort(key=lambda x: int(x["rank"]))
        top5 = items[:5]
        strong_top5 = sum(1 for x in top5 if x["human_label"] == "强相关")
        strong_top20 = sum(1 for x in items if x["human_label"] == "强相关")
        weak_top20 = sum(1 for x in items if x["human_label"] == "弱相关")
        irrel_top20 = sum(1 for x in items if x["human_label"] == "不相关")
        p_at_5 = strong_top5 / 5.0
        recall_at_5_in_pool = (strong_top5 / strong_top20) if strong_top20 else 0.0
        recall_at_20_in_pool = 1.0 if strong_top20 > 0 else 0.0
        per_resume.append({
            "resume_id": rid,
            "direction": items[0]["resume_direction"],
            "strong_top5": strong_top5,
            "precision_at_5_strong": round(p_at_5, 4),
            "strong_top20": strong_top20,
            "weak_top20": weak_top20,
            "irrel_top20": irrel_top20,
            "recall_at_5_in_pool": round(recall_at_5_in_pool, 4),
            "recall_at_20_in_pool": round(recall_at_20_in_pool, 4),
        })

    macro_p5 = round(sum(x["precision_at_5_strong"] for x in per_resume) / len(per_resume), 4)
    macro_r5_pool = round(sum(x["recall_at_5_in_pool"] for x in per_resume) / len(per_resume), 4)
    macro_r20_pool = round(sum(x["recall_at_20_in_pool"] for x in per_resume) / len(per_resume), 4)

    # Rule score consistency across 强相关 / 弱相关 / 不相关
    import statistics
    score_by_label: dict[str, list[float]] = {"强相关": [], "弱相关": [], "不相关": []}
    for r in rows:
        score_by_label[r["human_label"]].append(float(r["rule_score"]))

    score_consistency = {}
    for lbl in ("强相关", "弱相关", "不相关"):
        vals = sorted(score_by_label[lbl])
        n = len(vals)
        if n == 0:
            score_consistency[lbl] = {"count": 0}
            continue
        q = statistics.quantiles(vals, n=4) if n >= 4 else [vals[0], statistics.median(vals), vals[-1]]
        score_consistency[lbl] = {
            "count": n,
            "mean": round(statistics.mean(vals), 2),
            "median": round(statistics.median(vals), 2),
            "stdev": round(statistics.stdev(vals), 2) if n >= 2 else 0.0,
            "min": round(vals[0], 2),
            "p25": round(q[0], 2),
            "p75": round(q[2], 2),
            "max": round(vals[-1], 2),
        }
    is_monotonic_mean = (
        score_consistency["强相关"]["mean"]
        > score_consistency["弱相关"]["mean"]
        > score_consistency["不相关"]["mean"]
    )

    # Other directions with weak/irrelevant items in Top5
    other_top5_issues = []
    for rid, items in sorted(by_resume.items()):
        if rid in ("syn_04_go_cpp_backend", "syn_09_embedded"):
            continue
        bad_top5 = [x for x in items[:5] if x["human_label"] != "强相关"]
        if bad_top5:
            other_top5_issues.append({
                "resume_id": rid,
                "direction": items[0]["resume_direction"],
                "strong_top5": 5 - len(bad_top5),
                "non_strong_in_top5": [
                    {
                        "rank": int(x["rank"]),
                        "job_id": x["job_id"],
                        "title": x["job_title"],
                        "company": x["company"],
                        "human_label": x["human_label"],
                        "rule_score": float(x["rule_score"]),
                        "vector_sim": float(x["vector_sim"]),
                        "bm25_score": float(x["bm25_score"]),
                        "pre_label_reason": x["pre_label_reason"],
                    }
                    for x in bad_top5
                ],
            })

    # Root cause analysis for Go/C++ and Embedded
    with tempfile.TemporaryDirectory(prefix="p3_rca_") as tmp:
        store = Store(Path(tmp))
        store.initialize()
        repo = JobRepository(store)

    failure_cases = [
        analyze_direction_failure(repo, resumes["syn_04_go_cpp_backend"], by_resume["syn_04_go_cpp_backend"]),
        analyze_direction_failure(repo, resumes["syn_09_embedded"], by_resume["syn_09_embedded"]),
    ]

    report = {
        "disclaimer": (
            f"本评测基于 15 份合成简历 × Top20（300 条样本），预标注采用标题关键词+技能重合度规则（与召回特征同源），"
            f"经人工抽查修正 {len(modifications)} 条错标样本（其余沿用预标注）。所有指标仅作规则预标注口径下的内部工程迭代参考，"
            f"严禁包装为人工标注准确率或写入任何对外材料。"
        ),
        "pool_definition": "标注池为每份简历混合召回 Top20（共 300 条）；Recall@20 以 Top20 标注池内全部强相关岗位为分母（非 3,130 全库召回率）。",
        "total_pairs": len(rows),
        "reviewed_label_totals": dict(label_totals),
        "human_modifications_count": len(modifications),
        "human_modifications": modifications,
        "macro_precision_at_5_strong": macro_p5,
        "macro_recall_at_5_in_pool": macro_r5_pool,
        "macro_recall_at_20_in_pool": macro_r20_pool,
        "score_consistency": {
            "by_label": score_consistency,
            "is_monotonic_mean": is_monotonic_mean,
        },
        "per_resume": per_resume,
        "failure_cases": failure_cases,
        "other_top5_issues": other_top5_issues,
    }

    out_path = BACKEND_DIR / "eval" / "p3_metrics_report.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Total pairs: {len(rows)} | Labels: {dict(label_totals)} | Modified: {len(modifications)}")
    print(f"Macro Precision@5 (强相关 only): {macro_p5:.1%} ({sum(x['strong_top5'] for x in per_resume)}/75)")
    print(f"Macro Recall@5 (标注池口径):      {macro_r5_pool:.1%}")
    print(f"Macro Recall@20 (标注池口径):     {macro_r20_pool:.1%} (池内强相关共 {label_totals['强相关']} 条)")
    print("\n--- Per Resume ---")
    for x in per_resume:
        print(f"  {x['resume_id']:24s} ({x['direction']:10s}): P@5={x['strong_top5']}/5 ({x['precision_at_5_strong']:.0%}) | Top20 强={x['strong_top20']:2d} 弱={x['weak_top20']:2d} 无={x['irrel_top20']} | R@5_pool={x['recall_at_5_in_pool']:.0%}")
    print("\n--- Failure Cases ---")
    for fc in failure_cases:
        print(f"\n[{fc['resume_id']} - {fc['direction']}] 全库标题强相关约 {fc['catalogue_strong_title_count']} 个 | Top20强={fc['strong_in_top20_count']} | Top5强={fc['strong_in_top5_count']}/5")
        print("  Top 5:")
        for t in fc["top5_detail"]:
            print(f"    #{t['rank']} [{t['human_label']}] {t['title']} ({t['company']}) | jd_len={t['jd_len']} rule=#{t['rule_rank']}(s={t['rule_score']},ib={t['intent_bonus']}) bm25=#{t['bm25_rank']} vec={t['vector_sim']:.3f}")
        print("  Rank 6-20 Strong (被挤出 Top5):")
        for m in fc["rank6_20_strong_sample"]:
            print(f"    #{m['rank']:2d} [强相关] {m['title']} ({m['company']}) | jd_len={m['jd_len']} rule=#{m['rule_rank']}(s={m['rule_score']},ib={m['intent_bonus']}) bm25=#{m['bm25_rank']} vec={m['vector_sim']:.3f}")


if __name__ == "__main__":
    main()
