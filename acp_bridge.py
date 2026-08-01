import asyncio
import json
import os
import shutil
import subprocess
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from fastmcp import FastMCP

ROOT = Path(__file__).parent.resolve()
WORKTREES_DIR = ROOT / ".worktrees"
WORKTREES_DIR.mkdir(exist_ok=True)

mcp = FastMCP("ACP Bridge")

# In-memory session registries (sufficient for single-process experiment)
sessions: dict[str, dict[str, Any]] = {}
processes: dict[str, subprocess.Popen] = {}


def _now() -> str:
    return datetime.now().isoformat()


def _base_branch() -> str:
    for name in ("main", "master"):
        try:
            subprocess.run(
                ["git", "rev-parse", "--verify", name],
                cwd=ROOT,
                check=True,
                capture_output=True,
                text=True,
            )
            return name
        except subprocess.CalledProcessError:
            continue
    raise RuntimeError("No 'main' or 'master' branch. Run an initial commit first.")


def _ensure_initial_commit() -> None:
    try:
        _base_branch()
        return
    except RuntimeError:
        pass

    # Create a first commit with the current .gitignore and project files,
    # so git worktrees can be created.
    try:
        # ensure branch is named 'main'
        subprocess.run(
            ["git", "checkout", "-b", "main"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError:
        pass
    subprocess.run(["git", "add", "-A"], cwd=ROOT, check=True)
    subprocess.run(
        ["git", "commit", "-m", "initial"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def _create_worktree(job_id: str) -> Path:
    worktree = WORKTREES_DIR / job_id
    if worktree.exists():
        # remove if a previous attempt left it behind
        try:
            shutil.rmtree(worktree)
        except Exception:
            pass
    worktree.parent.mkdir(parents=True, exist_ok=True)

    base = _base_branch()
    branch = f"acp/{job_id}"

    # remove any leftover branch with the same name
    subprocess.run(
        ["git", "branch", "-D", branch],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    # clean possible stale worktree reference
    subprocess.run(
        ["git", "worktree", "prune"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )

    result = subprocess.run(
        ["git", "worktree", "add", "-b", branch, str(worktree), base],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"git worktree failed: {result.stderr}")
    return worktree


def _estimate_max_turns(task: str) -> int:
    """Estimate a flexible turn budget for an ACP task."""
    task_l = task.lower()
    words = len(task.split())
    base = max(5, words // 3)

    if any(w in task_l for w in ("ask", "question", "doubt", "duvida", "perguntar", "pergunta")):
        base += 10
    if any(w in task_l for w in ("implement", "sistema", "arquitetura", "complex", "grande", "muitos", "multiple")):
        base += 10
    if any(w in task_l for w in ("simple", "pequeno", "facil", "easy", "criar arquivo", "create a file")):
        base -= 2

    return min(40, max(5, base))


def _build_prompt(agent: str, task: str, job_id: str, worktree: Path, max_turns: int) -> str:
    base = (
        f"You are an ACP subagent named {agent} running in worktree {worktree} "
        f"for job {job_id}.\n"
        f"Your task: {task}\n\n"
        "You have access to an MCP server (the ACP Bridge) with these tools:\n"
        "- acp_raise_hand(job_id, question): ask the Core agent for help.\n"
        "- acp_get_answer(job_id): read the Core's answer. If it returns an empty string, "
        "wait a few seconds and call it again until the answer appears.\n"
        "- acp_done(job_id, result): call this when you finish the task.\n\n"
        f"You have a flexible turn budget of approximately {max_turns}. Use it efficiently. "
        "If you are running low or need more, raise your hand with a short justification.\n\n"
        "Rules:\n"
        "1. Do everything inside the worktree.\n"
        "2. If something is unclear, ask the Core via acp_raise_hand.\n"
        "3. After raising your hand, poll acp_get_answer until you get the answer.\n"
        "4. When the task is complete, call acp_done with a summary.\n"
    )
    return base


def _agent_command(agent: str, task: str, job_id: str, worktree: Path, max_turns: int) -> list[str]:
    if agent == "vibe":
        prompt = _build_prompt(agent, task, job_id, worktree, max_turns)
        return [
            "vibe",
            "-p",
            prompt,
            "--workdir",
            str(worktree),
            "--auto-approve",
            "--trust",
            "--max-turns",
            str(max_turns),
            "--output",
            "text",
        ]
    elif agent == "codex":
        prompt = _build_prompt(agent, task, job_id, worktree, max_turns)
        return [
            "codex",
            "exec",
            "-C",
            str(worktree),
            "--no-alt-screen",
            prompt,
        ]
    else:
        raise ValueError(f"Unknown agent: {agent}. Supported: vibe, codex")


@mcp.tool()
def acp_list_agents() -> str:
    """List available ACP agents and their recommended roles."""
    return json.dumps(
        {
            "core": {
                "name": "Devin (Core)",
                "role": "orchestrator",
                "cost": "seu limite Devin",
                "use_for": "delegacao, integracao, decisoes, revisao",
                "limits": "use para orquestrar, nao para trabalho pesado",
            },
            "vibe": {
                "name": "Vibe",
                "role": "Junior rapido",
                "cost": "barato",
                "use_for": "tarefas simples, exploracao, scaffolding, pequenas refatoracoes",
                "limits": "pode errar; exige orientacao",
            },
            "codex": {
                "name": "Codex",
                "role": "Especialista profundo",
                "cost": "caro",
                "use_for": "features grandes, raciocinio complexo, debug dificil",
                "limits": "use com moderacao por custo",
            },
        },
        indent=2,
        ensure_ascii=False,
    )


@mcp.tool()
def acp_suggest_delegation(task: str) -> str:
    """Suggest a delegation plan for a high-level task."""
    task_l = task.lower()
    if any(w in task_l for w in ("refactor", "pesquisar", "simples", "buscar", "explorar")):
        plan = [
            {"agent": "vibe", "subtask": f"Explorar e gerar esqueleto: {task}"},
            {"agent": "devin", "subtask": "Revisar e integrar"},
        ]
    elif any(w in task_l for w in ("implementar", "sistema", "arquitetura", "complexo")):
        plan = [
            {"agent": "vibe", "subtask": "Pesquisar libs e criar esqueleto"},
            {"agent": "codex", "subtask": f"Implementar logica principal: {task}"},
            {"agent": "devin", "subtask": "Revisar e integrar"},
        ]
    else:
        plan = [
            {"agent": "vibe", "subtask": task},
            {"agent": "devin", "subtask": "Revisar"},
        ]
    return json.dumps({"plan": plan}, indent=2, ensure_ascii=False)


@mcp.tool()
def acp_estimate_turns(task: str) -> str:
    """Estimate the recommended number of turns for a task before delegating."""
    return json.dumps(
        {
            "task": task,
            "estimated_max_turns": _estimate_max_turns(task),
            "note": "This is a flexible budget. The ACP agent will be informed of the limit.",
        },
        indent=2,
        ensure_ascii=False,
    )


@mcp.tool()
async def acp_delegate(agent: str, task: str) -> str:
    """Delegate a task to an ACP agent. Returns job_id immediately.

    The agent starts in a git worktree and runs in a background process.
    """
    job_id = f"acp-{uuid.uuid4().hex[:8]}"

    # estimate a flexible turn budget and inform the agent
    max_turns = _estimate_max_turns(task)

    # create worktree in a thread so we do not block the event loop
    worktree = await asyncio.to_thread(_create_worktree, job_id)
    log_file = WORKTREES_DIR / f"{job_id}.log"
    cmd = _agent_command(agent, task, job_id, worktree, max_turns)

    # start the agent and redirect its output to a log file
    log_file.write_text(
        f"# Job {job_id} | Agent: {agent} | Started: {_now()}\n"
        f"# Command: {' '.join(cmd)}\n"
        f"# Worktree: {worktree}\n"
        f"# Max turns: {max_turns}\n"
        "=" * 60 + "\n",
        encoding="utf-8",
    )
    f = open(log_file, "a", encoding="utf-8")
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["NO_COLOR"] = "1"
    process = subprocess.Popen(
        cmd,
        stdout=f,
        stderr=subprocess.STDOUT,
        cwd=worktree,
        env=env,
    )
    # we intentionally do not close f; the child keeps it open via dup

    now = _now()
    sessions[job_id] = {
        "agent": agent,
        "task": task,
        "worktree": str(worktree),
        "log_file": str(log_file),
        "pid": process.pid,
        "cmd": " ".join(cmd),
        "max_turns": max_turns,
        "status": "running",
        "pending_question": None,
        "answer": None,
        "result": None,
        "created_at": now,
    }
    processes[job_id] = process

    return json.dumps(
        {
            "job_id": job_id,
            "status": "running",
            "worktree": str(worktree),
            "pid": process.pid,
            "log_file": str(log_file),
            "max_turns": max_turns,
        },
        indent=2,
        ensure_ascii=False,
    )


@mcp.tool()
def acp_status(job_id: str) -> str:
    """Check the status of an ACP job."""
    if job_id not in sessions:
        return json.dumps({"error": "job not found"}, indent=2, ensure_ascii=False)
    s = sessions[job_id]
    if job_id in processes:
        p = processes[job_id]
        rc = p.poll()
        if rc is not None:
            s["status"] = "completed" if rc == 0 else "failed"
    return json.dumps(
        {
            "job_id": job_id,
            "agent": s["agent"],
            "status": s["status"],
            "pending_question": s["pending_question"],
            "answer_ready": s["answer"] is not None,
            "worktree": s["worktree"],
            "pid": s["pid"],
            "cmd": s["cmd"],
            "log_file": s["log_file"],
            "max_turns": s.get("max_turns"),
            "created_at": s["created_at"],
            "result": s["result"],
        },
        indent=2,
        ensure_ascii=False,
    )


@mcp.tool()
def acp_list_jobs() -> str:
    """List all ACP jobs and their status."""
    return json.dumps(
        {
            "jobs": [
                {
                    "job_id": k,
                    "agent": v["agent"],
                    "status": v["status"],
                    "pending_question": v["pending_question"],
                    "worktree": v["worktree"],
                    "pid": v["pid"],
                }
                for k, v in sessions.items()
            ]
        },
        indent=2,
        ensure_ascii=False,
    )


@mcp.tool()
def acp_raise_hand(job_id: str, question: str) -> str:
    """Called by an ACP agent to ask the Core for help."""
    if job_id not in sessions:
        return json.dumps({"error": "job not found"}, indent=2, ensure_ascii=False)
    sessions[job_id]["pending_question"] = question
    sessions[job_id]["answer"] = None
    return json.dumps(
        {"job_id": job_id, "status": "question raised", "question": question},
        indent=2,
        ensure_ascii=False,
    )


@mcp.tool()
def acp_get_answer(job_id: str) -> str:
    """Called by an ACP agent to read the Core's answer."""
    if job_id not in sessions:
        return json.dumps({"answer": "", "error": "job not found"}, indent=2, ensure_ascii=False)
    answer = sessions[job_id]["answer"]
    if answer is None:
        return json.dumps({"answer": "", "status": "waiting"}, indent=2, ensure_ascii=False)
    sessions[job_id]["answer"] = None
    return json.dumps({"answer": answer, "status": "answered"}, indent=2, ensure_ascii=False)


@mcp.tool()
def acp_answer(job_id: str, answer: str) -> str:
    """Called by the Core to answer a raised hand."""
    if job_id not in sessions:
        return json.dumps({"error": "job not found"}, indent=2, ensure_ascii=False)
    sessions[job_id]["answer"] = answer
    sessions[job_id]["pending_question"] = None
    return json.dumps(
        {"job_id": job_id, "status": "answer delivered"},
        indent=2,
        ensure_ascii=False,
    )


@mcp.tool()
def acp_done(job_id: str, result: str) -> str:
    """Called by an ACP agent to finish a task."""
    if job_id not in sessions:
        return json.dumps({"error": "job not found"}, indent=2, ensure_ascii=False)
    sessions[job_id]["status"] = "completed"
    sessions[job_id]["result"] = result
    return json.dumps(
        {"job_id": job_id, "status": "completed", "result": result},
        indent=2,
        ensure_ascii=False,
    )


@mcp.tool()
def acp_get_log(job_id: str, lines: int = 50) -> str:
    """Return the last N lines of an agent's output log."""
    if job_id not in sessions:
        return json.dumps({"error": "job not found"}, indent=2, ensure_ascii=False)
    log_path = Path(sessions[job_id]["log_file"])
    if not log_path.exists():
        return json.dumps({"log": ""}, indent=2, ensure_ascii=False)
    all_lines = log_path.read_text(encoding="utf-8").splitlines()
    return json.dumps(
        {"job_id": job_id, "log": "\n".join(all_lines[-lines:])},
        indent=2,
        ensure_ascii=False,
    )


@mcp.tool()
def acp_terminal_command(job_id: str) -> str:
    """Return a command to tail the agent's log in a local terminal."""
    if job_id not in sessions:
        return json.dumps({"error": "job not found"}, indent=2, ensure_ascii=False)
    s = sessions[job_id]
    return json.dumps(
        {
            "powershell": f"Get-Content -Path '{s['log_file']}' -Wait",
            "bash": f"tail -f {s['log_file']}",
            "worktree": s["worktree"],
            "pid": s["pid"],
            "cmd": s["cmd"],
        },
        indent=2,
        ensure_ascii=False,
    )


if __name__ == "__main__":
    _ensure_initial_commit()
    mcp.run(transport="http", host="127.0.0.1", port=8000)
