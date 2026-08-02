"""Prompt builders for subagents."""

from __future__ import annotations

from pathlib import Path


def build_prompt(agent: str, task: str, job_id: str, worktree: Path, max_turns: int) -> str:
    """Build the instruction prompt handed to a subagent.

    The prompt is intentionally identical across agents except for the name,
    so Vibe and Codex receive the same contract. Codex has no ``--max-turns``
    flag, so the budget is conveyed textually here.
    """
    return (
        f"You are a subagent named {agent} running in the git worktree {worktree} "
        f"for job {job_id}.\n"
        f"Your task: {task}\n\n"
        "You have access to an MCP server named `nuttyum` with these tools:\n"
        "- nuttyum_raise_hand(job_id, question): ask the Core agent for help. Use this "
        "when the task is ambiguous, you are stuck, you need a decision, or an "
        "error repeats. Be specific: explain what you tried, what you expected, "
        "and what you need.\n"
        "- nuttyum_get_answer(job_id): read the Core's answer to your raised hand. "
        "If it returns an empty answer, wait a few seconds and call it again "
        "until the answer appears.\n"
        "- nuttyum_done(job_id, result): call this when you finish the task. The "
        "`result` should be a structured summary: what you did, which files you "
        "changed, any tests you ran, and the final state.\n"
        "- nuttyum_get_log(job_id, lines=50): read the last N lines of your own log "
        "if you need to debug output.\n\n"
        "Important:\n"
        "- Do NOT start another Nuttyum server; the bridge is already running "
        "at http://127.0.0.1:8000/mcp and is shared by all agents. Just call its "
        "tools.\n"
        "- Stay inside the worktree. Do not run commands that affect files outside "
        f"{worktree}. Use relative paths from this directory.\n"
        f"- You have a flexible turn budget of approximately {max_turns}. Use it "
        "efficiently. If you are running low or need more, raise your hand with a "
        "short justification.\n"
        "- If the task is unclear or impossible, raise your hand immediately "
        "instead of guessing.\n\n"
        "Rules:\n"
        "1. Do everything inside the worktree.\n"
        "2. If something is unclear, ask the Core via nuttyum_raise_hand.\n"
        "3. After raising your hand, poll nuttyum_get_answer until you get the answer.\n"
        "4. When the task is complete, call nuttyum_done with a structured summary.\n"
        "5. If you encounter an unexpected error, describe it in nuttyum_raise_hand "
        "and wait for guidance.\n"
    )
