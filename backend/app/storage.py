"""Durable SQLite task/resume storage and shared timestamp/path helpers."""
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

RESTART_ERROR = {"code": "TASK_INTERRUPTED", "message": "服务重启，任务已中断，请重试"}


def data_directory():
    # Relative DATA_DIR values are anchored at the repository, never the shell cwd.
    root = Path(__file__).resolve().parents[2]
    path = Path(os.getenv("DATA_DIR", "backend/data"))
    return path if path.is_absolute() else root / path


def now():
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, directory):
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "uploads").mkdir(exist_ok=True)
        self.path = directory / "app.db"

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=10000")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self):
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=NORMAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS resumes (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, sha256 TEXT NOT NULL UNIQUE,
                    file_path TEXT NOT NULL, source TEXT NOT NULL, text TEXT NOT NULL DEFAULT '',
                    chars INTEGER DEFAULT 0, pages INTEGER DEFAULT 0, provider TEXT DEFAULT '',
                    elapsed_ms INTEGER DEFAULT 0, status TEXT NOT NULL DEFAULT 'parsing',
                    error TEXT, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY, kind TEXT NOT NULL, status TEXT NOT NULL,
                    stage TEXT DEFAULT '', progress INTEGER DEFAULT 0, payload TEXT DEFAULT '{}',
                    result TEXT, error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS llm_cache (
                    key TEXT PRIMARY KEY, result TEXT NOT NULL, created_at TEXT NOT NULL);
            """)
            if "low_conf" not in {row[1] for row in db.execute("PRAGMA table_info(resumes)")}:
                db.execute("ALTER TABLE resumes ADD COLUMN low_conf INTEGER NOT NULL DEFAULT 0")
            if "owner" not in {row[1] for row in db.execute("PRAGMA table_info(resumes)")}:
                # Rebuild to remove the legacy global UNIQUE constraint on sha256.
                db.execute("BEGIN IMMEDIATE")
                db.execute("ALTER TABLE resumes RENAME TO resumes_legacy")
                db.execute("""CREATE TABLE resumes (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, sha256 TEXT NOT NULL,
                    file_path TEXT NOT NULL, source TEXT NOT NULL, text TEXT NOT NULL DEFAULT '',
                    chars INTEGER DEFAULT 0, pages INTEGER DEFAULT 0, provider TEXT DEFAULT '',
                    elapsed_ms INTEGER DEFAULT 0, status TEXT NOT NULL DEFAULT 'parsing',
                    error TEXT, created_at TEXT NOT NULL, low_conf INTEGER NOT NULL DEFAULT 0,
                    owner TEXT)""")
                db.execute("INSERT INTO resumes (id,name,sha256,file_path,source,text,chars,pages,provider,elapsed_ms,status,error,created_at,low_conf) SELECT id,name,sha256,file_path,source,text,chars,pages,provider,elapsed_ms,status,error,created_at,low_conf FROM resumes_legacy")
                db.execute("DROP TABLE resumes_legacy")
            db.execute("CREATE INDEX IF NOT EXISTS resumes_owner_hash ON resumes(owner,sha256)")
            db.execute("CREATE INDEX IF NOT EXISTS tasks_kind_status ON tasks(kind,status)")
        self.interrupt()

    def interrupt(self):
        error = json.dumps(RESTART_ERROR, ensure_ascii=False)
        with self.connect() as db:
            db.execute("UPDATE tasks SET status='failed', stage='任务已中断', error=?, updated_at=? "
                       "WHERE status IN ('queued','running')", (error, now()))
            db.execute("UPDATE resumes SET status='failed', error=? WHERE status='parsing'", (error,))

    def get(self, table, identifier):
        assert table in {"tasks", "resumes"}
        with self.connect() as db:
            row = db.execute(f"SELECT * FROM {table} WHERE id=?", (identifier,)).fetchone()
            return dict(row) if row else None

    def update(self, table, identifier, **fields):
        assert table in {"tasks", "resumes"}
        if table == "tasks":
            fields["updated_at"] = now()
        for key in ("error", "result"):
            if key in fields and fields[key] is not None:
                fields[key] = json.dumps(fields[key], ensure_ascii=False)
        with self.connect() as db:
            db.execute(f"UPDATE {table} SET " + ",".join(f"{key}=?" for key in fields) + " WHERE id=?",
                       [*fields.values(), identifier])

    def grant_guest(self, identifier, resources):
        # Merge under a write transaction so parallel requests cannot lose grants.
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT payload FROM tasks WHERE id=? AND kind='guest_acl'", (identifier,)).fetchone()
            existing = set(json.loads(row["payload"])["resources"]) if row else set()
            payload = json.dumps({"resources": sorted(existing | set(resources))})
            db.execute("INSERT INTO tasks (id,kind,status,payload,created_at,updated_at) VALUES (?,'guest_acl','succeeded',?,?,?) "
                       "ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,updated_at=excluded.updated_at",
                       (identifier, payload, now(), now()))

    def enqueue(self, uploads, owner):
        """Deduplicate only within the current identity, including its legacy grants."""
        task_id = uuid.uuid4().hex
        ids = []
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            acl = db.execute("SELECT payload FROM tasks WHERE id=? AND kind='guest_acl'", (owner,)).fetchone()
            owned = set(json.loads(acl["payload"]).get("resources", [])) if acl else set()
            for upload in uploads:
                candidates = db.execute("SELECT id,status,owner FROM resumes WHERE sha256=?", (upload["sha256"],)).fetchall()
                existing = next((row for row in candidates if row["owner"] == owner or (row["owner"] is None and row["id"] in owned)), None)
                if existing:
                    resume_id = existing["id"]
                    # Failed rows may be retried after OCR is enabled or service restarts.
                    if existing["status"] == "failed":
                        db.execute("UPDATE resumes SET status='parsing',error=NULL WHERE id=?", (resume_id,))
                else:
                    resume_id = uuid.uuid4().hex
                    final = self.directory / "uploads" / resume_id
                    upload["path"].replace(final)
                    db.execute("INSERT INTO resumes (id,name,sha256,file_path,source,created_at,owner) VALUES (?,?,?,?,?,?,?)",
                               (resume_id, upload["name"], upload["sha256"], str(final), upload["kind"], now(), owner))
                if resume_id not in ids:
                    ids.append(resume_id)
            db.execute("INSERT INTO tasks (id,kind,status,stage,payload,created_at,updated_at) "
                       "VALUES (?,'ingest','queued','等待解析',?,?,?)",
                       (task_id, json.dumps({"resume_ids": ids}), now(), now()))
            owned.update(ids)
            owned.add(task_id)
            acl_payload = json.dumps({"resources": sorted(owned)})
            db.execute("INSERT INTO tasks (id,kind,status,payload,created_at,updated_at) VALUES (?,'guest_acl','succeeded',?,?,?) "
                       "ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,updated_at=excluded.updated_at",
                       (owner, acl_payload, now(), now()))
        return task_id
