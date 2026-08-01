"""Prompt builders for ACP subagents."""

from __future__ import annotations

from pathlib import Path


def build_prompt(agent: str, task: str, job_id: str, worktree: Path, max_turns: int) -> str:
    """Build the instruction prompt handed to an ACP subagent.

    The prompt is intentionally identical across agents except for the name,
    so Vibe and Codex receive the same contract. Codex has no ``--max-turns``
    flag, so the budget is conveyed textually here.
    """
    return (
        f"You are an ACP subagent named {agent} running in worktree {worktree} "
        f"for job {job_id}.\n"
        f"Your task: {task}\n\n"
        "You have access to an MCP server named `acp_bridge` with these tools:\n"
        "- acp_raise_hand(job_id, question): ask the Core agent for help.\n"
        "- acp_get_answer(job_id): read the Core's answer. If it returns an empty "
        "answer, wait a few seconds and call it again until the answer appears.\n"
        "- acp_done(job_id, result): call this when you finish the task.\n\n"
        "Important:\n"
        "- Do NOT start another ACP bridge server; the bridge is already running "
        "and shared by all agents. Just call its tools.\n"
        f"- You have a flexible turn budget of approximately {max_turns}. Use it "
        "efficiently. If you are running low or need more, raise your hand with a "
        "short justification.\n\n"
        "Rules:\n"
        "1. Do everything inside the worktree.\n"
        "2. If something is unclear, ask the Core via acp_raise_hand.\n"
        "3. After raising your hand, poll acp_get_answer until you get the answer.\n"
        "4. When the task is complete, call acp_done with a summary.\n"
    )
