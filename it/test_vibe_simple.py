"""Integration test: delegate a simple file-creation task to Vibe."""

from __future__ import annotations

from pathlib import Path

from ithelpers import IntegrationTestCase


class TestVibeSimple(IntegrationTestCase):
    require_agents = ["vibe"]

    async def test_vibe_creates_file_and_calls_done(self) -> None:
        result = await self.delegate(
            "vibe",
            "Create a file called it_vibe_simple.txt in the worktree with the text "
            "integration-test-ok. Then call nuttyum_done with a summary.",
        )
        job_id = result["job_id"]
        self.assertEqual(result["status"], "running")
        self.assertTrue(result["worktree"])

        final = await self.wait_done(job_id, timeout=120)
        self.assertEqual(final["status"], "completed")
        self.assertIsNotNone(final["result"])

        marker = Path(final["worktree"]) / "it_vibe_simple.txt"
        self.assertTrue(marker.exists(), f"file not created: {marker}")
        self.assertEqual(marker.read_text().strip(), "integration-test-ok")
