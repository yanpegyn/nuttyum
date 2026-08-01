"""ACP Bridge MCP server.

A single FastMCP server exposing tools for the Core (Devin) and the ACP
subagents (Vibe, Codex). State is persisted in SQLite; live subprocesses are
kept in memory.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from fastmcp import FastMCP

from . import worktree as wt
from .agents import AgentDef, default_agents_path, load_agents
from .prompts import build_prompt
from .sessions import SessionStore


def _now() -> str:
    return datetime.now().isoformat()


def _estimate_max_turns(task: str) -> int:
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


class Bridge:
    """Holds shared state for the bridge: store, agents, live processes."""

    def __init__(
        self,
        root: Path,
        worktrees_dir: Path,
        db_path: Path,
        agents_path: Path,
    ) -> None:
        self.root = root
        self.worktrees_dir = worktrees_dir
        self.store = SessionStore(db_path)
        self.agents_path = agents_path
        self.agents: dict[str, AgentDef] = load_agents(agents_path)
        self.processes: dict[str, subprocess.Popen] = {}

    def reconcile(self) -> None:
        alive_pids = {p.pid for p in self.processes.values()}
        self.store.reconcile(alive_pids)

    def agent_profiles(self) -> dict[str, dict[str, Any]]:
        profiles: dict[str, dict[str, Any]] = {
            "core": {
                "name": "Devin (Core)",
                "role": "orchestrator",
                "cost": "seu limite Devin",
                "use_for": "delegacao, integracao, decisoes, revisao",
                "limits": "use para orquestrar, nao para trabalho pesado",
            }
        }
        for name, a in self.agents.items():
            profiles[name] = {
                "name": name.capitalize(),
                "role": a.role,
                "cost": a.cost,
                "use_for": ", ".join(a.use_for),
                "limits": a.limits,
                "available": a.is_available(),
            }
        return profiles

    def _start_process(
        self, agent: str, task: str, job_id: str, worktree: Path, max_turns: int
    ) -> dict[str, Any]:
        a = self.agents.get(agent)
        if a is None:
            raise ValueError(f"Unknown agent: {agent}. Known: {list(self.agents)}")
        if not a.is_available():
            raise RuntimeError(
                f"Agent executable '{a.exec}' not found on PATH. "
                f"Install {agent} or fix agents.toml."
            )
        prompt = build_prompt(agent, task, job_id, worktree, max_turns)
        cmd = a.build_command(
            prompt=prompt, worktree=str(worktree), max_turns=max_turns, job_id=job_id
        )
        log_file = self.worktrees_dir / f"{job_id}.log"
        log_file.write_text(
            f"# Job {job_id} | Agent: {agent} | Started: {_now()}\n"
            f"# Command: {' '.join(cmd)}\n"
            f"# Worktree: {worktree}\n"
            f"# Max turns: {max_turns}\n"
            + ("=" * 60) + "\n",
            encoding="utf-8",
        )
        f = open(log_file, "a", encoding="utf-8")
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        env["NO_COLOR"] = "1"
        process = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=f,
            stderr=subprocess.STDOUT,
            cwd=worktree,
            env=env,
        )
        self.processes[job_id] = process
        now = _now()
        self.store.create_job(
            {
                "job_id": job_id,
                "agent": agent,
                "task": task,
                "worktree": str(worktree),
                "log_file": str(log_file),
                "pid": process.pid,
                "cmd": " ".join(cmd),
                "max_turns": max_turns,
                "status": "running",
                "cost_tier": a.cost,
                "created_at": now,
            }
        )
        return {
            "job_id": job_id,
            "status": "running",
            "worktree": str(worktree),
            "pid": process.pid,
            "log_file": str(log_file),
            "max_turns": max_turns,
            "cost_tier": a.cost,
        }

    async def delegate(self, agent: str, task: str) -> dict[str, Any]:
        job_id = f"acp-{uuid.uuid4().hex[:8]}"
        max_turns = _estimate_max_turns(task)
        worktree = await asyncio.to_thread(wt.create_worktree, self.root, self.worktrees_dir, job_id)
        return self._start_process(agent, task, job_id, worktree, max_turns)

    def _refresh_process_status(self, job_id: str) -> None:
        p = self.processes.get(job_id)
        if p is None:
            return
        rc = p.poll()
        if rc is None:
            return
        job = self.store.get_job(job_id)
        if job is None or job["status"] in {"completed", "failed", "cancelled", "unknown"}:
            return
        # Process exited without acp_done: reconcile from exit code.
        if rc == 0:
            self.store.update_status(job_id, "completed", finished_at=_now())
        else:
            self.store.update_status(job_id, "failed", finished_at=_now())


def create_bridge(
    root: Path | None = None,
    worktrees_dir: Path | None = None,
    db_path: Path | None = None,
    agents_path: Path | None = None,
) -> tuple[FastMCP, Bridge]:
    root = root or Path(__file__).resolve().parent.parent
    worktrees_dir = worktrees_dir or (root / ".worktrees")
    worktrees_dir.mkdir(exist_ok=True)
    db_path = db_path or (worktrees_dir / "acp_bridge.sqlite3")
    agents_path = agents_path or default_agents_path(root)
    bridge = Bridge(root, worktrees_dir, db_path, agents_path)
    wt.ensure_initial_commit(root)
    bridge.reconcile()

    mcp = FastMCP("ACP Bridge")
    _register_tools(mcp, bridge)
    return mcp, bridge


def _register_tools(mcp: FastMCP, bridge: Bridge) -> None:
    import json as _json

    def _ok(payload: Any) -> str:
        return _json.dumps(payload, indent=2, ensure_ascii=False)

    def _err(msg: str) -> str:
        return _json.dumps({"error": msg}, indent=2, ensure_ascii=False)

    @mcp.tool()
    def acp_list_agents() -> str:
        """List available ACP agents and their recommended roles."""
        return _ok(bridge.agent_profiles())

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
        return _ok({"plan": plan})

    @mcp.tool()
    def acp_estimate_turns(task: str) -> str:
        """Estimate the recommended number of turns for a task before delegating."""
        return _ok(
            {
                "task": task,
                "estimated_max_turns": _estimate_max_turns(task),
                "note": "This is a flexible budget. The ACP agent will be informed of the limit.",
            }
        )

    @mcp.tool()
    async def acp_delegate(agent: str, task: str) -> str:
        """Delegate a task to an ACP agent. Returns job_id immediately."""
        try:
            return _ok(await bridge.delegate(agent, task))
        except (ValueError, RuntimeError) as exc:
            return _err(str(exc))

    @mcp.tool()
    def acp_status(job_id: str) -> str:
        """Check the status of an ACP job."""
        bridge._refresh_process_status(job_id)
        job = bridge.store.get_job(job_id)
        if job is None:
            return _err("job not found")
        return _ok(
            {
                "job_id": job["job_id"],
                "agent": job["agent"],
                "status": job["status"],
                "pending_question": job["pending_question"],
                "answer_ready": job["answer"] is not None,
                "worktree": job["worktree"],
                "pid": job["pid"],
                "cmd": job["cmd"],
                "log_file": job["log_file"],
                "max_turns": job["max_turns"],
                "cost_tier": job["cost_tier"],
                "created_at": job["created_at"],
                "finished_at": job["finished_at"],
                "result": job["result"],
            }
        )

    @mcp.tool()
    async def acp_wait(
        job_id: str, timeout: int = 120, poll_interval: float = 0.5, tail_lines: int = 50
    ) -> str:
        """Block until a job reaches a terminal state, the agent raises its hand, or timeout.

        Returns the final status, result, and the last ``tail_lines`` of the log.
        If the agent raised its hand, ``status`` will be ``waiting_for_answer`` —
        call ``acp_answer`` then ``acp_wait`` again to continue waiting.
        This eliminates the need for sleep-polling from the Core side.
        """
        job = bridge.store.get_job(job_id)
        if job is None:
            return _err("job not found")

        terminal = {"completed", "failed", "cancelled", "unknown"}
        elapsed = 0.0
        while elapsed < timeout:
            bridge._refresh_process_status(job_id)
            job = bridge.store.get_job(job_id)
            if job is None:
                return _err("job disappeared during wait")
            status = job["status"]
            # Return early if the agent raised its hand so Core can answer.
            if status not in terminal and job["pending_question"]:
                break
            if status in terminal:
                break
            await asyncio.sleep(poll_interval)
            elapsed += poll_interval

        # Re-read final state and attach log tail.
        bridge._refresh_process_status(job_id)
        job = bridge.store.get_job(job_id)
        if job is None:
            return _err("job disappeared during wait")
        status = job["status"]
        reason = "terminal" if status in terminal else (
            "raised_hand" if job["pending_question"] else "timeout"
        )
        log_text = ""
        log_path = Path(job["log_file"])
        if log_path.exists():
            all_lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
            log_text = "\n".join(all_lines[-tail_lines:])
        return _ok(
            {
                "job_id": job_id,
                "agent": job["agent"],
                "status": status,
                "wait_reason": reason,
                "pending_question": job["pending_question"],
                "result": job["result"],
                "created_at": job["created_at"],
                "finished_at": job["finished_at"],
                "elapsed_seconds": round(elapsed, 1),
                "log_tail": log_text,
            }
        )

    @mcp.tool()
    def acp_list_jobs() -> str:
        """List all ACP jobs and their status."""
        jobs = bridge.store.list_jobs()
        for j in jobs:
            bridge._refresh_process_status(j["job_id"])
        jobs = bridge.store.list_jobs()
        out = []
        for j in jobs:
            created = j.get("created_at")
            finished = j.get("finished_at")
            duration = None
            if created and finished:
                try:
                    duration = (
                        datetime.fromisoformat(finished) - datetime.fromisoformat(created)
                    ).total_seconds()
                except ValueError:
                    pass
            out.append(
                {
                    "job_id": j["job_id"],
                    "agent": j["agent"],
                    "status": j["status"],
                    "pending_question": j["pending_question"],
                    "worktree": j["worktree"],
                    "pid": j["pid"],
                    "max_turns": j["max_turns"],
                    "cost_tier": j["cost_tier"],
                    "created_at": created,
                    "finished_at": finished,
                    "duration_seconds": duration,
                }
            )
        return _ok({"jobs": out})

    @mcp.tool()
    def acp_raise_hand(job_id: str, question: str) -> str:
        """Called by an ACP agent to ask the Core for help."""
        if bridge.store.get_job(job_id) is None:
            return _err("job not found")
        bridge.store.raise_hand(job_id, question)
        return _ok({"job_id": job_id, "status": "question raised", "question": question})

    @mcp.tool()
    def acp_answer(job_id: str, answer: str) -> str:
        """Called by the Core to answer a raised hand."""
        if bridge.store.get_job(job_id) is None:
            return _err("job not found")
        bridge.store.answer(job_id, answer)
        return _ok({"job_id": job_id, "status": "answer delivered"})

    @mcp.tool()
    def acp_get_answer(job_id: str) -> str:
        """Called by an ACP agent to read the Core's answer (one-shot)."""
        return _ok(bridge.store.get_answer(job_id))

    @mcp.tool()
    def acp_done(job_id: str, result: str) -> str:
        """Called by an ACP agent to finish a task."""
        if bridge.store.get_job(job_id) is None:
            return _err("job not found")
        bridge.store.set_result(job_id, result, status="completed")
        return _ok({"job_id": job_id, "status": "completed", "result": result})

    @mcp.tool()
    def acp_get_log(job_id: str, lines: int = 50) -> str:
        """Return the last N lines of an agent's output log."""
        job = bridge.store.get_job(job_id)
        if job is None:
            return _err("job not found")
        log_path = Path(job["log_file"])
        if not log_path.exists():
            return _ok({"job_id": job_id, "log": ""})
        all_lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        return _ok({"job_id": job_id, "log": "\n".join(all_lines[-lines:])})

    @mcp.tool()
    def acp_terminal_command(job_id: str) -> str:
        """Return a command to tail the agent's log in a local terminal."""
        job = bridge.store.get_job(job_id)
        if job is None:
            return _err("job not found")
        return _ok(
            {
                "powershell": f"Get-Content -Path '{job['log_file']}' -Wait",
                "bash": f"tail -f {job['log_file']}",
                "worktree": job["worktree"],
                "pid": job["pid"],
                "cmd": job["cmd"],
            }
        )

    # -- Fase 3: orchestration -------------------------------------------

    @mcp.tool()
    def acp_cancel(job_id: str, remove_worktree: bool = False) -> str:
        """Cancel a running job: terminate the process and mark cancelled."""
        job = bridge.store.get_job(job_id)
        if job is None:
            return _err("job not found")
        p = bridge.processes.get(job_id)
        msgs: list[str] = []
        if p is not None:
            try:
                p.terminate()
            except Exception as exc:
                msgs.append(f"terminate: {exc}")
            try:
                p.wait(timeout=5)
            except Exception:
                try:
                    p.kill()
                except Exception as exc:
                    msgs.append(f"kill: {exc}")
            bridge.processes.pop(job_id, None)
        bridge.store.update_status(job_id, "cancelled", finished_at=_now())
        if remove_worktree:
            msgs.append(wt.remove_worktree(bridge.root, job_id, Path(job["worktree"])))
        return _ok({"job_id": job_id, "status": "cancelled", "notes": msgs})

    @mcp.tool()
    def acp_pause(job_id: str) -> str:
        """Soft-pause a job: mark status as paused. The process keeps running."""
        if bridge.store.get_job(job_id) is None:
            return _err("job not found")
        bridge.store.update_status(job_id, "paused")
        return _ok({"job_id": job_id, "status": "paused", "note": "soft pause (status only)"})

    @mcp.tool()
    def acp_resume(job_id: str) -> str:
        """Resume a soft-paused job back to running."""
        job = bridge.store.get_job(job_id)
        if job is None:
            return _err("job not found")
        if job["status"] != "paused":
            return _err(f"job is not paused (status={job['status']})")
        bridge.store.update_status(job_id, "running")
        return _ok({"job_id": job_id, "status": "running"})

    @mcp.tool()
    async def acp_redelegate(job_id: str, new_task: str) -> str:
        """Create a new job that continues from the previous job's branch."""
        old = bridge.store.get_job(job_id)
        if old is None:
            return _err("job not found")
        new_id = f"acp-{uuid.uuid4().hex[:8]}"
        max_turns = _estimate_max_turns(new_task)
        # Create a worktree based on the old job's branch so work is preserved.
        old_branch = f"acp/{job_id}"
        new_branch = f"acp/{new_id}"
        new_worktree = bridge.worktrees_dir / new_id
        if new_worktree.exists():
            import shutil
            shutil.rmtree(new_worktree, ignore_errors=True)
        import subprocess as _sp
        r = _sp.run(
            ["git", "worktree", "add", "-b", new_branch, str(new_worktree), old_branch],
            cwd=bridge.root, capture_output=True, text=True,
        )
        if r.returncode != 0:
            # fall back to base branch
            new_worktree = await asyncio.to_thread(
                wt.create_worktree, bridge.root, bridge.worktrees_dir, new_id
            )
        return _ok(bridge._start_process(old["agent"], new_task, new_id, new_worktree, max_turns))

    @mcp.tool()
    async def acp_delegate_parallel(tasks: str) -> str:
        """Delegate multiple tasks concurrently.

        ``tasks`` is a JSON array of ``{"agent": ..., "task": ...}`` objects.
        Returns a list of job_ids.
        """
        try:
            items = _json.loads(tasks)
        except _json.JSONDecodeError as exc:
            return _err(f"invalid tasks JSON: {exc}")
        results = await asyncio.gather(
            *(bridge.delegate(it["agent"], it["task"]) for it in items),
            return_exceptions=True,
        )
        out = []
        for it, res in zip(items, results):
            if isinstance(res, Exception):
                out.append({"agent": it.get("agent"), "task": it.get("task"), "error": str(res)})
            else:
                out.append(res)
        return _ok({"jobs": out})

    @mcp.tool()
    def acp_merge(job_id: str, target_branch: str = "main") -> str:
        """Merge the job's branch into target_branch (default main)."""
        job = bridge.store.get_job(job_id)
        if job is None:
            return _err("job not found")
        # Commit pending changes in the worktree first.
        wt.commit_worktree(Path(job["worktree"]), message=f"ACP job {job_id} snapshot")
        return _ok(wt.merge_branch(bridge.root, job_id, target_branch))

    # -- Fase 4: observability -------------------------------------------

    @mcp.tool()
    def acp_summary() -> str:
        """Return a summary of jobs by agent: counts, success rate, avg duration."""
        return _ok(bridge.store.summary())


def run(host: str = "127.0.0.1", port: int = 8000) -> None:
    """Start the ACP Bridge MCP server over Streamable HTTP."""
    mcp, _bridge = create_bridge()
    mcp.run(transport="http", host=host, port=port)
