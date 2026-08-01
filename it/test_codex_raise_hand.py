"""Integration test: Codex raises hand, Core answers, Codex continues."""

from __future__ import annotations

from pathlib import Path

from ithelpers import IntegrationTestCase


class TestCodexRaiseHand(IntegrationTestCase):
    require_agents = ["codex"]

    async def test_codex_asks_then_creates_file(self) -> None:
        result = await self.delegate(
            "codex",
            "You must ask the Core agent what filename to use before creating any file. "
            "Call nuttyum_raise_hand with job_id and the question: what filename should I create? "
            "Then poll nuttyum_get_answer until you get the answer. "
            "Then create that file with the content codex-handshake. "
            "Then call nuttyum_done.",
        )
        job_id = result["job_id"]

        question = await self.wait_question(job_id, timeout=90)
        self.assertIn("filename", question.lower())

        await self.answer(job_id, "Create a file named it_codex_handshake.txt")

        final = await self.wait_done(job_id, timeout=120)
        self.assertEqual(final["status"], "completed")
        self.assertIsNotNone(final["result"], "Codex did not call nuttyum_done")

        marker = Path(final["worktree"]) / "it_codex_handshake.txt"
        self.assertTrue(marker.exists(), f"file not created: {marker}")
        self.assertEqual(marker.read_text().strip(), "codex-handshake")
