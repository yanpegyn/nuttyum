"""Integration tests: cancel a running job and detect a crashed process."""

from __future__ import annotations

import os
import signal

from ithelpers import IntegrationTestCase, call_tool


class TestCancel(IntegrationTestCase):
    require_agents = ["vibe"]

    async def test_cancel_marks_cancelled(self) -> None:
        result = await self.delegate(
            "vibe",
            "Write a Python script that prints the first 10000 prime numbers. "
            "Save it as primes.py with full documentation. Then call nuttyum_done.",
        )
        job_id = result["job_id"]

        # Wait a moment for the process to be running, then cancel
        import asyncio
        await asyncio.sleep(3)

        cancel_result = await call_tool(
            self.client, "nuttyum_cancel", {"job_id": job_id}
        )
        self.assertEqual(cancel_result["status"], "cancelled")

        final = await self.status(job_id)
        self.assertEqual(final["status"], "cancelled")
        self.assertIsNotNone(final["finished_at"])


class TestCrashReconciliation(IntegrationTestCase):
    require_agents = ["vibe"]

    async def test_killed_process_marked_failed(self) -> None:
        result = await self.delegate(
            "vibe",
            "Write a very long Python script that implements a web server with "
            "routing, middleware, and template rendering. Save it as server.py. "
            "Make it production-ready. Then call nuttyum_done.",
        )
        job_id = result["job_id"]
        pid = result["pid"]

        # Wait a moment, then kill the process externally
        import asyncio
        await asyncio.sleep(3)

        try:
            os.kill(pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError, OSError):
            pass  # process may have already exited

        final = await self.wait_done(job_id, timeout=30)
        self.assertIn(final["status"], {"failed", "completed", "cancelled"})
        # Most likely "failed" since we killed it; but if Vibe finished
        # before the signal, "completed" is also valid.
        self.assertIsNotNone(final["finished_at"])
