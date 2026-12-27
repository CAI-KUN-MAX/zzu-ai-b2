"""Reproducible P2 speed benchmark for cold-cache deep job recommendation.

Measures per-stage latency (parse / recall / stage1+embedding / per-job LLM / total)
and cache hit rate across 3 fixed synthetic resumes. Supports baseline, concurrency
sweep (3/5/8), and post-optimization runs.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

from docx import Document
from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

load_dotenv(BACKEND_DIR / ".env")
if not os.getenv("ZHIPUAI_API_KEY") and os.getenv("LLM_API_KEY"):
    os.environ["ZHIPUAI_API_KEY"] = os.environ["LLM_API_KEY"]
os.environ.setdefault("JOB_EMBEDDING_ENABLED", "true")
os.environ.setdefault("HYBRID_RECALL_ENABLED", "true")
os.environ["MOCK_MODE"] = "false"

from app.ingestion import Store, extract_text, now
from app.job_matching import JobMatchService
from app.job_repository import JobRepository
from app.job_schemas import JobRecommendationRequest
from app.matching import MatchJobs
from app.resume_content import classify_resume

FIXED_RESUMES = [
    {
        "id": "bench_ai_app",
        "direction": "AI应用开发",
        "category": "计算机",
        "text": (
            "姓名：林致远\n求职意向：AI应用开发工程师 / 大模型应用工程师\n"
            "教育背景：华东理工大学 计算机科学与技术 本科 2027届（GPA 3.7/4.0，CET-6 560）。\n"
            "专业技能：熟练掌握 Python、FastAPI、LangChain、RAG 检索增强生成、Prompt Engineering、Function Calling；"
            "熟悉 OpenAI/智谱 API 调用、向量数据库（FAISS/Milvus）、BM25 混合检索、PyTorch、SQL、MySQL、Docker、Git。\n"
            "项目经历：\n"
            "1. 企业知识库智能问答与 Agent 平台（核心开发，2026.03-2026.08）：基于 Python 与 FastAPI 搭建异步后端服务，"
            "设计 BM25 + Embedding-3 混合召回与 RRF 融合排序，支持多文档 PDF/DOCX 解析切块与 Function Calling 工具调用，"
            "将问答准确率从 68% 提升至 86%，单次检索延迟控制在 300ms 内。\n"
            "2. 校园招聘简历诊断助手（独立开发，2025.09-2026.01）：使用大模型结构化输出 JSON 报告，"
            "实现流式/异步任务队列与 SQLite 结果缓存，编写 unittest 自动化测试覆盖 40+ 核心用例。\n"
            "实习经历：星火智算科技有限公司 AI 应用开发实习生（2026.06-2026.09），参与内部客服 Agent 评测集构建与 Prompt 迭代优化。"
        ),
    },
    {
        "id": "bench_java_backend",
        "direction": "Java后端开发",
        "category": "计算机",
        "text": (
            "姓名：陈明轩\n求职意向：Java后端开发工程师\n"
            "教育背景：南京邮电大学 软件工程 本科 2027届（GPA 3.6/4.0，CET-6 525）。\n"
            "专业技能：熟练掌握 Java、Spring Boot、Spring Cloud、MyBatis-Plus、MySQL、Redis、RabbitMQ/Kafka；"
            "熟悉 JVM 调优、Linux 常用命令、Docker、Nginx、Git、RESTful API 设计与分布式锁。\n"
            "项目经历：\n"
            "1. 高并发校园二手交易与秒杀系统（后端负责人，2026.02-2026.07）：采用 Spring Boot + MyBatis-Plus + MySQL 分库分表思路，"
            "使用 Redis 缓存热点商品并结合 Lua 脚本防超卖，通过 RabbitMQ 异步削峰处理订单创建，压测 QPS 达到 1800+，接口 P99 延迟低于 120ms。\n"
            "2. 实验室设备预约与审批微服务（核心开发，2025.09-2026.01）：基于 Spring Cloud Gateway 与 Nacos 拆分用户、设备、预约三个微服务，"
            "使用 JWT 实现统一鉴权与 RBAC 权限控制，优化 MySQL 慢查询索引使报表接口耗时从 1.4s 降至 180ms。\n"
            "实习经历：云帆数科 Java 后端实习生（2026.06-2026.09），负责订单查询与对账模块接口开发、单元测试编写及线上日志排查。"
        ),
    },
    {
        "id": "bench_frontend",
        "direction": "前端开发",
        "category": "计算机",
        "text": (
            "姓名：周思琪\n求职意向：Web前端开发工程师\n"
            "教育背景：武汉理工大学 数字媒体技术 本科 2027届（GPA 3.75/4.0，CET-6 540）。\n"
            "专业技能：熟练掌握 TypeScript、JavaScript(ES6+)、React 18、Vue 3、HTML5、CSS3、Tailwind CSS、Vite、Webpack；"
            "熟悉状态管理（Redux/Pinia）、HTTP 协议、浏览器渲染与性能优化、响应式布局、Git、Node.js 基础。\n"
            "项目经历：\n"
            "1. 实时协作数据分析看板（前端负责人，2026.03-2026.08）：基于 React 18 + TypeScript + Vite + Tailwind CSS 开发多维图表与筛选面板，"
            "封装可复用表格与异步轮询 Hook，通过代码分割、虚拟列表与防抖节流将首屏加载时间缩短 42%，支持桌面与移动端自适应。\n"
            "2. 在线求职辅导与模拟面试平台前端（核心开发，2025.10-2026.02）：使用 Vue 3 + Pinia 实现简历上传拖拽、分步进度反馈与报告详情页，"
            "接入语音识别与音频播放，编写 Vitest 组件测试保障核心交互稳定。\n"
            "实习经历：极光互动 前端开发实习生（2026.06-2026.09），参与后台管理系统页面重构与 UI 组件库维护，修复跨浏览器兼容性问题 20 余项。"
        ),
    },
]


def make_docx(path: Path, text: str) -> None:
    doc = Document()
    for line in text.splitlines():
        doc.add_paragraph(line)
    doc.save(path)


async def run_one_resume(repo: JobRepository, resume_spec: dict, concurrency: int) -> dict:
    with tempfile.TemporaryDirectory(prefix=f"p2_{resume_spec['id']}_") as tmp:
        tmp_path = Path(tmp)
        store = Store(tmp_path)
        store.initialize()
        repo.store = store
        repo._fingerprints.clear()

        os.environ["MATCH_CONCURRENCY"] = str(concurrency)
        match_jobs = MatchJobs(store)
        service = JobMatchService(repo, match_jobs)

        # Track cache hits/misses on cold cache
        cache_stats = {"hits": 0, "misses": 0}
        orig_cache_get = match_jobs.cache_get

        def tracked_cache_get(key):
            res = orig_cache_get(key)
            if res is not None:
                cache_stats["hits"] += 1
            else:
                cache_stats["misses"] += 1
            return res

        match_jobs.cache_get = tracked_cache_get

        # Stage 1: Parse DOCX
        docx_path = tmp_path / f"{resume_spec['id']}.docx"
        make_docx(docx_path, resume_spec["text"])
        t0 = time.monotonic()
        extracted_info = extract_text(docx_path, "docx", 5)
        parse_ms = int((time.monotonic() - t0) * 1000)

        resume_id = f"res_{resume_spec['id']}"
        with store.connect() as db:
            db.execute(
                "INSERT INTO resumes (id,name,sha256,file_path,source,text,chars,status,created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    resume_id,
                    docx_path.name,
                    resume_id,
                    str(docx_path),
                    extracted_info["source"],
                    extracted_info["text"],
                    extracted_info["chars"],
                    extracted_info["status"],
                    now(),
                ),
            )

        # Stage 2: Recommend (recall + task creation)
        t_rec_start = time.monotonic()
        created = await service.recommend(
            JobRecommendationRequest(resume_id=resume_id, category=resume_spec.get("category")),
            owner="bench",
        )
        recall_ms = int((time.monotonic() - t_rec_start) * 1000)
        task_id = created["task_id"]

        # Wait for background task to complete and record progressive polling timeline
        first_item_done_ms = None
        stage1_ready_ms = None
        timeline = [
            f"[t={0.00:6.2f}s] {resume_spec['id']} START parse_done={parse_ms}ms",
            f"[t={recall_ms/1000:6.2f}s] {resume_spec['id']} RECALL_DONE task_id={task_id} (recommend returned)",
        ]
        last_sig = None
        while True:
            res = service.result(task_id)
            elapsed_since_rec = int((time.monotonic() - t_rec_start) * 1000)
            items_now = res["items"]
            quick_now = sum(1 for i in items_now if i.get("degraded_reason") == "not_selected")
            succ_now = sum(1 for i in items_now if i.get("analysis_status") == "succeeded")
            deg_now = sum(
                1 for i in items_now
                if i.get("analysis_status") == "degraded" and i.get("degraded_reason") != "not_selected"
            )
            sig = (res["status"], len(items_now), res["analysis_completed"], succ_now, deg_now)
            if sig != last_sig:
                last_sig = sig
                timeline.append(
                    f"[t={elapsed_since_rec/1000:6.2f}s] {resume_spec['id']} POLL status={res['status']} "
                    f"stage='{res['stage']}' items={len(items_now)} (quick_eval={quick_now}) "
                    f"deep_done={res['analysis_completed']}/{res['analysis_total']} (ok={succ_now}, fail={deg_now})"
                )
            if stage1_ready_ms is None and items_now:
                stage1_ready_ms = elapsed_since_rec
            if first_item_done_ms is None and res["analysis_completed"] >= 1:
                first_item_done_ms = elapsed_since_rec
            if res["status"] in {"succeeded", "failed"}:
                break
            await asyncio.sleep(0.25)

        total_after_parse_ms = int((time.monotonic() - t_rec_start) * 1000)
        total_ms = parse_ms + total_after_parse_ms
        await service.close()
        await match_jobs.close()

        items = res["items"]
        per_job = []
        llm_succeeded = 0
        llm_failed = 0
        llm_rescued = 0
        evidence_total_sum = 0
        evidence_kept_sum = 0
        for idx, item in enumerate(items, start=1):
            report = item.get("report")
            status = item.get("analysis_status")
            degraded_reason = item.get("degraded_reason")
            err = item.get("analysis_error")
            ev_degraded = bool(report.get("evidence_degraded")) if report else False
            ev_total = report["meta"].get("evidence_total") if report else None
            ev_kept = report["meta"].get("evidence_kept") if report else None
            if degraded_reason not in {"not_selected", "ai_disabled"}:
                if status == "succeeded":
                    llm_succeeded += 1
                    if ev_degraded:
                        llm_rescued += 1
                    if ev_total is not None and ev_kept is not None:
                        evidence_total_sum += ev_total
                        evidence_kept_sum += ev_kept
                else:
                    llm_failed += 1
            per_job.append({
                "rank": idx,
                "job_id": item["job_id"],
                "title": item["title"],
                "score": item["score"],
                "stage1_score": item["stage1_score"],
                "rule_score": item.get("rule_score"),
                "embedding_similarity": round(item["embedding_similarity"], 4) if item.get("embedding_similarity") is not None else None,
                "analysis_status": status,
                "degraded_reason": degraded_reason,
                "analysis_error": err,
                "analysis_elapsed_ms": item.get("analysis_elapsed_ms"),
                "llm_pure_elapsed_ms": report["meta"]["elapsed_ms"] if report else None,
                "llm_overall_score": report["overall_score"] if report else None,
                "evidence_degraded": ev_degraded,
                "evidence_total": ev_total,
                "evidence_kept": ev_kept,
            })

        total_lookups = cache_stats["hits"] + cache_stats["misses"]
        return {
            "resume_id": resume_spec["id"],
            "direction": resume_spec["direction"],
            "concurrency": concurrency,
            "task_status": res["status"],
            "task_error": res.get("error"),
            "embedding_status": res.get("embedding_status"),
            "parse_ms": parse_ms,
            "recall_ms": recall_ms,
            "stage1_ready_ms": stage1_ready_ms,
            "first_item_done_ms": first_item_done_ms,
            "total_after_parse_ms": total_after_parse_ms,
            "total_ms": total_ms,
            "analysis_total": res["analysis_total"],
            "analysis_completed": res["analysis_completed"],
            "llm_succeeded": llm_succeeded,
            "llm_rescued": llm_rescued,
            "llm_failed": llm_failed,
            "evidence_total": evidence_total_sum,
            "evidence_kept": evidence_kept_sum,
            "cache_hits": cache_stats["hits"],
            "cache_misses": cache_stats["misses"],
            "cache_hit_rate": round(cache_stats["hits"] / total_lookups, 4) if total_lookups else 0.0,
            "top1": {"job_id": items[0]["job_id"], "title": items[0]["title"], "score": items[0]["score"]} if items else None,
            "top5": [{"job_id": i["job_id"], "title": i["title"], "score": i["score"]} for i in items[:5]],
            "timeline": timeline,
            "items": per_job,
        }


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--concurrency", type=int, default=3)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--timeline", type=Path, default=None)
    parser.add_argument("--label", default="baseline")
    args = parser.parse_args()

    # Load JobRepository once (3130 jobs + BM25 + vector index)
    with tempfile.TemporaryDirectory(prefix="p2_init_") as init_tmp:
        init_store = Store(Path(init_tmp))
        init_store.initialize()
        t_init = time.monotonic()
        repo = JobRepository(init_store)
        repo_load_ms = int((time.monotonic() - t_init) * 1000)

    print(f"[{args.label}] Loaded catalogue ({len(repo.jobs)} jobs, vector_available={repo.vector_index.available}) in {repo_load_ms}ms", flush=True)

    results = []
    for spec in FIXED_RESUMES:
        print(f"[{args.label}] Running {spec['id']} ({spec['direction']}) concurrency={args.concurrency}...", flush=True)
        r = await run_one_resume(repo, spec, args.concurrency)
        results.append(r)
        print(
            f"  -> status={r['task_status']} parse={r['parse_ms']}ms recall={r['recall_ms']}ms "
            f"first_done={r['first_item_done_ms']}ms total={r['total_ms']/1000:.2f}s "
            f"llm={r['llm_succeeded']}/{r['analysis_total']} failed={r['llm_failed']} "
            f"top1={r['top1']['title'] if r['top1'] else None}({r['top1']['score'] if r['top1'] else None})",
            flush=True,
        )

    total_calls = sum(r["analysis_total"] for r in results)
    total_rescued = sum(r["llm_rescued"] for r in results)
    total_failed = sum(r["llm_failed"] for r in results)
    ev_total = sum(r["evidence_total"] for r in results)
    ev_kept = sum(r["evidence_kept"] for r in results)
    summary = {
        "label": args.label,
        "concurrency": args.concurrency,
        "repo_load_ms": repo_load_ms,
        "avg_total_ms": round(sum(r["total_ms"] for r in results) / len(results), 1),
        "avg_parse_ms": round(sum(r["parse_ms"] for r in results) / len(results), 1),
        "avg_recall_ms": round(sum(r["recall_ms"] for r in results) / len(results), 1),
        "avg_stage1_ready_ms": round(sum((r["stage1_ready_ms"] or 0) for r in results) / len(results), 1),
        "avg_first_item_done_ms": round(sum((r["first_item_done_ms"] or 0) for r in results) / len(results), 1),
        "total_llm_calls": total_calls,
        "total_llm_succeeded": sum(r["llm_succeeded"] for r in results),
        "total_llm_rescued": total_rescued,
        "total_llm_failed": total_failed,
        "evidence_total": ev_total,
        "evidence_kept": ev_kept,
        "evidence_item_pass_rate": round(ev_kept / max(1, ev_total), 4),
        "lenient_rescue_rate": round(total_rescued / max(1, total_calls), 4),
        "failure_rate": round(total_failed / max(1, total_calls), 4),
        "runs": results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.timeline is not None:
        args.timeline.parent.mkdir(parents=True, exist_ok=True)
        lines = []
        for r in results:
            lines.append(f"=== {r['resume_id']} ({r['direction']}) ===")
            lines.extend(r["timeline"])
            lines.append("")
        args.timeline.write_text("\n".join(lines), encoding="utf-8")
    print(
        f"[{args.label}] Saved to {args.output} | avg_total={summary['avg_total_ms']/1000:.2f}s "
        f"ev_pass={summary['evidence_item_pass_rate']:.1%} rescue={summary['lenient_rescue_rate']:.1%} "
        f"fail={summary['failure_rate']:.1%}",
        flush=True,
    )


if __name__ == "__main__":
    asyncio.run(main())
