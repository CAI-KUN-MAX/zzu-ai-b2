"""Reproducible shortlist scoring and bounded reuse of the diagnosis pipeline."""
import asyncio
import contextvars
import json
import logging
import math
import os
import re
import time
import uuid
from collections import Counter

from fastapi import HTTPException

from app import diagnosis_service
from app.diagnosis_service import (
    CLAUSE_SEPARATOR,
    EDUCATION_REQUIREMENT,
    PROMPT_VERSION,
    SYSTEM_PROMPT,
    TERM_IMPLICATIONS,
    cache_get as _cache_get,
    cache_key,
    cache_set as _cache_set,
    keyword_in_text,
    requirement_keywords,
)
from app.schemas import DiagnoseRequest, DiagnoseResponse
from app.storage import now

logger = logging.getLogger(__name__)
report_trace = contextvars.ContextVar("report_trace", default=None)
LLM_ITEM_TIMEOUT = 60
MATCH_TOTAL_TIMEOUT = 165
EDUCATION = ((1, r"高中|中专"), (2, r"大专|专科"), (3, r"本科|学士"),
             (4, r"硕士|研究生"), (5, r"博士"))
EDUCATION_RANK = {"专科": 2, "本科": 3, "硕士": 4, "博士": 5}


# 筛选页把关键词直接展示给 HR：去掉 JD 结构词、通用动词和学历词（学历单独计分），
# 以及超过 6 个字的中文长短语（多为整句片段，如“公司招聘系统后端开发”）
SCREENING_STOP_TERMS = {
    "岗位", "岗位职责", "职责", "任职要求", "职位", "职位描述", "公司", "团队", "实习", "实习生",
    "使用", "编写", "设计", "优化", "查询", "开发", "配合", "能够", "协作", "协作开发", "学习",
    "专业", "学历", "本科", "硕士", "博士", "大专", "专科", "研究生", "学士",
    "一种", "上传", "业务流程", "根据公司", "根据", "业务", "流程", "公司招聘", "相关工作",
    "工作内容", "工作职责", "任职资格", "优先考虑", "具有良好", "以上学历",
    "文档以", "例如", "协助", "根据领导", "领导", "文档", "需求说明", "安排完成",
}

# Explicit equivalents only. The visible canonical term remains tied to the JD;
# matching a term does not establish proficiency or an actual accomplishment.
SKILL_ALIASES = {
    "用户研究": ("用户研究", "user research"),
    "用户访谈": ("用户访谈", "user interview", "user interviews"),
    "可用性测试": ("可用性测试", "usability testing", "usability test"),
    "用户体验设计": ("用户体验设计", "user experience design", "ux design"),
    "聚合酶链式反应": ("聚合酶链式反应", "pcr"),
    "高效液相色谱": ("高效液相色谱", "hplc"),
    "有限元分析": ("有限元分析", "finite element analysis", "fea"),
    "计算机辅助设计": ("计算机辅助设计", "computer aided design", "cad"),
    "结构化查询语言": ("结构化查询语言", "sql"),
    "Spring Boot": ("Spring Boot", "SpringBoot", "Springboot"),
    "Spring MVC": ("Spring MVC", "SpringMVC", "Springmvc"),
    "Vue": ("Vue", "Vue.js", "VueJS"),
    "React": ("React", "React.js", "ReactJS"),
    "MySQL": ("MySQL",),
    "Java": ("Java",),
    "JavaScript": ("JavaScript", "JS"),
    "Go": ("Go", "Golang"),
    "TypeScript": ("TypeScript", "TS"),
    "Kubernetes": ("Kubernetes", "K8s"),
}


_ALIAS_PATTERNS = {
    alias: re.compile(rf"(?<![A-Za-z0-9]){re.escape(alias)}(?![A-Za-z0-9])", re.I)
    for aliases in SKILL_ALIASES.values()
    for alias in aliases
}
_ALIAS_LOWER = {
    canonical: tuple((alias, alias.lower(), _ALIAS_PATTERNS[alias]) for alias in aliases)
    for canonical, aliases in SKILL_ALIASES.items()
}
_MULTIWORD_ALIAS_PATTERNS = {
    alias.casefold(): re.compile(rf"(?<![A-Za-z0-9]){re.escape(alias)}(?![A-Za-z0-9])", re.I)
    for aliases in SKILL_ALIASES.values()
    for alias in aliases
    if " " in alias
}
_EDUCATION_PATTERNS = tuple((rank, re.compile(pattern)) for rank, pattern in EDUCATION)
NEGATION_PREFIX = re.compile(r"(?<!不)(?:没有|缺少|缺乏|不熟悉|不掌握|不会|未使用|未接触|未掌握|未学习|无)")


def contains_alias(text, alias):
    pattern = _ALIAS_PATTERNS.get(alias)
    if pattern is not None:
        return pattern.search(text) is not None
    return re.search(rf"(?<![A-Za-z0-9]){re.escape(alias)}(?![A-Za-z0-9])", text, re.I) is not None


def skill_aliases_in(text):
    text_lower = text.lower()
    return {
        canonical for canonical, entries in _ALIAS_LOWER.items()
        if any(alias_lower in text_lower and pattern.search(text) is not None
               for _, alias_lower, pattern in entries)
    }


def is_screening_term(term):
    if term in {"命令", "方向", "如高", "解决系统高", "信计"} or term in SCREENING_STOP_TERMS:
        return False
    if any(stop in term for stop in SCREENING_STOP_TERMS if len(stop) >= 2):
        return False
    if not term.isascii() and (len(term) < 2 or term in SCREENING_STOP_TERMS):
        return False
    return term.isascii() or len(term) <= 6


def jd_terms(text):
    counts = Counter()
    spelling = {}
    for clause in CLAUSE_SEPARATOR.split(text):
        skills = skill_aliases_in(clause)
        aliases = {alias.casefold() for skill in skills for alias in SKILL_ALIASES[skill]}
        # Prevent the components of an English multiword alias becoming extra,
        # unrelated requirements (e.g. "user" and "research").
        remainder = clause
        for alias in sorted((item for item in aliases if " " in item), key=len, reverse=True):
            pattern = _MULTIWORD_ALIAS_PATTERNS.get(alias)
            if pattern is not None:
                remainder = pattern.sub(" ", remainder)
            else:
                remainder = re.sub(rf"(?<![A-Za-z0-9]){re.escape(alias)}(?![A-Za-z0-9])", " ", remainder, flags=re.I)
        terms = {term for term in requirement_keywords(remainder) if is_screening_term(term)
                 and term.casefold() not in aliases
                 and not any(term in alias or alias in term for alias in aliases if not alias.isascii())}
        terms.update(skills)
        for term in sorted(terms, key=lambda value: (value.casefold(), value)):
            key = term.casefold()
            counts[key] += 1
            spelling.setdefault(key, term)
    return [spelling[key] for key in sorted(counts, key=lambda key: (-counts[key], key))[:40]]


def education_score(jd, resume, required_education=None, *, actual_education=None):
    if required_education is not None:
        if required_education == "不限":
            return 100
        required = [EDUCATION_RANK[required_education]]
    else:
        if not EDUCATION_REQUIREMENT.search(jd):
            return 100
        required = [rank for rank, pattern in _EDUCATION_PATTERNS if pattern.search(jd)]
    if not required:
        # Certificates/subject requirements cannot be ranked as academic degrees.
        return 100
    actual = (actual_education if actual_education is not None
              else [rank for rank, pattern in _EDUCATION_PATTERNS if pattern.search(resume)])
    if not actual:
        return 60
    gap = min(required) - max(actual)
    return 100 if gap <= 0 else 60 if gap == 1 else 30


def profile2gram(text):
    normalized = re.sub(r"\s+", "", text.casefold())
    return Counter(normalized[index:index + 2] for index in range(len(normalized) - 1))


def profile_sum_sq(profile):
    return sum(value * value for value in profile.values())


def cosine(left, right, *, left_sum_sq=None, right_sum_sq=None):
    lsq = profile_sum_sq(left) if left_sum_sq is None else left_sum_sq
    rsq = profile_sum_sq(right) if right_sum_sq is None else right_sum_sq
    denominator = math.sqrt(lsq * rsq)
    if not denominator:
        return 0
    if len(left) <= len(right):
        dot = sum(value * right.get(key, 0) for key, value in left.items())
    else:
        dot = sum(value * left.get(key, 0) for key, value in right.items())
    return dot / denominator


def level_fields(score):
    level = "high" if score >= 80 else "medium" if score >= 60 else "low"
    return {"level": level, "level_label": {"high": "强匹配", "medium": "较匹配", "low": "存在缺口"}[level]}


# OCR 常把同一行的英文词连在一起，如 “PythonFastAPIMySQLGitDocker”。
# 只把“够长且大小写多次切换”的英文串当作粘连串，避免 JavaScript 误命中 Java。
GLUED_RUN = re.compile(r"[A-Za-z0-9+#.]{15,}")
CASE_SWITCH = re.compile(r"[a-z0-9][A-Z]|[A-Z]{2}[a-z]")


def glued_runs(text):
    return [run for run in GLUED_RUN.findall(text) if len(CASE_SWITCH.findall(run)) >= 3]


def build_resume_context(text):
    profile = profile2gram(text)
    return {
        "text": text,
        "text_lower": text.lower(),
        "has_negation": NEGATION_PREFIX.search(text) is not None,
        "runs": glued_runs(text),
        "profile": profile,
        "profile_sum_sq": profile_sum_sq(profile),
        "actual_education": [rank for rank, pattern in _EDUCATION_PATTERNS if pattern.search(text)],
        "term_cache": {},
    }


def _canonical_skill(term):
    folded = term.casefold().replace(" ", "")
    for canonical, aliases in SKILL_ALIASES.items():
        names = (canonical, *aliases)
        if any(folded == alias.casefold().replace(" ", "") for alias in names):
            return canonical
    return term


def reconcile_keyword_lists(matched, missing):
    """Drop junk fragments and never list a matched skill as missing."""
    clean_matched, seen = [], set()
    for term in matched:
        if term not in SKILL_ALIASES and not is_screening_term(term):
            continue
        key = _canonical_skill(term).casefold()
        if key in seen:
            continue
        seen.add(key)
        clean_matched.append(term)
    clean_missing = []
    for term in missing:
        if term not in SKILL_ALIASES and not is_screening_term(term):
            continue
        key = _canonical_skill(term).casefold()
        if key in seen:
            continue
        seen.add(key)
        clean_missing.append(term)
    return clean_matched, clean_missing


def keyword_in_resume(term, text, runs, *, text_lower=None, has_negation=None):
    canonical = _canonical_skill(term)
    candidates = set(SKILL_ALIASES.get(canonical, SKILL_ALIASES.get(term, (term,))))
    candidates.add(term)
    candidates.update(TERM_IMPLICATIONS.get(term.lower(), set()))
    candidates.update(TERM_IMPLICATIONS.get(canonical.lower(), set()))
    if text_lower is None:
        text_lower = text.lower()
    present = [candidate for candidate in candidates if candidate.lower() in text_lower]
    if not present:
        return False
    # Suppress only simple direct negatives. Preserve later affirmative mentions;
    # complex grammar and the separate character-similarity score remain uncertain.
    positive_text = text
    if has_negation is None:
        has_negation = NEGATION_PREFIX.search(text) is not None
    if has_negation:
        for candidate in sorted(present, key=len, reverse=True):
            pattern = (rf"(?<!不)(?:没有|缺少|缺乏|不熟悉|不掌握|不会|未使用|未接触|未掌握|未学习|无)"
                       rf"\s*(?:使用|学习|接触)?\s*(?<![A-Za-z0-9]){re.escape(candidate)}(?![A-Za-z0-9])")
            positive_text = re.sub(pattern, " ", positive_text, flags=re.I)
    aliases = SKILL_ALIASES.get(canonical) or SKILL_ALIASES.get(term)
    if aliases and any(contains_alias(positive_text, alias) for alias in aliases):
        return True
    if any(keyword_in_text(candidate, positive_text) for candidate in candidates):
        return True
    # 粘连串里按原大小写精确查找，至少 3 个字符，减少误命中
    if len(term) >= 3 and term.isascii():
        active_runs = runs if positive_text is text else glued_runs(positive_text)
        return any(term in run for run in active_runs)
    return False


def score_resume(jd, row, terms, jd_profile, required_education=None, *, resume_ctx=None, jd_sum_sq=None):
    text = row["text"]
    if resume_ctx is not None:
        runs = resume_ctx["runs"]
        text_lower = resume_ctx["text_lower"]
        has_negation = resume_ctx["has_negation"]
        term_cache = resume_ctx["term_cache"]
        matched = []
        missing = []
        for term in terms:
            hit = term_cache.get(term)
            if hit is None:
                hit = keyword_in_resume(term, text, runs, text_lower=text_lower, has_negation=has_negation)
                term_cache[term] = hit
            if hit:
                matched.append(term)
            else:
                missing.append(term)
        similarity = cosine(jd_profile, resume_ctx["profile"],
                            left_sum_sq=jd_sum_sq, right_sum_sq=resume_ctx["profile_sum_sq"]) * 100
        education = education_score(jd, text, required_education, actual_education=resume_ctx["actual_education"])
    else:
        runs = glued_runs(text)
        text_lower = text.lower()
        has_negation = NEGATION_PREFIX.search(text) is not None
        matched = [term for term in terms
                   if keyword_in_resume(term, text, runs, text_lower=text_lower, has_negation=has_negation)]
        missing = [term for term in terms if term not in matched]
        similarity = cosine(jd_profile, profile2gram(text), left_sum_sq=jd_sum_sq) * 100
        education = education_score(jd, text, required_education)
    matched, missing = reconcile_keyword_lists(matched, missing)
    skill = min(1, len(matched) / min(max(len(terms), 1), 15)) * 100
    score = round(.55 * skill + .30 * similarity + .15 * education)
    return dict(resume_id=row["id"], name=row["name"], score=score, **level_fields(score),
                stage1_score=score, matched=matched, missing=missing, reason=None, degraded=True,
                subscores=[dict(key=key, label=label, score=round(value), weight=weight) for key, label, value, weight in (
                    ("skill_match", "技能关键词匹配", skill, .55),
                    ("text_similarity", "文本相似度", similarity, .30),
                    ("education_match", "学历匹配", education, .15))])


def ranked(items):
    return sorted(items, key=lambda item: (-item["score"], item["resume_id"]))


def score_batch(jd, rows):
    terms, jd_profile = jd_terms(jd), profile2gram(jd)
    return ranked([score_resume(jd, row, terms, jd_profile) for row in rows])


class LlmError(Exception):
    pass


async def run_diagnose(resume, jd):
    try:
        async with asyncio.timeout(LLM_ITEM_TIMEOUT):
            return await diagnosis_service.diagnose(DiagnoseRequest(resume_text=resume, jd_text=jd))
    except HTTPException as exc:
        if exc.status_code == 500 and isinstance(exc.__context__, (ValueError, KeyError, TypeError)):
            raise LlmError("diagnose_invalid_output") from None
        raise LlmError(f"diagnose_http_{exc.status_code}") from None
    except TimeoutError:
        raise LlmError("diagnose_timeout") from None


class MatchJobs:
    def __init__(self, store):
        self.store = store
        self.jobs = set()
        self.llm_gate = asyncio.Semaphore(max(1, min(8, int(os.getenv("MATCH_CONCURRENCY", "5")))))
        self.embed_gate = asyncio.Semaphore(4)
        self.task_gate = asyncio.Semaphore(2)
        self.inflight = {}

    def enqueue(self, jd, rows):
        identifier = uuid.uuid4().hex
        with self.store.connect() as db:
            # Raw JD is request-scoped; persist IDs/results, not another JD entity.
            db.execute("INSERT INTO tasks (id,kind,status,stage,payload,created_at,updated_at) "
                       "VALUES (?,'match','queued','等待匹配',?,?,?)",
                       (identifier, json.dumps({"resume_ids": [row["id"] for row in rows]}), now(), now()))
        task = asyncio.create_task(self.run(identifier, jd, rows))
        self.jobs.add(task)
        task.add_done_callback(self.jobs.discard)
        return identifier

    async def close(self):
        tasks = list(self.jobs)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def cache_get(self, key):
        return _cache_get(self.store, key)

    async def shared_report_for(self, resume, jd):
        # Share work across job-ranking requests; cancellation of one caller
        # must not cancel another caller's report. Last waiter cancels the work.
        key = cache_key(resume, jd)
        entry = self.inflight.get(key)
        if entry is None:
            entry = {"task": asyncio.create_task(self.report_for(resume, jd)), "waiters": 0}
            self.inflight[key] = entry
        entry["waiters"] += 1
        try:
            return await asyncio.shield(entry["task"])
        finally:
            entry["waiters"] -= 1
            if not entry["waiters"]:
                if self.inflight.get(key) is entry:
                    self.inflight.pop(key)
                if not entry["task"].done():
                    entry["task"].cancel()
                await asyncio.gather(entry["task"], return_exceptions=True)

    async def report_for(self, resume, jd, *, fresh=False):
        key = cache_key(resume, jd)
        cached = None if fresh else self.cache_get(key)
        if cached:
            return cached
        started = time.monotonic()
        phase = "gate_wait"
        try:
            async with self.llm_gate:
                cached = None if fresh else self.cache_get(key)
                if cached:
                    return cached
                phase = "diagnose"
                report = DiagnoseResponse.model_validate(await run_diagnose(resume, jd))
                if report.meta.mode == "llm":
                    _cache_set(self.store, key, report)
                return report
        except asyncio.CancelledError:
            trace = report_trace.get()
            if trace:
                logger.warning("job report interrupted task_id=%s job_id=%s phase=%s elapsed_ms=%s",
                               trace[0], trace[1], phase, int((time.monotonic() - started) * 1000))
            raise
        except LlmError as exc:
            trace = report_trace.get()
            if trace and str(exc) in {"diagnose_timeout", "diagnose_http_504"}:
                logger.warning("job report timeout task_id=%s job_id=%s phase=%s elapsed_ms=%s",
                               trace[0], trace[1], phase, int((time.monotonic() - started) * 1000))
            raise

    async def run(self, identifier, jd, rows):
        async with self.task_gate:
            try:
                self.store.update("tasks", identifier, status="running", stage="基础评分", progress=5)
                # Long extracted documents must not block polling or diagnosis.
                items = await asyncio.to_thread(score_batch, jd, rows)
                self.store.update("tasks", identifier, result=items, stage="基础评分完成", progress=25)
                by_id = {row["id"]: row for row in rows}
                top_k = max(0, min(8, int(os.getenv("MATCH_LLM_TOP_K", "8"))))
                selected = items[:top_k]
                completed = 0

                async def refine(item):
                    nonlocal completed
                    try:
                        report = await self.report_for(by_id[item["resume_id"]]["text"], jd)
                        final = round(.35 * item["stage1_score"] + .65 * report.overall_score)
                        item.update(score=final, **level_fields(final), degraded=False,
                                    reason=report.summary, report=report.model_dump())
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        # A failed/oversized/short input affects only its own AI report.
                        logger.warning("match degraded task_id=%s resume_id=%s category=%s", identifier,
                                       item["resume_id"], type(exc).__name__)
                    completed += 1
                    self.store.update("tasks", identifier, result=ranked(items),
                                      stage=f"深度分析 {completed}/{len(selected)}",
                                      progress=25 + int(70 * completed / max(1, len(selected))))

                if selected:
                    try:
                        # Keep worst-case analysis bounded even when all model calls stall.
                        async with asyncio.timeout(MATCH_TOTAL_TIMEOUT):
                            async with asyncio.TaskGroup() as group:
                                for item in selected:
                                    group.create_task(refine(item))
                    except TimeoutError:
                        logger.warning("match time budget exhausted task_id=%s", identifier)
                self.store.update("tasks", identifier, status="succeeded", stage="匹配完成", progress=100,
                                  result=ranked(items), error=None)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("match task failed task_id=%s", identifier)
                self.store.update("tasks", identifier, status="failed", stage="匹配失败", error={
                    "code": "MATCH_FAILED", "message": "匹配暂时失败，请重试"})
