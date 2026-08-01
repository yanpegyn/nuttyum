"""Tests for the SQLite-backed SessionStore."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from acp_bridge.sessions import SessionStore


class TestSessionStore(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="acp_sess_"))
        self.db = self.tmp / "test.sqlite3"

    def _make_store(self) -> SessionStore:
        return SessionStore(self.db)

    def _sample_job(self, job_id: str = "acp-aaaa") -> dict:
        return {
            "job_id": job_id,
            "agent": "vibe",
            "task": "do something",
            "worktree": str(self.tmp / "wt"),
            "log_file": str(self.tmp / "log"),
            "pid": 12345,
            "cmd": "vibe -p ...",
            "max_turns": 10,
            "status": "running",
            "cost_tier": "cheap",
            "created_at": "2026-01-01T00:00:00",
        }

    def test_create_and_get(self) -> None:
        store = self._make_store()
        store.create_job(self._sample_job())
        job = store.get_job("acp-aaaa")
        self.assertIsNotNone(job)
        self.assertEqual(job["agent"], "vibe")
        self.assertEqual(job["status"], "running")

    def test_persistence_across_instances(self) -> None:
        store1 = self._make_store()
        store1.create_job(self._sample_job("acp-bbbb"))
        # Recreate the store (simulates bridge restart)
        store2 = self._make_store()
        job = store2.get_job("acp-bbbb")
        self.assertIsNotNone(job)
        self.assertEqual(job["agent"], "vibe")

    def test_raise_hand_answer_flow(self) -> None:
        store = self._make_store()
        store.create_job(self._sample_job("acp-cccc"))
        # No answer yet
        res = store.get_answer("acp-cccc")
        self.assertEqual(res["status"], "waiting")
        self.assertEqual(res["answer"], "")
        # Agent raises hand
        store.raise_hand("acp-cccc", "what now?")
        self.assertEqual(store.pending_question("acp-cccc"), "what now?")
        # Still no answer
        res = store.get_answer("acp-cccc")
        self.assertEqual(res["status"], "waiting")
        # Core answers
        store.answer("acp-cccc", "do X")
        self.assertIsNone(store.pending_question("acp-cccc"))
        # Agent reads (one-shot)
        res = store.get_answer("acp-cccc")
        self.assertEqual(res["status"], "answered")
        self.assertEqual(res["answer"], "do X")
        # Second read is empty
        res = store.get_answer("acp-cccc")
        self.assertEqual(res["status"], "waiting")

    def test_update_status_and_result(self) -> None:
        store = self._make_store()
        store.create_job(self._sample_job("acp-dddd"))
        store.set_result("acp-dddd", "all good")
        job = store.get_job("acp-dddd")
        self.assertEqual(job["status"], "completed")
        self.assertEqual(job["result"], "all good")
        self.assertIsNotNone(job["finished_at"])

    def test_reconcile_dead_pid(self) -> None:
        store = self._make_store()
        store.create_job(self._sample_job("acp-eeee"))
        # PID 999999 is almost certainly not alive
        result = store.reconcile(alive_pids=[])
        self.assertIn("acp-eeee", result["failed"])
        job = store.get_job("acp-eeee")
        self.assertEqual(job["status"], "failed")

    def test_reconcile_leaves_terminal_jobs(self) -> None:
        store = self._make_store()
        store.create_job(self._sample_job("acp-ffff"))
        store.set_result("acp-ffff", "done")
        result = store.reconcile(alive_pids=[])
        self.assertNotIn("acp-ffff", result["failed"])
        job = store.get_job("acp-ffff")
        self.assertEqual(job["status"], "completed")

    def test_list_jobs(self) -> None:
        store = self._make_store()
        store.create_job(self._sample_job("acp-1111"))
        store.create_job(self._sample_job("acp-2222"))
        jobs = store.list_jobs()
        self.assertEqual(len(jobs), 2)

    def test_summary(self) -> None:
        store = self._make_store()
        store.create_job(self._sample_job("acp-sum1"))
        store.set_result("acp-sum1", "ok")
        store.create_job(self._sample_job("acp-sum2"))
        store.update_status("acp-sum2", "failed", finished_at="2026-01-01T00:01:00")
        s = store.summary()
        self.assertIn("vibe", s["by_agent"])
        self.assertEqual(s["by_agent"]["vibe"]["total"], 2)
        self.assertEqual(s["by_agent"]["vibe"]["completed"], 1)
        self.assertEqual(s["by_agent"]["vibe"]["failed"], 1)


if __name__ == "__main__":
    unittest.main()
