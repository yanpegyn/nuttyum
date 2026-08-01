"""Integration test: delegate a simple file-creation task to Codex."""

from __future__ import annotations

from pathlib import Path

from ithelpers import IntegrationTestCase


class TestCodexSimple(IntegrationTestCase):
    require_agents = ["codex"]

    async def test_codex_creates_file_and_calls_done(self) -> None:
        result = await self.delegate(
            "codex",
            "Create a file called it_codex_simple.txt in the worktree with the text "
            "codex-integration-ok. Then call nuttyum_done with a summary.",
        )
        job_id = result["job_id"]
        self.assertEqual(result["status"], "running")
        self.assertEqual(result["cost_tier"], "expensive")

        final = await self.wait_done(job_id, timeout=120)
        self.assertEqual(final["status"], "completed")
        self.assertIsNotNone(final["result"], "Codex did not call nuttyum_done")

        marker = Path(final["worktree"]) / "it_codex_simple.txt"
        self.assertTrue(marker.exists(), f"file not created: {marker}")
        self.assertEqual(marker.read_text().strip(), "codex-integration-ok")
