import json
import sqlite3
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from app.growth_repository import GrowthRepository


class MemoryStore:
    def __init__(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.execute("CREATE TABLE tasks (id TEXT PRIMARY KEY,kind TEXT,status TEXT,payload TEXT,result TEXT,error TEXT,created_at TEXT,updated_at TEXT)")
        self.db.execute("CREATE TABLE interviews (id TEXT PRIMARY KEY,state TEXT)")
        self.db.commit()

    @contextmanager
    def connect(self):
        with self.db:
            yield self.db


class GrowthRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.store = MemoryStore()
        self.repo = GrowthRepository(self.store)

    def tearDown(self):
        self.store.db.close()

    def test_claim_deduplicates_and_preserves_success(self):
        first = self.repo.claim("a")
        self.assertIsNotNone(first)
        self.assertIsNone(self.repo.claim("a"))
        self.assertFalse(self.repo.finish("a", "wrong", {"score": 0}))
        self.assertTrue(self.repo.finish("a", first, {"score": 87}))
        self.assertIsNone(self.repo.claim("a"))
        self.assertEqual(self.repo.get("a")["report"], {"score": 87})

    def test_expired_lease_can_be_reclaimed_old_worker_cannot_overwrite(self):
        with patch("app.growth_repository.time.time", return_value=100):
            old = self.repo.claim("a")
        with patch("app.growth_repository.time.time", return_value=500):
            self.assertEqual(self.repo.get("a")["status"], "failed")
            new = self.repo.claim("a")
            self.assertFalse(self.repo.finish("a", old, {"old": True}))
            self.assertTrue(self.repo.finish("a", new, {"new": True}))
        self.assertEqual(self.repo.get("a")["report"], {"new": True})

    def test_failure_can_be_retried(self):
        token = self.repo.claim("a")
        self.assertTrue(self.repo.finish("a", token))
        self.assertEqual(self.repo.get("a")["status"], "failed")
        self.assertIsNone(self.repo.claim("a", automatic=True))
        self.assertIsNotNone(self.repo.claim("a"))

    def test_automatic_recovery_finds_missing_and_expired_but_not_failed(self):
        with self.store.connect() as db:
            state = json.dumps({"status": "completed", "deep_report_auto": True})
            for identifier in ("missing", "running", "failed"):
                db.execute("INSERT INTO interviews (id,state) VALUES (?,?)", (identifier, state))
        with patch("app.growth_repository.time.time", return_value=100):
            self.repo.claim("running")
            token = self.repo.claim("failed")
            self.repo.finish("failed", token)
        with patch("app.growth_repository.time.time", return_value=500):
            self.assertEqual({row["id"] for row in self.repo.pending_automatic()}, {"missing", "running"})
            self.assertIsNotNone(self.repo.claim("running", automatic=True))


if __name__ == "__main__":
    unittest.main()
