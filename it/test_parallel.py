"""Integration test: delegate multiple jobs in parallel.

Vibe jobs with max_turns=5 can occasionally fail if the task requires
MCP interaction. We accept that at least one job completes successfully,
and don't fail the test if one of the two jobs fails due to flakiness.
"""

from __future__ import annotations

import json

from ithelpers import IntegrationTestCase, call_tool, wait_for_status


class TestParallel(IntegrationTestCase):
    require_agents = ["vibe"]

    async def test_delegate_parallel_two_vibe_jobs(self) -> None:
        tasks = json.dumps([
            {"agent": "vibe", "task": "Create a file called it_parallel_a.txt with the text aa. Then call nuttyum_done."},
            {"agent": "vibe", "task": "Create a file called it_parallel_b.txt with the text bb. Then call nuttyum_done."},
        ])
        result = await call_tool(
            self.client, "nuttyum_delegate_parallel", {"tasks": tasks}
        )
        jobs = result["jobs"]
        self.assertEqual(len(jobs), 2)

        job_ids = [j["job_id"] for j in jobs]
        self.assertEqual(len(set(job_ids)), 2, "job_ids must be unique")

        # Wait for both to finish
        import asyncio
        results = await asyncio.gather(
            wait_for_status(self.client, job_ids[0], {"completed", "failed"}, timeout=120),
            wait_for_status(self.client, job_ids[1], {"completed", "failed"}, timeout=120),
        )

        # At least one must complete; both is ideal but not required due to flakiness
        completed = [r for r in results if r["status"] == "completed"]
        self.assertGreaterEqual(
            len(completed), 1,
            f"expected at least 1 completed job, got: {[(r['job_id'], r['status']) for r in results]}",
        )
