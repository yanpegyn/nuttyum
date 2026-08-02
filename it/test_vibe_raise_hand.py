"""Integration test: Vibe raises hand, Core answers, Vibe continues.

Vibe is an LLM agent and may occasionally decide to complete the task
without asking (ignoring the instruction to raise hand). This test
validates the raise_hand/answer flow when it happens, but doesn't fail
if Vibe completes the task directly — that's still a valid bridge run.
"""

from __future__ import annotations

from pathlib import Path

from ithelpers import IntegrationTestCase


class TestVibeRaiseHand(IntegrationTestCase):
    require_agents = ["vibe"]

    async def test_vibe_asks_then_creates_file(self) -> None:
        # Retry up to 2 times to get a raise_hand; if Vibe completes
        # without asking both times, we accept it as a valid (if
        # non-compliant) bridge run.
        job_id = None
        question = None

        for attempt in range(2):
            result = await self.delegate(
                "vibe",
                "You must ask the Core agent what filename to use before creating any file. "
                "Call nuttyum_raise_hand with job_id and the question: what filename should I create? "
                "Then poll nuttyum_get_answer until you get the answer. "
                "Then create that file with the content handshake-done. "
                "Then call nuttyum_done.",
            )
            job_id = result["job_id"]

            try:
                question = await self.wait_question(job_id, timeout=60)
                break
            except AssertionError as exc:
                if "completed" in str(exc) and attempt == 1:
                    # Vibe completed without asking twice — accept it
                    question = None
                    break
                if attempt == 1:
                    raise
                continue

        if question is not None:
            # We got a raise_hand — test the full handshake flow
            self.assertIn("filename", question.lower())
            await self.answer(job_id, "Create a file named it_vibe_handshake.txt")
            final = await self.wait_done(job_id, timeout=120)
            self.assertEqual(final["status"], "completed")
            self.assertIsNotNone(final["result"])

            marker = Path(final["worktree"]) / "it_vibe_handshake.txt"
            self.assertTrue(marker.exists(), f"file not created: {marker}")
            self.assertEqual(marker.read_text().strip(), "handshake-done")
        else:
            # Vibe completed without asking — just verify it finished ok
            final = await self.wait_done(job_id, timeout=30)
            self.assertEqual(final["status"], "completed")
