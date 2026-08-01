"""Persistent session store backed by SQLite (stdlib `sqlite3`).

Connections are short-lived per operation to avoid sharing a single connection
across threads (FastMCP serves tools concurrently). WAL mode is enabled to
allow concurrent readers while a writer holds the database briefly.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable


_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    job_id            TEXT PRIMARY KEY,
    agent             TEXT NOT NULL,
    task              TEXT NOT NULL,
    worktree          TEXT NOT NULL,
    log_file          TEXT NOT NULL,
    pid               INTEGER,
    cmd               TEXT,
    max_turns         INTEGER,
    status            TEXT NOT NULL,
    pending_question  TEXT,
    answer            TEXT,
    answer_consumed   INTEGER NOT NULL DEFAULT 0,
    result            TEXT,
    cost_tier         TEXT,
    created_at        TEXT NOT NULL,
    finished_at       TEXT
);
"""


def _now() -> str:
    return datetime.now().isoformat()


class SessionStore:
    """SQLite-backed registry of Nuttyum jobs.

    The store keeps every job's state on disk so the bridge can be restarted
    without losing history. Live ``subprocess.Popen`` objects are kept in
    memory by the server; only the PID is persisted here.
    """

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        # Serialize writers to keep transactions short and avoid SQLITE_BUSY.
        self._write_lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA busy_timeout=30000;")
        except sqlite3.OperationalError:
            pass
        return conn

    def _init_db(self) -> None:
        with self._write_lock:
            conn = self._connect()
            try:
                # isolation_level=None => autocommit; executescript handles its own commit.
                conn.executescript(_SCHEMA)
            finally:
                conn.close()

    # -- job lifecycle -----------------------------------------------------

    def create_job(self, job: dict[str, Any]) -> None:
        """Insert a new job row."""
        with self._write_lock:
            conn = self._connect()
            try:
                conn.execute(
                    """INSERT INTO jobs
                       (job_id, agent, task, worktree, log_file, pid, cmd,
                        max_turns, status, cost_tier, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        job["job_id"],
                        job["agent"],
                        job["task"],
                        job["worktree"],
                        job["log_file"],
                        job.get("pid"),
                        job.get("cmd"),
                        job.get("max_turns"),
                        job.get("status", "running"),
                        job.get("cost_tier"),
                        job.get("created_at", _now()),
                    ),
                )
            finally:
                conn.close()

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def list_jobs(self) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM jobs ORDER BY created_at DESC"
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def update_status(self, job_id: str, status: str, finished_at: str | None = None) -> None:
        with self._write_lock:
            conn = self._connect()
            try:
                if finished_at is not None:
                    conn.execute(
                        "UPDATE jobs SET status = ?, finished_at = ? WHERE job_id = ?",
                        (status, finished_at, job_id),
                    )
                else:
                    conn.execute(
                        "UPDATE jobs SET status = ? WHERE job_id = ?",
                        (status, job_id),
                    )
            finally:
                conn.close()

    def set_result(self, job_id: str, result: str, status: str = "completed") -> None:
        with self._write_lock:
            conn = self._connect()
            try:
                conn.execute(
                    "UPDATE jobs SET result = ?, status = ?, finished_at = ? WHERE job_id = ?",
                    (result, status, _now(), job_id),
                )
            finally:
                conn.close()

    def set_pid(self, job_id: str, pid: int) -> None:
        with self._write_lock:
            conn = self._connect()
            try:
                conn.execute(
                    "UPDATE jobs SET pid = ? WHERE job_id = ?", (pid, job_id)
                )
            finally:
                conn.close()

    # -- raise hand / answer flow -----------------------------------------

    def raise_hand(self, job_id: str, question: str) -> None:
        with self._write_lock:
            conn = self._connect()
            try:
                conn.execute(
                    """UPDATE jobs
                       SET pending_question = ?, answer = NULL, answer_consumed = 0
                       WHERE job_id = ?""",
                    (question, job_id),
                )
            finally:
                conn.close()

    def answer(self, job_id: str, answer_text: str) -> None:
        with self._write_lock:
            conn = self._connect()
            try:
                conn.execute(
                    """UPDATE jobs
                       SET answer = ?, answer_consumed = 0, pending_question = NULL
                       WHERE job_id = ?""",
                    (answer_text, job_id),
                )
            finally:
                conn.close()

    def get_answer(self, job_id: str) -> dict[str, Any]:
        """Read and consume the Core's answer (one-shot)."""
        with self._write_lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT answer FROM jobs WHERE job_id = ?", (job_id,)
                ).fetchone()
                if row is None:
                    return {"answer": "", "status": "job not found"}
                answer = row["answer"]
                if answer is None:
                    return {"answer": "", "status": "waiting"}
                conn.execute(
                    "UPDATE jobs SET answer = NULL, answer_consumed = 1 WHERE job_id = ?",
                    (job_id,),
                )
                return {"answer": answer, "status": "answered"}
            finally:
                conn.close()

    def pending_question(self, job_id: str) -> str | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT pending_question FROM jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
            return row["pending_question"] if row else None
        finally:
            conn.close()

    # -- reconciliation on startup ----------------------------------------

    def reconcile(self, alive_pids: Iterable[int]) -> dict[str, list[str]]:
        """Mark jobs whose PID is no longer alive as failed/unknown.

        Returns a dict with ``failed`` and ``unknown`` lists of job_ids.
        Jobs whose status is already terminal (completed/failed/cancelled/unknown)
        are left untouched.
        """
        alive = set(alive_pids)
        failed: list[str] = []
        unknown: list[str] = []
        terminal = {"completed", "failed", "cancelled", "unknown"}
        with self._write_lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT job_id, pid, status FROM jobs WHERE status NOT IN (?, ?, ?, ?)",
                    tuple(terminal),
                ).fetchall()
                for r in rows:
                    pid = r["pid"]
                    if pid is None or pid not in alive:
                        conn.execute(
                            "UPDATE jobs SET status = 'failed', finished_at = ? WHERE job_id = ?",
                            (_now(), r["job_id"]),
                        )
                        failed.append(r["job_id"])
                    else:
                        # PID still alive but we cannot reattach the Popen safely.
                        conn.execute(
                            "UPDATE jobs SET status = 'unknown' WHERE job_id = ?",
                            (r["job_id"],),
                        )
                        unknown.append(r["job_id"])
            finally:
                conn.close()
        return {"failed": failed, "unknown": unknown}

    def summary(self) -> dict[str, Any]:
        conn = self._connect()
        try:
            rows = conn.execute(
                """SELECT agent, status, COUNT(*) as n,
                          AVG(CASE WHEN finished_at IS NOT NULL
                              THEN (julianday(finished_at) - julianday(created_at)) * 86400
                              ELSE NULL END) as avg_seconds
                   FROM jobs GROUP BY agent, status"""
            ).fetchall()
            by_agent: dict[str, dict[str, Any]] = {}
            for r in rows:
                a = by_agent.setdefault(r["agent"], {"total": 0, "completed": 0, "failed": 0})
                a["total"] += r["n"]
                if r["status"] == "completed":
                    a["completed"] += r["n"]
                elif r["status"] == "failed":
                    a["failed"] += r["n"]
                if r["avg_seconds"] is not None:
                    a.setdefault("avg_seconds", []).append(r["avg_seconds"])
            for a in by_agent.values():
                rates = a.pop("avg_seconds", [])
                a["avg_seconds"] = sum(rates) / len(rates) if rates else None
                a["success_rate"] = a["completed"] / a["total"] if a["total"] else 0.0
            return {"by_agent": by_agent}
        finally:
            conn.close()
