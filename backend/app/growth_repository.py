"""Persistence for growth reports using existing task rows and interview access rules."""

import json
import hashlib
import time
import uuid

from app.history_repository import HistoryRepository
from app.storage import now

LEASE_SECONDS = 240


class GrowthRepository:
    def __init__(self, store):
        self.store = store
        self.history = HistoryRepository(store)

    def interview(self, owner, interview_id):
        found = self.history.detail(owner, "interview", interview_id)
        return found[0] if found else None

    def pending_automatic(self):
        with self.store.connect() as db:
            rows = db.execute("SELECT i.* FROM interviews i LEFT JOIN tasks t ON t.id='growth-report:' || i.id "
                              "WHERE json_extract(i.state,'$.status')='completed' "
                              "AND json_extract(i.state,'$.deep_report_auto')=1 AND (t.id IS NULL OR "
                              "(t.kind='growth_report' AND json_extract(t.payload,'$.status') IN ('queued','running') "
                              "AND COALESCE(json_extract(t.payload,'$.lease_until'),0)<=?))", (time.time(),)).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def key(interview_id):
        return "growth-report:" + interview_id

    def get(self, interview_id):
        with self.store.connect() as db:
            row = db.execute("SELECT payload,result,error FROM tasks WHERE id=? AND kind='growth_report'",
                             (self.key(interview_id),)).fetchone()
        if not row:
            return None
        payload = json.loads(row["payload"])
        if payload["status"] in {"queued", "running"} and payload.get("lease_until", 0) <= time.time():
            payload["status"] = "failed"
            payload["error"] = "生成中断或超时，请重试"
        return {"status": payload["status"], "report": json.loads(row["result"]) if row["result"] else None,
                "error": payload.get("error")}

    def claim(self, interview_id, *, automatic=False):
        """Atomically create or reclaim a lease; successful reports are immutable."""
        key, token, timestamp = self.key(interview_id), uuid.uuid4().hex, time.time()
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT kind,payload,result FROM tasks WHERE id=?", (key,)).fetchone()
            if row:
                if row["kind"] != "growth_report":
                    raise ValueError("task identifier conflict")
                state = json.loads(row["payload"])
                if automatic and state["status"] not in {"queued", "running"}:
                    return None
                if row["result"] or (state["status"] in {"queued", "running"} and state.get("lease_until", 0) > timestamp):
                    return None
            state = {"status": "queued", "lease_until": timestamp + LEASE_SECONDS, "token": token}
            if row:
                db.execute("UPDATE tasks SET payload=?,error=NULL,updated_at=? WHERE id=?",
                           (json.dumps(state), now(), key))
            else:
                db.execute("INSERT INTO tasks (id,kind,status,payload,created_at,updated_at) VALUES (?,?,'succeeded',?,?,?)",
                           (key, "growth_report", json.dumps(state), now(), now()))
        return token

    def mark_running(self, interview_id, token):
        key = self.key(interview_id)
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT payload FROM tasks WHERE id=? AND kind='growth_report'", (key,)).fetchone()
            if not row:
                return False
            state = json.loads(row["payload"])
            if state.get("token") != token:
                return False
            state["status"] = "running"
            db.execute("UPDATE tasks SET payload=?,updated_at=? WHERE id=?",
                       (json.dumps(state), now(), key))
        return True

    def finish(self, interview_id, token, report=None, error=None):
        key = self.key(interview_id)
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT payload,result FROM tasks WHERE id=? AND kind='growth_report'", (key,)).fetchone()
            if not row or row["result"]:
                return False
            state = json.loads(row["payload"])
            if state.get("token") != token:
                return False
            state = {"status": "succeeded" if report is not None else "failed"}
            if report is None:
                state["error"] = error or "复盘生成失败，请稍后重试"
            db.execute("UPDATE tasks SET payload=?,result=?,updated_at=? WHERE id=?",
                       (json.dumps(state, ensure_ascii=False),
                        json.dumps(report, ensure_ascii=False) if report is not None else None, now(), key))
        return True

    def direction(self, interview_id, direction):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT result FROM tasks WHERE id=? AND kind='growth_report'", (self.key(interview_id),)).fetchone()
            if not row or not row["result"]:
                return False
            report = json.loads(row["result"])
            report["job_direction"] = direction
            db.execute("UPDATE tasks SET result=?,updated_at=? WHERE id=?",
                       (json.dumps(report, ensure_ascii=False), now(), self.key(interview_id)))
        return True

    def goal(self, owner, goal=None):
        identifier = "growth-goal:" + hashlib.sha256(owner.encode()).hexdigest()
        with self.store.connect() as db:
            if goal is None:
                row = db.execute("SELECT payload FROM tasks WHERE id=? AND kind='growth_goal'", (identifier,)).fetchone()
                return json.loads(row["payload"])["goal"] if row else "auto"
            payload = json.dumps({"goal": goal})
            db.execute("INSERT INTO tasks (id,kind,status,payload,created_at,updated_at) VALUES (?,'growth_goal','succeeded',?,?,?) "
                       "ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,updated_at=excluded.updated_at",
                       (identifier, payload, now(), now()))
        return goal

    def create_practice(self, owner, interview_id, dimension, question):
        identifier = uuid.uuid4().hex
        data = {"owner": owner, "interview_id": interview_id, "dimension": dimension,
                "question": question, "answer": None, "feedback": None, "created_at": now()}
        with self.store.connect() as db:
            db.execute("INSERT INTO tasks (id,kind,status,payload,created_at,updated_at) VALUES (?,'growth_practice','succeeded',?,?,?)",
                       (identifier, json.dumps(data, ensure_ascii=False), now(), now()))
        return identifier, data

    def practice(self, owner, identifier):
        with self.store.connect() as db:
            row = db.execute("SELECT payload FROM tasks WHERE id=? AND kind='growth_practice'", (identifier,)).fetchone()
        data = json.loads(row["payload"]) if row else None
        return data if data and data.get("owner") == owner else None

    def practices(self, owner):
        with self.store.connect() as db:
            rows = db.execute("SELECT id,payload FROM tasks WHERE kind='growth_practice' AND json_extract(payload,'$.owner')=? ORDER BY created_at DESC,id DESC", (owner,)).fetchall()
        return [(row["id"], json.loads(row["payload"])) for row in rows]

    def claim_practice(self, owner, identifier, answer):
        token = uuid.uuid4().hex
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT payload FROM tasks WHERE id=? AND kind='growth_practice'", (identifier,)).fetchone()
            data = json.loads(row["payload"]) if row else None
            if not data or data.get("owner") != owner:
                return "missing", None
            if data.get("feedback"):
                return ("done" if data["answer"] == answer else "conflict"), data
            if data.get("lease_until", 0) > time.time():
                return "busy", data
            data.update(token=token, lease_until=time.time() + LEASE_SECONDS)
            db.execute("UPDATE tasks SET payload=?,updated_at=? WHERE id=?", (json.dumps(data, ensure_ascii=False), now(), identifier))
        return token, data

    def finish_practice(self, owner, identifier, token, answer, feedback):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT payload FROM tasks WHERE id=? AND kind='growth_practice'", (identifier,)).fetchone()
            data = json.loads(row["payload"]) if row else None
            if not data or data.get("owner") != owner or data.get("token") != token:
                return None
            data.pop("token", None)
            data.pop("lease_until", None)
            if feedback is not None:
                data.update(answer=answer, feedback=feedback)
            db.execute("UPDATE tasks SET payload=?,updated_at=? WHERE id=?", (json.dumps(data, ensure_ascii=False), now(), identifier))
        return data
