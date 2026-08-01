"""Integration test: delegate a job, then merge its branch into main."""

from __future__ import annotations

import subprocess
from pathlib import Path

from ithelpers import IntegrationTestCase, call_tool

ROOT = Path(__file__).resolve().parent.parent


class TestMerge(IntegrationTestCase):
    require_agents = ["vibe"]

    async def test_merge_job_branch_into_main(self) -> None:
        result = await self.delegate(
            "vibe",
            "Create a file called it_merge_target.txt with the text merged-ok. "
            "Then call nuttyum_done.",
        )
        job_id = result["job_id"]
        final = await self.wait_done(job_id, timeout=120)
        self.assertEqual(final["status"], "completed")

        # Verify the file exists in the worktree
        marker = Path(final["worktree"]) / "it_merge_target.txt"
        self.assertTrue(marker.exists())
        self.assertEqual(marker.read_text().strip(), "merged-ok")

        # Merge the branch into main
        merge_result = await call_tool(
            self.client, "nuttyum_merge", {"job_id": job_id, "target_branch": "main"}
        )
        self.assertTrue(merge_result["ok"], f"merge failed: {merge_result}")

        # Verify the file now exists in the main worktree (root)
        main_marker = ROOT / "it_merge_target.txt"
        self.assertTrue(main_marker.exists(), "file not found in main after merge")
        self.assertEqual(main_marker.read_text().strip(), "merged-ok")

        # Clean up: remove the merged file from main so it doesn't interfere with other tests
        main_marker.unlink()
        subprocess.run(
            ["git", "add", "-A", "it_merge_target.txt"],
            cwd=ROOT, capture_output=True,
        )
        subprocess.run(
            ["git", "commit", "-m", "test cleanup: remove it_merge_target.txt"],
            cwd=ROOT, capture_output=True,
        )
