"""One original resume ranked against immutable catalogue JD snapshots."""
import asyncio
import hashlib
import json
import logging
import os
import re
import time
import uuid
from copy import deepcopy
from datetime import datetime, timezone

from app import matching, job_embedding, skill_evidence
from app.diagnosis_service import MAX_TOTAL_CHARS, MIN_CHARS, SYSTEM_PROMPT
from app.errors import fail, validate_readable_resume
from app.ingestion import clean_text
from app.resume_text import clean_resume_record, normalize_resume_text
from app.hybrid_index import absolute_cosine_score, rrf_fuse
from app.job_repository import test_ready
from app.job_schemas import JobMatchRequest

logger = logging.getLogger(__name__)
SCORING_VERSION = "job-ranking-v14"
SENIOR_TITLE = re.compile(r"高级|资深|专家|架构师|负责人|总监|经理")
YEARS_REQUIRED = re.compile(r"(?:[5-9]|1\d)\s*年|[五六七八九十]\s*年")
CAMPUS_HINT = re.compile(r"应届|校园|校招|实习|在校")
# 单独出现时区分度低；不排除“可用性测试”等具体复合技能。
GENERIC_JOB_TERMS = frozenset({"原型", "文档", "流程", "测试", "验证"})
RECOMMENDATION_RECALL_LIMIT = 20
RECOMMENDATION_RESULT_LIMIT = 20
RECOMMENDATION_LLM_TOP_K_DEFAULT = 5
RECALL_EMBEDDING_TIMEOUT = 8
ITEM_TIMEOUT = 60
TOTAL_TIMEOUT = 165


def ranked(items, *, freeze=False):
    if freeze:
        ordered = sorted(items, key=lambda item: (item.get("rank_index", 10**6), item["job_id"]))
    else:
        ordered = sorted(items, key=lambda item: (item.get("degraded_reason") == "not_selected", -item["score"], item["job_id"]))
    for item in ordered:
        item.setdefault("score_kind", "final" if item.get("analysis_status") == "succeeded" else "estimated")
    return ordered


def final_rank(items):
    ordered = sorted(items, key=lambda item: -item.get("score", -1))
    for index, item in enumerate(ordered):
        item["rank_index"] = index
    return ordered


def freeze_rank(items):
    ordered = ranked(items)
    for index, item in enumerate(ordered):
        item["rank_index"] = index
    return ordered


# Explicit labelled intentions only. Other fields are not interpreted as preferences.
INTENT_FIELDS = re.compile(r"(?:求职意向|意向岗位|期望岗位|目标岗位)(?:[ \t]*[:：][ \t]*|[ \t]+)([^\n\r；;。]{1,80})", re.I)
INTENT_DIRECTIONS = (
    (r"用户体验|交互设计|用户研究|用户洞察|user\s+experience|(?<![a-z])ux(?![a-z])",
     r"用户体验|交互设计|用户研究|用户洞察|人机交互|user\s+experience|(?<![a-z])ux(?![a-z])", False),
    (r"后端|后台开发|服务端", r"后端|后台开发|服务端", False),
    (r"前端|web前端", r"前端", False),
    (r"数据分析|数据分析师", r"数据分析", False),
    (r"产品经理", r"产品经理", False),
    (r"软件测试|测试工程师", r"软件测试|测试工程师", False),
    (r"嵌入式|单片机|驱动开发|固件|(?<![a-z])(?:mcu|bios|bmc)(?![a-z])",
     r"嵌入式|单片机|驱动|固件|(?<![a-z])(?:mcu|bios|bmc)(?![a-z])", False),
    (r"ai应用|大模型应用|智能体|(?<![a-z])(?:llm|agent)(?![a-z])",
     r"ai应用|大模型|智能体|人工智能|(?<![a-z])(?:ai|llm|agent)(?![a-z])", False),
    (r"算法工程师|机器学习|深度学习|计算机视觉|(?<![a-z])(?:cv|nlp)(?![a-z])",
     r"算法|机器学习|深度学习|视觉|(?<![a-z])(?:cv|nlp)(?![a-z])", False),
    (r"财务|会计|审计|税务|总账", r"财务|会计|审计|税务|总账|财会", False),
    (r"机械设计|结构设计|结构工程师|设备工程师|机电", r"机械|结构|设备|工艺|机电", False),
    (r"材料研发|化工研发|电芯研发|新能源材料|高分子", r"材料|化工|化学|电芯|电池|新能源|高分子", False),
    (r"法务|合规|法律|律师|知识产权", r"法务|合规|法律|律师|知识产权", False),
)
_COMPILED_INTENT_DIRECTIONS = tuple(
    (re.compile(intent_pat, re.I), re.compile(job_pat, re.I), search_jd)
    for intent_pat, job_pat, search_jd in INTENT_DIRECTIONS
)


def explicit_intentions(text):
    values = []
    for match in INTENT_FIELDS.finditer(text):
        # A comma may start an unrelated resume section; require subsequent items
        # to look like short job titles rather than treating experience as intent.
        parts = re.split(r"[，,、/|]", match.group(1))
        for index, part in enumerate(parts):
            value = part.strip()
            if index and (len(value) > 12 or re.search(r"参与|负责|项目|经验|熟悉|使用|开展", value)):
                break
            if value and not re.search(r"不考虑|不希望|不要|不求|不做|不是|不想|不从事|不接受|排除|非", value):
                values.append(value)
    return values


def _active_intent_patterns(resume_text):
    intentions = explicit_intentions(resume_text)
    if not intentions:
        return ()
    return tuple(
        (job_pat, search_jd)
        for intent_pat, job_pat, search_jd in _COMPILED_INTENT_DIRECTIONS
        if any(intent_pat.search(value) for value in intentions)
    )


def _intent_bonus_from_patterns(active_patterns, job):
    for job_pat, search_jd in active_patterns:
        source = job["title"] + (" " + job["jd_text"] if search_jd else "")
        if job_pat.search(source):
            return 20
    return 0


# Generic titles that carry no specific track signal on their own.
GENERIC_TITLE_PATTERN = re.compile(
    r"^(?:【[^】]*】|\([^)]*\)|（[^）]*）|\d{2,4}届?(?:校招|秋招|春招|应届生)?[-—\s]*)*"
    r"(?:软件开发工程师|软件研发工程师|开发工程师|研发工程师|软件工程师|技术工程师|系统工程师)"
    r"(?:[（(][^）)]*[）)]|\s*[-—].*)?$",
    re.I,
)


def is_generic_long_jd(job: dict, min_jd_len: int = 3000) -> bool:
    """Return True only when a job has BOTH a generic track-less title AND an overly long JD.

    - Direction-specific titles (matching any INTENT_DIRECTIONS job_pat) are never penalized.
    - Short generic JDs (len(jd_text) <= min_jd_len) are never penalized.
    """
    jd_text = job.get("jd_text") or ""
    if len(jd_text) <= min_jd_len:
        return False
    title = (job.get("title") or "").strip()
    if not title:
        return False
    if any(job_pat.search(title) for _, job_pat, _ in _COMPILED_INTENT_DIRECTIONS):
        return False
    return bool(GENERIC_TITLE_PATTERN.search(title))


def _recommendation_rrf_weights(has_bm25: bool, has_vec: bool) -> list[float]:
    raw = (os.getenv("RECOMMENDATION_RRF_WEIGHTS") or "").strip()
    w_rule, w_bm25, w_vec = 1.0, 1.0, 1.0
    if raw:
        try:
            parts = [float(p.strip()) for p in raw.split(",")]
            if len(parts) == 3 and all(p > 0 for p in parts):
                w_rule, w_bm25, w_vec = parts
        except ValueError:
            pass
    weights = [w_rule]
    if has_bm25:
        weights.append(w_bm25)
    if has_vec:
        weights.append(w_vec)
    return weights


def _generic_long_jd_penalty_config() -> tuple[int, float]:
    try:
        min_len = int(os.getenv("GENERIC_LONG_JD_MIN_LEN", "3000"))
    except ValueError:
        min_len = 3000
    try:
        factor = float(os.getenv("GENERIC_LONG_JD_PENALTY", "1.0"))
    except ValueError:
        factor = 1.0
    if not (0.0 < factor <= 1.0):
        factor = 1.0
    return max(0, min_len), factor


def intent_bonus(resume_text, job):
    return _intent_bonus_from_patterns(_active_intent_patterns(resume_text), job)


def finish_unresolved(items, error):
    finished = datetime.now(timezone.utc)
    for item in items:
        if item["analysis_status"] in {"pending", "running"}:
            elapsed = item.get("analysis_elapsed_ms")
            if elapsed is None and item.get("analysis_started_at"):
                elapsed = max(0, int((finished - datetime.fromisoformat(item["analysis_started_at"])).total_seconds() * 1000))
            item.update(analysis_status="degraded", degraded_reason="batch_timeout" if error == "timeout" else "model_failed",
                        analysis_error=error, analysis_finished_at=finished.isoformat(), analysis_elapsed_ms=elapsed)


_JD_FEATURE_CACHE: dict[str, tuple[list[str], dict[str, int], int]] = {}


def _jd_features(jd: str):
    cached = _JD_FEATURE_CACHE.get(jd)
    if cached is not None:
        return cached
    terms = [term for term in matching.jd_terms(jd) if term not in GENERIC_JOB_TERMS]
    profile = matching.profile2gram(jd)
    sum_sq = matching.profile_sum_sq(profile)
    if len(_JD_FEATURE_CACHE) < 10000:
        _JD_FEATURE_CACHE[jd] = (terms, profile, sum_sq)
    return terms, profile, sum_sq


def base_scores(resume, jobs, recommendation=False):
    resume_ctx = matching.build_resume_context(resume["text"])
    active_intents = _active_intent_patterns(resume["text"]) if recommendation else ()
    items = []
    for job in jobs:
        jd = job["jd_text"]
        terms, profile, sum_sq = _jd_features(jd)
        item = matching.score_resume(
            jd, resume, terms, profile,
            required_education=job["education"],
            resume_ctx=resume_ctx,
            jd_sum_sq=sum_sq,
        )
        bonus = min(100 - item["score"], _intent_bonus_from_patterns(active_intents, job)) if active_intents else 0
        item["score"] += bonus
        item["stage1_score"] = item["score"]
        item.update(matching.level_fields(item["score"]))
        item["intent_bonus"] = bonus
        item.pop("resume_id")
        item.pop("name")
        item.update(rule_score=item["stage1_score"], embedding_similarity=None)
        item.update(job_id=job["job_id"], title=job["title"], analysis_status="pending", degraded_reason=None,
                    score_kind="estimated")
        items.append(item)
    return ranked(items)


def add_skill_assessments(items, resume, jobs_by_id):
    for item in items:
        item["skill_assessments"] = skill_evidence.observations(
            resume, jobs_by_id[item["job_id"]]["jd_text"])


def readable_resume(repository, identifier):
    row = repository.resume(identifier)
    store = getattr(repository, "store", None)
    row = clean_resume_record(row, store)
    if row and row.get("text"):
        row = dict(row)
        row["text"] = clean_text(row["text"])
        row["chars"] = len(row["text"])
    return validate_readable_resume(
        row,
        not_resume_message="文件内容不是可用于岗位匹配的简历，请重新上传",
    )


def apply_lightweight_recommendation_ranking(items, resume_text, bm25_index):
    """Two-stage lightweight ranking (BM25 + vector cosine + skill keyword coverage + education).

    No LLM calls. Preserves intent_bonus and keeps manual-match scoring untouched.
    """
    if not items:
        return items
    candidate_ids = {item["job_id"] for item in items}
    bm25_scores = bm25_index.score(resume_text, candidate_ids) if bm25_index is not None else {}
    if not isinstance(bm25_scores, dict):
        bm25_scores = {}
    max_bm25 = max(bm25_scores.values()) if bm25_scores else 0.0
    for item in items:
        sub_map = {sub["key"]: sub["score"] for sub in item.get("subscores", [])}
        skill_cov = float(sub_map.get("skill_match", item["stage1_score"]))
        edu_score = float(sub_map.get("education_match", 100.0))
        bm25_norm = (100.0 * bm25_scores.get(item["job_id"], 0.0) / max_bm25) if max_bm25 > 0 else 0.0
        emb_sim = item.get("embedding_similarity")
        bonus = int(item.get("intent_bonus", 0) or 0)
        rule_base = max(0.0, float(item.get("rule_score", item["stage1_score"])) - bonus)
        if emb_sim is not None:
            vec_score = absolute_cosine_score(float(emb_sim))
            base = round(0.45 * rule_base + 0.30 * vec_score + 0.25 * bm25_norm)
        elif max_bm25 > 0:
            base = round(0.65 * rule_base + 0.35 * bm25_norm)
        else:
            continue
        score = max(0, min(100, base + round(0.5 * bonus)))
        item["stage1_score"] = score
        item["score"] = score
        item.update(matching.level_fields(score))
    return ranked(items)


CAMPUS_YEARS = re.compile(r"(?<![0-9])(?:[3-9]|1\d|[三四五六七八九十])\s*年(?:以上|及以上)?[^。，；\n]{0,16}(?:经验|工作经历)")
CAMPUS_RESTRICTION = re.compile(r"招聘类型\s*[:：]?\s*(?:社会招聘|社招)|(?:带领|管理|组建)[^。，；\n]{0,8}团队")
GRADUATE_RANGE = re.compile(r"(?<!\d)(20\d{2})\s*届?\s*[-—~至–]\s*(20\d{2})\s*届")
SOCIAL_HINT = re.compile(r"社招|社会招聘|资深|高级|专家")
JAVA_HINT = re.compile(r"Java|后端|后台开发|服务端", re.I)


def resume_is_campus(resume_text):
    resume_ranks = [rank for rank, pattern in matching._EDUCATION_PATTERNS if pattern.search(resume_text)]
    resume_edu = max(resume_ranks) if resume_ranks else 3
    campus = bool(CAMPUS_HINT.search(resume_text) or re.search(r"20\d{2}\s*届", resume_text))
    return campus, resume_edu


def eligible_recommendation(resume_text, job):
    campus, resume_edu = resume_is_campus(resume_text)
    if not campus:
        return True
    required = matching.EDUCATION_RANK.get(job.get("education"), 0)
    requirement = f"{job.get('education_requirement') or ''} {job.get('jd_text') or ''}"
    if required and resume_edu and required - resume_edu >= 1:
        return False
    if resume_edu <= 3 and re.search(r"硕士|研究生|博士", job.get("education_requirement") or "") and "本科" not in (job.get("education_requirement") or ""):
        return False
    title = job.get("title") or ""
    blob = f"{title} {job.get('jd_text') or ''}"
    if SENIOR_TITLE.search(title) or SOCIAL_HINT.search(title) or CAMPUS_YEARS.search(blob):
        return False
    if CAMPUS_RESTRICTION.search(blob):
        return False
    graduate = re.search(r"(20\d{2})\s*届", resume_text)
    years = GRADUATE_RANGE.search(f"{job.get('graduation_year') or ''} {blob}")
    if graduate and years and not int(years[1]) <= int(graduate[1]) <= int(years[2]):
        return False
    if re.search(r"硕士及以上|仅限硕士|硕士以上|博士及以上|仅限博士", requirement) and resume_edu <= 3:
        return False
    return True


def apply_campus_preference(items, resume_text, jobs_by_id):
    """Keep entry/campus roles ahead of master-only or senior openings for student resumes."""
    campus, resume_edu = resume_is_campus(resume_text)
    if not campus:
        return items
    kept = []
    java_resume = bool(re.search(r"Java", resume_text))
    for item in items:
        job = jobs_by_id.get(item["job_id"]) or {}
        if not eligible_recommendation(resume_text, job):
            continue
        bonus = 0
        if java_resume and JAVA_HINT.search(f"{job.get('title', '')} {job.get('jd_text', '')[:120]}"):
            bonus = 8
        if bonus:
            score = min(100, item["score"] + bonus)
            item["score"] = score
            item["stage1_score"] = score
            item.update(matching.level_fields(score))
        kept.append(item)
    return ranked(kept)


def resume_reason_fact(resume_text):
    for line in (resume_text or "").splitlines():
        if re.search(r"实习|项目|320\s*ms|45\s*ms|40\+", line) and len(line.strip()) >= 8:
            if re.search(r"求职意向|期望城市|城市[:：]", line):
                continue
            clause = re.split(r"[。；;]", line.strip())[0]
            if 8 <= len(clause) <= 60:
                return clause
    return ""


def public_match_reason(item, job, resume_text=""):
    matched = [term for term in (item.get("matched") or []) if term][:3]
    title = (job or {}).get("title") or item.get("title") or "该岗位"
    skills = "、".join(matched) if matched else "现有经历"
    fact = resume_reason_fact(resume_text)
    label = "综合匹配度" if item.get("score_kind") == "final" else "预估分"
    if fact:
        return f"{title} 与简历中的{skills}及「{fact}」较为契合，{label}为 {item['score']} 分。"
    return f"{title} 与简历中的{skills}较为契合，{label}为 {item['score']} 分。"


class JobMatchService:
    def __init__(self, repository, match_jobs):
        self.repository = repository
        self.match_jobs = match_jobs
        self.jobs = set()
        self._resume_vec_cache: dict[tuple[str, str, int], list[float]] = {}

    def _cache_resume_vec(self, text: str, vec: list[float]) -> None:
        key = (hashlib.sha256(text.encode("utf-8")).hexdigest(), job_embedding.MODEL, job_embedding.DIMENSIONS)
        if len(self._resume_vec_cache) >= 128:
            self._resume_vec_cache.pop(next(iter(self._resume_vec_cache)))
        self._resume_vec_cache[key] = vec

    def _get_cached_resume_vec(self, text: str) -> list[float] | None:
        key = (hashlib.sha256(text.encode("utf-8")).hexdigest(), job_embedding.MODEL, job_embedding.DIMENSIONS)
        return self._resume_vec_cache.get(key)

    def create(self, payload, *, recommendation=False, owner=None):
        if not payload.resume_id.strip() or not payload.job_ids or any(not i.strip() for i in payload.job_ids):
            fail(400, "INVALID_INPUT", "请选择一份简历和至少一个岗位")
        if len(payload.job_ids) > 50:
            fail(400, "TOO_MANY_JOBS", "每次最多匹配 50 个岗位")
        row = readable_resume(self.repository, payload.resume_id)
        jobs = []
        for identifier in sorted(set(payload.job_ids)):
            job = self.repository.jobs.get(identifier)
            if job is None:
                fail(404, "JOB_NOT_FOUND", "岗位不存在")
            if job.application_status != "open" and not (job.application_status == "unverified" and test_ready(job)):
                fail(409, "JOB_NOT_OPEN", "岗位已关闭或岗位信息不完整")
            job_dict_fn = getattr(self.repository, "job_dict", None)
            jobs.append(job_dict_fn(identifier) if job_dict_fn else job.model_dump(mode="json"))
        default_top_k = max(0, min(8, int(os.getenv("MATCH_LLM_TOP_K", "8"))))
        rec_top_k_env = os.getenv("RECOMMENDATION_LLM_TOP_K")
        if recommendation:
            if rec_top_k_env is not None and rec_top_k_env.strip():
                top_k = max(0, min(8, int(rec_top_k_env)))
            else:
                top_k = min(default_top_k, RECOMMENDATION_LLM_TOP_K_DEFAULT)
        else:
            top_k = default_top_k
        # Snapshots are deliberately stored, unlike the older HR-facing match task.
        snapshot = dict(owner=owner, resume_id=row["id"], resume_text=row["text"], jobs=jobs,
                        recommendation=recommendation,
                        **({"recommendation_result_limit": RECOMMENDATION_RESULT_LIMIT} if recommendation else {}),
                        scoring_version=SCORING_VERSION, prompt_version=matching.PROMPT_VERSION,
                        system_prompt_hash=hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest(),
                        top_k=top_k,
                        embedding_enabled=os.getenv("JOB_EMBEDDING_ENABLED", "false").lower() == "true",
                        embedding_model=job_embedding.MODEL,
                        embedding_dimensions=job_embedding.DIMENSIONS,
                        mock_mode=os.getenv("MOCK_MODE", "false").lower() == "true")
        identifier, created = self.repository.create_or_reuse(snapshot)
        if created:
            task = asyncio.create_task(self.run(identifier, snapshot))
            self.jobs.add(task)
            task.add_done_callback(self.jobs.discard)
        return {"task_id": identifier}

    async def recommend(self, payload, *, owner=None):
        if not payload.resume_id.strip() or (payload.city is not None and not payload.city.strip()):
            fail(400, "INVALID_INPUT", "请选择一份简历并填写有效的意向城市")
        row = readable_resume(self.repository, payload.resume_id)
        candidates = self.repository.recommendation_candidates(payload.category, payload.city.strip() if payload.city else None)
        if not candidates:
            fail(404, "NO_RECOMMENDABLE_JOBS", "没有符合意向的岗位，请调整筛选条件")
        job_dict_fn = getattr(self.repository, "job_dict", None)
        jobs = [
            job_dict_fn(job.job_id) if (job_dict_fn and hasattr(job, "job_id")) else job.model_dump(mode="json")
            for job in candidates
        ]
        jobs = [job for job in jobs if eligible_recommendation(row["text"], job)]
        if not jobs:
            fail(404, "NO_RECOMMENDABLE_JOBS", "没有符合意向的岗位，请调整筛选条件")
        scored = await asyncio.to_thread(base_scores, dict(id=row["id"], name="", text=row["text"]), jobs, True)
        selected_ids = [item["job_id"] for item in scored[:RECOMMENDATION_RECALL_LIMIT]]
        if len(scored) > RECOMMENDATION_RECALL_LIMIT and os.getenv("HYBRID_RECALL_ENABLED", "true").lower() == "true":
            bm25_index = getattr(self.repository, "bm25_index", None)
            if bm25_index is not None:
                candidate_id_set = {item["job_id"] for item in scored}
                rankings = [[item["job_id"] for item in scored]]
                bm25_scores = await asyncio.to_thread(bm25_index.score, row["text"], candidate_id_set)
                if bm25_scores:
                    bm25_rank = [jid for jid, _ in sorted(bm25_scores.items(), key=lambda kv: (-kv[1], kv[0]))]
                    rankings.append(bm25_rank)
                vector_index = getattr(self.repository, "vector_index", None)
                if (
                    os.getenv("JOB_EMBEDDING_ENABLED", "false").lower() == "true"
                    and vector_index is not None
                    and getattr(vector_index, "available", False)
                ):
                    try:
                        resume_vec = self._get_cached_resume_vec(row["text"])
                        if resume_vec is None:
                            recall_gate = getattr(self.match_jobs, "embed_gate", None) or self.match_jobs.llm_gate
                            resume_vec = await job_embedding.embed_single(
                                row["text"], recall_gate, timeout=RECALL_EMBEDDING_TIMEOUT
                            )
                            self._cache_resume_vec(row["text"], resume_vec)
                        vec_hits = await asyncio.to_thread(vector_index.search, resume_vec, candidate_id_set, 60)
                        if vec_hits:
                            rankings.append([jid for jid, _ in vec_hits])
                    except job_embedding.EmbeddingError:
                        pass
                if len(rankings) > 1:
                    has_bm25 = bool(bm25_scores)
                    has_vec = len(rankings) == (3 if has_bm25 else 2)
                    weights = _recommendation_rrf_weights(has_bm25=has_bm25, has_vec=has_vec)
                    fused = rrf_fuse(rankings, weights=weights)
                    min_jd_len, penalty_factor = _generic_long_jd_penalty_config()
                    if penalty_factor < 1.0:
                        jobs_by_id = {j["job_id"]: j for j in jobs}
                        for jid in list(fused.keys()):
                            job = jobs_by_id.get(jid)
                            if job is not None and is_generic_long_jd(job, min_jd_len=min_jd_len):
                                fused[jid] *= penalty_factor
                    score_by_id = {item["job_id"]: item["stage1_score"] for item in scored}
                    selected_ids = sorted(
                        candidate_id_set,
                        key=lambda jid: (-fused.get(jid, 0.0), -score_by_id.get(jid, 0), jid),
                    )[:RECOMMENDATION_RECALL_LIMIT]
        return self.create(JobMatchRequest(resume_id=payload.resume_id, job_ids=selected_ids),
                           recommendation=True, owner=owner)

    def task(self, identifier):
        task = self.repository.task(identifier)
        if task is None:
            fail(404, "TASK_NOT_FOUND", "岗位匹配任务不存在")
        return task

    def result(self, identifier):
        task = self.task(identifier)
        error = json.loads(task["error"]) if task["error"] else None
        snapshot = json.loads(task["payload"])
        items = json.loads(task["result"]) if task["result"] else []
        if task["status"] == "succeeded":
            items = final_rank(items)
        for item in items:
            for skill in item.get("skill_assessments", []):
                skill["resume_evidence"] = [normalize_resume_text(x) for x in skill["resume_evidence"]]
                if skill.get("demonstrated_evidence"):
                    skill["demonstrated_evidence"] = normalize_resume_text(skill["demonstrated_evidence"])
        selected = [item for item in items if item.get("degraded_reason") not in {"not_selected", "ai_disabled"}]
        completed = sum(item["analysis_status"] in {"succeeded", "degraded"} for item in selected)
        return dict(status=task["status"], stage=task["stage"], progress=task["progress"],
                    analysis_completed=completed, analysis_total=len(selected),
                    analysis_started_at=snapshot.get("analysis_started_at"),
                    embedding_status=snapshot.get("embedding_status", "pending" if snapshot.get("embedding_enabled") else ("disabled" if "embedding_enabled" in snapshot else "unknown")),
                    embedding_error=snapshot.get("embedding_error"),
                    error=error.get("message") if isinstance(error, dict) else error,
                    error_code=error.get("code") if isinstance(error, dict) else None,
                    items=items[:RECOMMENDATION_RESULT_LIMIT] if snapshot.get("recommendation") else items)

    def context(self, identifier, job_id):
        snapshot = json.loads(self.task(identifier)["payload"])
        job = next((job for job in snapshot["jobs"] if job["job_id"] == job_id), None)
        if job is None:
            fail(404, "JOB_NOT_FOUND", "岗位不属于此匹配任务")
        row = readable_resume(self.repository, snapshot["resume_id"])
        # Interview creation rereads this ID; detect drift instead of silently mixing originals.
        if row["text"] != clean_text(normalize_resume_text(snapshot["resume_text"])):
            fail(409, "RESUME_CHANGED", "原简历内容已变化，请重新创建岗位匹配")
        return dict(resume_id=snapshot["resume_id"], job_id=job_id,
                    diagnose_request=dict(resume_text=row["text"], jd_text=job["jd_text"]),
                    interview_request=dict(resume_id=snapshot["resume_id"], jd_text=job["jd_text"]))

    async def close(self):
        tasks = list(self.jobs)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def retry_item(self, identifier, job_id, *, owner=None, use_cache=False):
        original = self.task(identifier)
        snapshot = json.loads(original["payload"])
        if snapshot.get("owner") != owner:
            fail(404, "TASK_NOT_FOUND", "岗位匹配任务不存在")
        self.context(identifier, job_id)
        item = next((i for i in json.loads(original["result"] or "[]") if i["job_id"] == job_id), None)
        if original["status"] in {"queued", "running"}:
            if not (use_cache and item is not None and item.get("degraded_reason") == "not_selected"):
                fail(409, "TASK_RUNNING", "原分析尚未结束，请等待当前分析完成")
        if item is None:
            fail(409, "RESULT_NOT_READY", "岗位基础评分尚未生成，请重新匹配")
        job = next(j for j in snapshot["jobs"] if j["job_id"] == job_id)
        snapshot = {**snapshot, "jobs": [job], "recommendation": False, "top_k": 1,
                    "recommendation_result_limit": 1, "retry_nonce": uuid.uuid4().hex,
                    "retry_item": item, "retry_parent_id": identifier, "fresh_analysis": not use_cache}
        new_id, _ = self.repository.create_or_reuse(snapshot)
        task = asyncio.create_task(self.run(new_id, snapshot))
        self.jobs.add(task)
        task.add_done_callback(self.jobs.discard)
        return {"task_id": new_id}

    async def run(self, identifier, snapshot):
        items = []
        async with self.match_jobs.task_gate:
            try:
                self.repository.update(identifier, status="running", stage="基础评分", progress=5)
                async with asyncio.timeout(TOTAL_TIMEOUT):
                    row = dict(id=snapshot["resume_id"], name="", text=snapshot["resume_text"])
                    items = await asyncio.to_thread(base_scores, row, snapshot["jobs"], snapshot.get("recommendation", False))
                    if snapshot.get("retry_item"):
                        item = deepcopy(snapshot["retry_item"])
                        item.update(score=item["stage1_score"], **matching.level_fields(item["stage1_score"]),
                                    report=None, reason=None, degraded=True, degraded_reason=None,
                                    analysis_status="pending", analysis_error=None,
                                    analysis_started_at=None, analysis_finished_at=None, analysis_elapsed_ms=None)
                        items = [item]
                    jobs_by_id = {job["job_id"]: job for job in snapshot["jobs"]}
                    embedding_status = snapshot.get("embedding_status", "disabled") if snapshot.get("retry_item") else "disabled"
                    embedding_error = snapshot.get("embedding_error") if snapshot.get("retry_item") else None
                    if snapshot.get("embedding_enabled") and not snapshot.get("retry_item"):
                        self.repository.update(identifier, stage="语义匹配", progress=10)
                        try:
                            vector_index = getattr(self.repository, "vector_index", None)
                            cached_rvec = self._get_cached_resume_vec(row["text"])
                            can_use_cached = (
                                cached_rvec is not None
                                and vector_index is not None
                                and getattr(vector_index, "available", False)
                                and all(vector_index.get_vector(j["job_id"], j["jd_text"]) is not None for j in snapshot["jobs"])
                            )
                            if can_use_cached:
                                values = [
                                    max(-1.0, min(1.0, float(sum(a * b for a, b in zip(cached_rvec, vector_index.get_vector(j["job_id"], j["jd_text"]))))))
                                    for j in snapshot["jobs"]
                                ]
                            else:
                                embed_gate = getattr(self.match_jobs, "embed_gate", None) or self.match_jobs.llm_gate
                                values = await job_embedding.similarities(
                                    row["text"], snapshot["jobs"], embed_gate, vector_index=vector_index
                                )
                            job_embedding.apply(items, snapshot["jobs"], values)
                            for item in items:
                                item.update(matching.level_fields(item["score"]))
                            items = ranked(items)
                            embedding_status = "succeeded"
                        except job_embedding.EmbeddingError as exc:
                            embedding_status, embedding_error = "degraded", str(exc)
                    if snapshot.get("recommendation") and not snapshot.get("retry_item"):
                        bm25_index = getattr(self.repository, "bm25_index", None)
                        items = await asyncio.to_thread(
                            apply_lightweight_recommendation_ranking, items, row["text"], bm25_index
                        )
                        items = apply_campus_preference(items, row["text"], jobs_by_id={job["job_id"]: job for job in snapshot["jobs"]})
                    payload = {**json.loads(self.repository.task(identifier)["payload"]),
                               "embedding_status": embedding_status, "embedding_error": embedding_error}
                    self.repository.update(identifier, payload=payload)
                    if snapshot.get("recommendation_result_limit"):
                        items = items[:snapshot["recommendation_result_limit"]]
                    items = freeze_rank(items)
                    await asyncio.to_thread(add_skill_assessments, items, row["text"], jobs_by_id)
                    by_id = jobs_by_id
                    top_k = snapshot["top_k"]
                    selected = items[:top_k]
                    for item in items[top_k:]:
                        item.update(analysis_status="degraded", degraded_reason="not_selected" if top_k else "ai_disabled")
                        if snapshot.get("recommendation") and not item.get("reason"):
                            item["reason"] = public_match_reason(item, jobs_by_id.get(item["job_id"]), row["text"])
                    if selected:
                        payload = {**json.loads(self.repository.task(identifier)["payload"]),
                                   "analysis_started_at": datetime.now(timezone.utc).isoformat()}
                        self.repository.update(identifier, payload=payload)
                    self.repository.update(identifier, result=items,
                                           stage=f"深度分析 0/{len(selected)}" if selected else "基础评分完成",
                                           progress=25)
                    completed = 0

                    async def refine(item):
                        nonlocal completed
                        jd = by_id[item["job_id"]]["jd_text"]
                        text = row["text"]
                        reason = None
                        started = time.monotonic()
                        item["analysis_started_at"] = datetime.now(timezone.utc).isoformat()
                        item["analysis_error"] = None
                        item["analysis_status"] = "running"
                        self.repository.update(identifier, result=ranked(items, freeze=True))
                        try:
                            if min(len(text.strip()), len(jd.strip())) < MIN_CHARS:
                                reason = "input_too_short"
                            elif len(text.strip()) + len(jd.strip()) > MAX_TOTAL_CHARS:
                                reason = "input_too_long"
                            else:
                                trace_token = matching.report_trace.set((identifier, item["job_id"]))
                                try:
                                    async with asyncio.timeout(ITEM_TIMEOUT):
                                        if snapshot.get("fresh_analysis"):
                                            report = await self.match_jobs.report_for(text, jd, fresh=True)
                                        else:
                                            report = await self.match_jobs.shared_report_for(text, jd)
                                finally:
                                    matching.report_trace.reset(trace_token)
                                if report.meta.mode != "llm":
                                    reason = "mock_report"
                                else:
                                    report = skill_evidence.reconcile_job_report(report, item["skill_assessments"])
                                    skill_evidence.validate_job_report(report, item["skill_assessments"])
                                    score = round(.35 * item["stage1_score"] + .65 * report.overall_score)
                                    report.summary = (
                                        f"依据简历原文与岗位要求分析，综合匹配度为 {score} 分；"
                                        "技能证据请结合原文核对。"
                                    )
                                    item.update(score=score, score_kind="final", **matching.level_fields(score), degraded=False,
                                                reason=public_match_reason({**item, "score": score, "score_kind": "final"},
                                                                           by_id.get(item["job_id"]), text),
                                                report=report.model_dump(),
                                                analysis_status="succeeded")
                        except asyncio.CancelledError:
                            raise
                        except TimeoutError:
                            reason = "item_timeout"
                            item["analysis_error"] = "timeout"
                        except matching.LlmError as exc:
                            reason = "item_timeout" if str(exc) in {"diagnose_timeout", "diagnose_http_504"} else "model_failed"
                            item["analysis_error"] = ("timeout" if reason == "item_timeout" else
                                                      "invalid_output" if str(exc) == "diagnose_invalid_output" else "service_unavailable")
                        except skill_evidence.InconsistentSkillReport:
                            logger.warning("job report failed consistency check task_id=%s job_id=%s",
                                           identifier, item["job_id"])
                            reason = "model_failed"
                            item["analysis_error"] = "inconsistent_evidence"
                        except Exception:
                            reason = "model_failed"
                            item["analysis_error"] = "unknown"
                        finally:
                            item["analysis_finished_at"] = datetime.now(timezone.utc).isoformat()
                            item["analysis_elapsed_ms"] = max(0, int((time.monotonic() - started) * 1000))
                        if reason:
                            item.update(analysis_status="degraded", degraded_reason=reason)
                            if reason == "item_timeout":
                                logger.warning("job analysis timeout task_id=%s job_id=%s reason=%s",
                                               identifier, item["job_id"], reason)
                        completed += 1
                        self.repository.update(identifier, result=ranked(items, freeze=True),
                                               stage=f"深度分析 {completed}/{len(selected)}",
                                               progress=25 + int(70 * completed / max(1, len(selected))))

                    async with asyncio.TaskGroup() as group:
                        for item in selected:
                            group.create_task(refine(item))
            except TimeoutError:
                if not items:
                    self.repository.update(identifier, status="failed", stage="基础评分超时",
                                           error={"code": "JOB_MATCH_TIMEOUT", "message": "基础评分超时，请重试"})
                    return
                finish_unresolved(items, "timeout")
                self.repository.update(identifier, status="failed", stage="深度分析超时",
                                       result=ranked(items, freeze=True),
                                       error={"code": "JOB_MATCH_TIMEOUT", "message": "岗位深度分析超时，请重试"})
                return
            except asyncio.CancelledError:
                finish_unresolved(items, "service_unavailable")
                self.repository.update(identifier, status="failed", stage="任务已中断",
                                       result=ranked(items, freeze=True),
                                       error={"code": "TASK_INTERRUPTED", "message": "服务重启，任务已中断，请重试"})
                raise
            except Exception as exc:
                finish_unresolved(items, "unknown")
                logger.error("job match failed task_id=%s category=%s", identifier, type(exc).__name__)
                self.repository.update(identifier, status="failed", stage="岗位匹配失败",
                                       result=ranked(items, freeze=True),
                                       error={"code": "JOB_MATCH_FAILED", "message": "岗位匹配暂时失败，请重试"})
                return
            self.repository.update(identifier, status="succeeded", stage="岗位匹配完成", progress=100,
                                   result=final_rank(items), error=None)
            if snapshot.get("retry_parent_id") and items:
                parent = self.repository.task(snapshot["retry_parent_id"])
                if parent and parent["status"] in {"running", "succeeded", "failed"}:
                    previous = json.loads(parent["result"] or "[]")
                    merged = [items[0] if i["job_id"] == items[0]["job_id"] else i for i in previous]
                    self.repository.update(snapshot["retry_parent_id"], result=final_rank(merged))
