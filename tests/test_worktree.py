"""Tests for worktree creation and cleanup."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from nuttyum import worktree as wt


def _init_repo(path: Path) -> None:
    subprocess.run(["git", "init"], cwd=path, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=path, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=path, capture_output=True)
    (path / "README.md").write_text("# test\n")
    subprocess.run(["git", "add", "-A"], cwd=path, capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=path, capture_output=True, check=True)
    # ensure main branch
    subprocess.run(["git", "branch", "-M", "main"], cwd=path, capture_output=True, check=False)


class TestWorktree(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="nuttyum_test_"))
        _init_repo(self.tmp)
        self.worktrees_dir = self.tmp / ".worktrees"
        self.worktrees_dir.mkdir(exist_ok=True)

    def test_create_worktree(self) -> None:
        wt_path = wt.create_worktree(self.tmp, self.worktrees_dir, "nuttyum-test1")
        self.assertTrue(wt_path.exists())
        self.assertTrue((wt_path / ".git").exists())

    def test_remove_worktree(self) -> None:
        wt_path = wt.create_worktree(self.tmp, self.worktrees_dir, "nuttyum-test2")
        msg = wt.remove_worktree(self.tmp, "nuttyum-test2", wt_path)
        self.assertFalse(wt_path.exists())
        # branch should be gone
        r = subprocess.run(
            ["git", "branch", "--list", "nuttyum/nuttyum-test2"],
            cwd=self.tmp, capture_output=True, text=True,
        )
        self.assertEqual(r.stdout.strip(), "")

    def test_commit_worktree(self) -> None:
        wt_path = wt.create_worktree(self.tmp, self.worktrees_dir, "nuttyum-test3")
        (wt_path / "marker.txt").write_text("hello")
        result = wt.commit_worktree(wt_path)
        # verify the commit exists with at least 2 commits (initial + snapshot)
        r = subprocess.run(
            ["git", "log", "--oneline"], cwd=wt_path, capture_output=True, text=True,
        )
        self.assertGreaterEqual(len(r.stdout.strip().splitlines()), 2)

    def test_merge_branch(self) -> None:
        wt_path = wt.create_worktree(self.tmp, self.worktrees_dir, "nuttyum-test4")
        (wt_path / "merged.txt").write_text("merged content")
        wt.commit_worktree(wt_path, message="test merge")
        result = wt.merge_branch(self.tmp, "nuttyum-test4", "main")
        self.assertTrue(result["ok"], msg=result)
        self.assertTrue((self.tmp / "merged.txt").exists())


if __name__ == "__main__":
    unittest.main()
