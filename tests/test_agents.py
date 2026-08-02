"""Tests for agent loading and command interpolation."""

from __future__ import annotations

import unittest
from pathlib import Path

from nuttyum.agents import AgentDef, load_agents

ROOT = Path(__file__).resolve().parent.parent
AGENTS_TOML = ROOT / "agents.toml"


class TestAgents(unittest.TestCase):
    def setUp(self) -> None:
        self.agents = load_agents(AGENTS_TOML)

    def test_loads_vibe_and_codex(self) -> None:
        self.assertIn("vibe", self.agents)
        self.assertIn("codex", self.agents)

    def test_vibe_command_interpolation(self) -> None:
        a = self.agents["vibe"]
        cmd = a.build_command(
            prompt="hello", worktree="/tmp/wt", max_turns=10, job_id="nuttyum-1234"
        )
        self.assertEqual(cmd[0], "vibe")
        self.assertIn("hello", cmd)
        self.assertIn("/tmp/wt", cmd)
        self.assertIn("10", cmd)

    def test_codex_command_interpolation(self) -> None:
        a = self.agents["codex"]
        cmd = a.build_command(
            prompt="do work", worktree="/tmp/wt", max_turns=15, job_id="nuttyum-5678"
        )
        self.assertEqual(cmd[0], "codex")
        self.assertIn("exec", cmd)
        self.assertIn("-C", cmd)
        self.assertIn("/tmp/wt", cmd)
        # codex-cli 0.145 sandbox is broken on Windows; bridge bypasses it.
        self.assertIn("--dangerously-bypass-approvals-and-sandbox", cmd)
        self.assertIn("do work", cmd)
        # codex must NOT use --no-alt-screen (removed in codex-cli 0.145)
        self.assertNotIn("--no-alt-screen", cmd)

    def test_job_id_interpolation(self) -> None:
        a = self.agents["vibe"]
        # Even if an arg references {job_id}, it should be interpolated.
        a2 = AgentDef(
            name="vibe", role="", cost="", exec="echo",
            args=["{job_id}", "{prompt}"],
        )
        cmd = a2.build_command(prompt="p", worktree="w", max_turns=5, job_id="nuttyum-xyz")
        self.assertEqual(cmd[1], "nuttyum-xyz")
        self.assertEqual(cmd[2], "p")


if __name__ == "__main__":
    unittest.main()
