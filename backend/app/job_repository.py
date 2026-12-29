"""Catalogue and task persistence; no schema changes or source-data writes."""
import hashlib
import json
import sqlite3
import uuid
from pathlib import Path

from app.hybrid_index import BM25Index, DEFAULT_VECTOR_PREFIX, PersistentVectorIndex
from app.job_sanitize import normalize_cities, normalize_city, sanitize_job_dict
from app.job_schemas import Job
from app.storage import now

CATALOGUE_PATH = Path(__file__).resolve().parents[1] / "catalogue" / "jobs.v1.json"


def test_ready(job):
    jd = job.jd_text.strip()
    return (job.application_status in {"open", "unverified"} and len(jd) >= 80
            and "岗位职责：" in jd and "任职要求：" in jd)


class JobRepository:
    def __init__(self, store, path=CATALOGUE_PATH):
        self.store = store
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        self.version = data["version"]
        jobs = [Job.model_validate(item) for item in data["items"]]
        self.jobs = {job.job_id: job for job in jobs}
        if len(self.jobs) != len(jobs):
            raise ValueError("duplicate catalogue job_id")
        # 启动期预计算序列化字典与标准化城市集合，避免 3,000+ 岗位推荐时重复 model_dump 与字符串处理
        self.job_dicts = {job.job_id: sanitize_job_dict(job.model_dump(mode="json")) for job in jobs}
        self._normalized_cities = {
            job.job_id: set(normalize_cities(job.cities))
            for job in jobs
        }
        self.public_jobs = {
            job_id: Job.model_validate(data) for job_id, data in self.job_dicts.items()
        }
        self.bm25_index = BM25Index.build({
            job.job_id: f"{job.title}\n{job.company}\n{job.jd_text}"
            for job in jobs
        })
        self.vector_index = (
            PersistentVectorIndex.load(DEFAULT_VECTOR_PREFIX)
            if Path(path).resolve() == CATALOGUE_PATH.resolve()
            else PersistentVectorIndex()
        )
        self._fingerprints = {}

    def job_dict(self, job_id):
        cached = self.job_dicts.get(job_id)
        if cached is not None:
            return cached
        job = self.jobs.get(job_id)
        return sanitize_job_dict(job.model_dump(mode="json")) if job is not None else None

    def public_job(self, job_id):
        cached = getattr(self, "public_jobs", {}).get(job_id)
        if cached is not None:
            return cached
        job = self.jobs.get(job_id)
        return Job.model_validate(sanitize_job_dict(job.model_dump(mode="json"))) if job is not None else None

    def list(self, category=None, education=None, application_status=None, page=1, page_size=20):
        items = sorted((job for job in self.jobs.values()
                        if (category is None or job.category == category)
                        and (education is None or job.education == education)
                        and ((job.application_status == "open" or test_ready(job)) if application_status is None
                             else job.application_status == application_status)),
                       key=lambda job: job.job_id)
        page_items = [self.public_job(job.job_id) or Job.model_validate(sanitize_job_dict(job.model_dump(mode="json")))
                      for job in items[(page - 1) * page_size:page * page_size]]
        return dict(catalogue_version=self.version, total=len(items), page=page, page_size=page_size,
                    items=page_items)

    def testing_pool(self, category=None, education=None, page=1, page_size=20):
        items = sorted((job for job in self.jobs.values()
                        if test_ready(job) and (category is None or job.category == category)
                        and (education is None or job.education == education)),
                       key=lambda job: job.job_id)
        page_items = [self.public_job(job.job_id) or Job.model_validate(sanitize_job_dict(job.model_dump(mode="json")))
                      for job in items[(page - 1) * page_size:page * page_size]]
        return dict(catalogue_version=self.version, total=len(items), page=page, page_size=page_size,
                    items=page_items)

    def recommendation_candidates(self, category=None, city=None):
        target_city = normalize_city(city) if city else None
        return [job for job in self.jobs.values()
                if (job.application_status == "open" or test_ready(job))
                and (category is None or job.category == category)
                and (target_city is None or city in job.cities or target_city in self._normalized_cities.get(job.job_id, ()))]

    def resume(self, identifier):
        from app.resume_text import clean_resume_record
        return clean_resume_record(self.store.get("resumes", identifier), self.store)

    def task(self, identifier):
        task = self.store.get("tasks", identifier)
        return task if task and task["kind"] == "job_match" else None

    def create_or_reuse(self, payload):
        canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        fingerprint = hashlib.sha256(canonical.encode()).hexdigest()
        payload = {**payload, "fingerprint": fingerprint}
        # Atomic even when two requests arrive together. No new tables required.
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            cached_id = self._fingerprints.get(fingerprint)
            if cached_id:
                row = db.execute(
                    "SELECT id,status,payload FROM tasks WHERE id=? AND kind='job_match'",
                    (cached_id,),
                ).fetchone()
                if row and row["status"] in {"queued", "running", "succeeded"}:
                    existing = json.loads(row["payload"])
                    if existing.get("fingerprint") == fingerprint and existing.get("embedding_status") != "degraded":
                        return row["id"], False
                self._fingerprints.pop(fingerprint, None)
            try:
                rows = db.execute(
                    "SELECT id,payload FROM tasks WHERE kind='job_match' "
                    "AND status IN ('queued','running','succeeded') "
                    "AND json_extract(payload, '$.fingerprint') = ?",
                    (fingerprint,),
                )
            except sqlite3.OperationalError:
                rows = db.execute(
                    "SELECT id,payload FROM tasks WHERE kind='job_match' "
                    "AND status IN ('queued','running','succeeded')"
                )
            for row in rows:
                existing = json.loads(row["payload"])
                if existing.get("fingerprint") == fingerprint and existing.get("embedding_status") != "degraded":
                    self._fingerprints[fingerprint] = row["id"]
                    return row["id"], False
            identifier = uuid.uuid4().hex
            db.execute("INSERT INTO tasks (id,kind,status,stage,payload,created_at,updated_at) "
                       "VALUES (?,'job_match','queued','等待岗位匹配',?,?,?)",
                       (identifier, json.dumps(payload, ensure_ascii=False), now(), now()))
            self._fingerprints[fingerprint] = identifier
        return identifier, True

    def update(self, identifier, **fields):
        if "payload" in fields:
            fields["payload"] = json.dumps(fields["payload"], ensure_ascii=False)
        self.store.update("tasks", identifier, **fields)
