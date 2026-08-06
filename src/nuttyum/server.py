"""Nuttyum MCP server.

A single FastMCP server exposing tools for the Core (Devin) and the CLI agents
subagents (Vibe, Codex). State is persisted in SQLite; live subprocesses are
kept in memory.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from fastmcp import FastMCP

from . import worktree as wt
from .agents import AgentDef, default_agents_path, default_discovered_path, load_agents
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
        discovered_path = default_discovered_path(worktrees_dir)
        self.agents: dict[str, AgentDef] = load_agents(agents_path, discovered_path)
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
                "model_default": a.model_default or None,
                "models_supported": a.models_supported(),
                "allowed_models": a.allowed_models or None,
            }
            # Include model details (pricing, capabilities) if discovered
            if a.models:
                profiles[name]["model_details"] = {
                    slug: {
                        "context_window": m.context_window,
                        "pricing": m.pricing or None,
                        "pricing_source": m.pricing_source or None,
                        "capabilities": m.capabilities or None,
                        "cost_benefit": m.cost_benefit,
                        "description": m.description or None,
                    }
                    for slug, m in a.models.items()
                }
        return profiles

    def _start_process(
        self, agent: str, task: str, job_id: str, worktree: Path, max_turns: int,
        model: str | None = None, task_type: str | None = None,
        complexity: str | None = None,
    ) -> dict[str, Any]:
        a = self.agents.get(agent)
        if a is None:
            raise ValueError(f"Unknown agent: {agent}. Known: {list(self.agents)}")
        if not a.is_available():
            raise RuntimeError(
                f"Agent executable '{a.exec}' not found on PATH. "
                f"Install {agent} or fix agents.toml."
            )
        # Model selection: explicit > auto-select > agent default
        if model:
            target_model = model
        elif task_type or complexity:
            from .selector import select_model
            target_model = select_model(a, task_type=task_type, complexity=complexity)
            if not target_model:
                target_model = a.model_default
        else:
            target_model = a.model_default
        if target_model and target_model != "DEFAULT/unknown":
            a.validate_model(target_model)
            # Lazy refresh: if this model's cache is stale (>1 day), refresh
            # just its pricing/benchmarks from OpenRouter before running.
            try:
                from .discover import lazy_refresh_model, default_discovered_path
                lazy_refresh_model(
                    default_discovered_path(self.worktrees_dir),
                    agent, target_model,
                )
            except Exception:
                pass  # non-fatal: cache refresh is best-effort
        prompt = build_prompt(agent, task, job_id, worktree, max_turns)
        cmd = a.build_command(
            prompt=prompt, worktree=str(worktree), max_turns=max_turns, job_id=job_id,
            model=target_model,
        )
        log_file = self.worktrees_dir / f"{job_id}.log"
        log_file.write_text(
            f"# Job {job_id} | Agent: {agent} | Started: {_now()}\n"
            f"# Command: {' '.join(cmd)}\n"
            f"# Worktree: {worktree}\n"
            f"# Max turns: {max_turns}\n"
            f"# Model: {target_model or 'default'}\n"
            + ("=" * 60) + "\n",
            encoding="utf-8",
        )
        f = open(log_file, "a", encoding="utf-8")
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        env["NO_COLOR"] = "1"
        # Inject model via env var if the agent needs it (e.g. VIBE_ACTIVE_MODEL)
        env.update(a.get_model_env(target_model))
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
            "model": target_model or "default",
        }

    async def delegate(
        self, agent: str, task: str, model: str | None = None,
        task_type: str | None = None, complexity: str | None = None,
    ) -> dict[str, Any]:
        job_id = f"nuttyum-{uuid.uuid4().hex[:8]}"
        max_turns = _estimate_max_turns(task)
        worktree = await asyncio.to_thread(wt.create_worktree, self.root, self.worktrees_dir, job_id)
        return self._start_process(
            agent, task, job_id, worktree, max_turns,
            model=model, task_type=task_type, complexity=complexity,
        )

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
        # Process exited without nuttyum_done: reconcile from exit code.
        if rc == 0:
            self.store.update_status(job_id, "completed", finished_at=_now())
        else:
            self.store.update_status(job_id, "failed", finished_at=_now())
            # Check for token/limit errors and auto-fallback
            self._try_fallback(job_id, job)

    def _try_fallback(self, job_id: str, job: dict) -> None:
        """Check if a failed job hit a token/limit error and auto-retry with fallback."""
        log_path = Path(job["log_file"])
        if not log_path.exists():
            return
        try:
            tail = log_path.read_text(encoding="utf-8", errors="replace")[-2000:].lower()
        except OSError:
            return
        # Detect token/rate limit errors
        limit_signals = [
            "rate limit", "rate_limit", "quota exceeded", "token limit",
            "context length", "maximum context", "too many tokens",
            "429", "resource_exhausted", "billing", "insufficient_quota",
            "credit", "payment required",
        ]
        if not any(sig in tail for sig in limit_signals):
            return
        # Find a fallback model
        agent_name = job["agent"]
        a = self.agents.get(agent_name)
        if a is None:
            return
        from .selector import select_fallback_model
        failed_model = job.get("model", "")
        fallback = select_fallback_model(a, failed_model)
        if not fallback or fallback == failed_model:
            return
        # Try fallback on a different agent if the same agent has no alternative
        fallback_agent = agent_name
        if fallback is None:
            # Try other agents — prefer free ones (e.g. vibe)
            for other_name, other_a in self.agents.items():
                if other_name == agent_name or not other_a.is_available():
                    continue
                fb = select_fallback_model(other_a, "")
                if fb:
                    fallback = fb
                    fallback_agent = other_name
                    break
        if not fallback:
            return
        # Re-delegate with the fallback model (new job_id)
        print(
            f"[fallback] Job {job_id} hit token/limit error. "
            f"Retrying with {fallback_agent}/{fallback}",
            file=sys.stderr,
        )
        import asyncio
        try:
            loop = asyncio.get_event_loop()
            loop.create_task(self._fallback_redelegate(
                fallback_agent, job["task"], fallback, job_id,
            ))
        except RuntimeError:
            pass  # No event loop — skip auto-fallback

    async def _fallback_redelegate(
        self, agent: str, task: str, model: str, original_job_id: str,
    ) -> None:
        """Re-delegate a failed task with a fallback model."""
        result = await self.delegate(agent, task, model=model)
        # Mark original job with fallback info in the result field
        self.store.set_result(
            original_job_id,
            f"[FALLBACK] Token/limit error. Retried as {result.get('job_id', '?')} "
            f"with {agent}/{model}",
            status="failed",
        )


def create_bridge(
    root: Path | None = None,
    worktrees_dir: Path | None = None,
    db_path: Path | None = None,
    agents_path: Path | None = None,
) -> tuple[FastMCP, Bridge]:
    root = root or Path(__file__).resolve().parent.parent.parent
    worktrees_dir = worktrees_dir or (root / ".worktrees")
    worktrees_dir.mkdir(exist_ok=True)
    db_path = db_path or (worktrees_dir / "nuttyum.sqlite3")
    agents_path = agents_path or default_agents_path(root)

    # Auto-verify: check which models still exist in each CLI before loading.
    # This removes stale models from the cache and adds new ones, without
    # re-fetching pricing/benchmarks from OpenRouter.
    discovered_path = default_discovered_path(worktrees_dir)
    if discovered_path.exists():
        try:
            from .discover import run_verify
            import sys
            print("[nuttyum] Verifying model cache...", file=sys.stderr)
            run_verify(agents_path, discovered_path)
        except Exception as exc:
            print(f"[nuttyum] Verify skipped: {exc}", file=sys.stderr)

    bridge = Bridge(root, worktrees_dir, db_path, agents_path)
    wt.ensure_initial_commit(root)
    bridge.reconcile()

    mcp = FastMCP("Nuttyum")
    _register_tools(mcp, bridge)
    return mcp, bridge


_JOB_NOT_FOUND = "job not found"

_TERMINAL_STATES = frozenset({"completed", "failed", "cancelled", "unknown"})


def _ok(payload: Any) -> str:
    return json.dumps(payload, indent=2, ensure_ascii=False)


def _err(msg: str) -> str:
    return json.dumps({"error": msg}, indent=2, ensure_ascii=False)


def _job_or_err(bridge: Bridge, job_id: str) -> tuple[dict | None, str | None]:
    """Return (job, None) or (None, error_json)."""
    job = bridge.store.get_job(job_id)
    if job is None:
        return None, _err(_JOB_NOT_FOUND)
    return job, None


def _read_log_tail(log_file: str, lines: int) -> str:
    """Return the last N lines of a log file, or empty string if missing."""
    log_path = Path(log_file)
    if not log_path.exists():
        return ""
    all_lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    return "\n".join(all_lines[-lines:])


def _register_tools(mcp: FastMCP, bridge: Bridge) -> None:
    _register_query_tools(mcp, bridge)
    _register_handoff_tools(mcp, bridge)
    _register_orchestration_tools(mcp, bridge)
    _register_observability_tools(mcp, bridge)


def _suggest_delegation_plan(task: str) -> list[dict]:
    """Build a delegation plan based on task keywords."""
    task_l = task.lower()
    if any(w in task_l for w in ("refactor", "pesquisar", "simples", "buscar", "explorar")):
        return [
            {"agent": "vibe", "subtask": f"Explorar e gerar esqueleto: {task}"},
            {"agent": "devin", "subtask": "Revisar e integrar"},
        ]
    if any(w in task_l for w in ("implementar", "sistema", "arquitetura", "complexo")):
        return [
            {"agent": "vibe", "subtask": "Pesquisar libs e criar esqueleto"},
            {"agent": "codex", "subtask": f"Implementar logica principal: {task}"},
            {"agent": "devin", "subtask": "Revisar e integrar"},
        ]
    return [
        {"agent": "vibe", "subtask": task},
        {"agent": "devin", "subtask": "Revisar"},
    ]


async def _poll_until_settled(
    bridge: Bridge, job_id: str, poll_interval: float
) -> dict | None:
    """Poll a job until it reaches a terminal state or raises its hand.

    Returns the final job dict, or None if the job disappears.
    Does NOT manage timeout — the caller is responsible for that
    via ``asyncio.timeout()`` (structured concurrency).
    """
    while True:
        bridge._refresh_process_status(job_id)
        job = bridge.store.get_job(job_id)
        if job is None:
            return None
        if job["status"] in _TERMINAL_STATES:
            return job
        if job["pending_question"]:
            return job
        await asyncio.sleep(poll_interval)


def _build_wait_result(job_id: str, job: dict, timed_out: bool, tail_lines: int) -> str:
    """Build the JSON result for nuttyum_wait from the final job state."""
    status = job["status"]
    if status in _TERMINAL_STATES:
        reason = "terminal"
    elif job["pending_question"]:
        reason = "raised_hand"
    else:
        reason = "timeout"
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
            "timed_out": timed_out,
            "log_tail": _read_log_tail(job["log_file"], tail_lines),
        }
    )


def _list_all_jobs(bridge: Bridge) -> str:
    """Refresh and list all jobs with computed durations."""
    jobs = bridge.store.list_jobs()
    for j in jobs:
        bridge._refresh_process_status(j["job_id"])
    jobs = bridge.store.list_jobs()
    out = []
    for j in jobs:
        created = j.get("created_at")
        finished = j.get("finished_at")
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
                "duration_seconds": _compute_duration(created, finished),
            }
        )
    return _ok({"jobs": out})


def _register_query_tools(mcp: FastMCP, bridge: Bridge) -> None:
    @mcp.tool()
    def nuttyum_list_agents() -> str:
        """List available agents and their profiles.

        Returns role, cost, availability, supported models, model details
        (pricing, capabilities, cost_benefit), and limits for each agent.
        """
        return _ok(bridge.agent_profiles())

    @mcp.tool()
    def nuttyum_suggest_delegation(task: str) -> str:
        """Suggest a delegation plan for a high-level task."""
        return _ok({"plan": _suggest_delegation_plan(task)})

    @mcp.tool()
    def nuttyum_estimate_turns(task: str) -> str:
        """Estimate the recommended number of turns for a task before delegating."""
        return _ok(
            {
                "task": task,
                "estimated_max_turns": _estimate_max_turns(task),
                "note": "This is a flexible budget. The agent will be informed of the limit.",
            }
        )

    @mcp.tool()
    async def nuttyum_delegate(
        agent: str, task: str, model: str | None = None,
        task_type: str | None = None, complexity: str | None = None,
    ) -> str:
        """Delegate a task to an agent. Returns job_id immediately.

        Optionally specify a model (LLM) to use for this job. Must be in the
        agent's allowed_models (if defined) and discovered (run `nuttyum discover`).

        If ``model`` is omitted, pass ``task_type`` and ``complexity`` to let
        the bridge auto-select the best model:
        - task_type: "planning", "coding", "research", "debug", "simple"
        - complexity: "low", "medium", "high"

        Auto-selection prefers free models, then best cost/benefit for the
        task's capability requirements. If neither model nor task_type/complexity
        is given, falls back to the agent's default model.
        """
        try:
            return _ok(await bridge.delegate(
                agent, task, model=model,
                task_type=task_type, complexity=complexity,
            ))
        except (ValueError, RuntimeError) as exc:
            return _err(str(exc))

    @mcp.tool()
    def nuttyum_status(job_id: str) -> str:
        """Check the status of a Nuttyum job.

        Returns: status, pending_question, answer_ready, worktree, pid,
        log_file, max_turns, cost_tier, timestamps, and result (if finished).
        """
        bridge._refresh_process_status(job_id)
        job, err = _job_or_err(bridge, job_id)
        if err:
            return err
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
    async def nuttyum_wait(
        job_id: str,
        max_wait_seconds: int = 120,
        poll_interval: float = 0.5,
        tail_lines: int = 50,
    ) -> str:
        """Block until a job reaches a terminal state, the agent raises its hand, or timeout.

        Returns the final status, result, and the last ``tail_lines`` of the log.
        If the agent raised its hand, ``status`` will be ``waiting_for_answer`` —
        call ``nuttyum_answer`` then ``nuttyum_wait`` again to continue waiting.
        This eliminates the need for sleep-polling from the Core side.
        """
        job, err = _job_or_err(bridge, job_id)
        if err:
            return err

        timed_out = False
        try:
            async with asyncio.timeout(max_wait_seconds):
                job = await _poll_until_settled(bridge, job_id, poll_interval)
        except TimeoutError:
            timed_out = True
            bridge._refresh_process_status(job_id)
            job = bridge.store.get_job(job_id)

        if job is None:
            return _err("job disappeared during wait")
        return _build_wait_result(job_id, job, timed_out, tail_lines)

    @mcp.tool()
    def nuttyum_list_jobs() -> str:
        """List all Nuttyum jobs and their status.

        Includes status, agent, max_turns, duration, cost_tier, and
        pending_question for each job.
        """
        return _list_all_jobs(bridge)


def _compute_duration(created: str | None, finished: str | None) -> float | None:
    """Compute duration in seconds from ISO timestamps, or None if invalid."""
    if not (created and finished):
        return None
    try:
        return (
            datetime.fromisoformat(finished) - datetime.fromisoformat(created)
        ).total_seconds()
    except ValueError:
        return None


def _register_handoff_tools(mcp: FastMCP, bridge: Bridge) -> None:
    @mcp.tool()
    def nuttyum_raise_hand(job_id: str, question: str) -> str:
        """Called by an agent to ask the Core for help.

        ``question`` should be specific: describe what was tried, what failed,
        and what decision or information is needed from the Core.
        """
        if bridge.store.get_job(job_id) is None:
            return _err(_JOB_NOT_FOUND)
        bridge.store.raise_hand(job_id, question)
        return _ok({"job_id": job_id, "status": "question raised", "question": question})

    @mcp.tool()
    def nuttyum_answer(job_id: str, answer: str) -> str:
        """Called by the Core to answer a raised hand.

        After answering, the Core should call ``nuttyum_wait`` again so the
        subagent can continue working.
        """
        if bridge.store.get_job(job_id) is None:
            return _err(_JOB_NOT_FOUND)
        bridge.store.answer(job_id, answer)
        return _ok({"job_id": job_id, "status": "answer delivered"})

    @mcp.tool()
    def nuttyum_get_answer(job_id: str) -> str:
        """Called by an agent to read the Core's answer (one-shot).

        Returns an empty string if the Core has not answered yet. In that case,
        the agent should wait a few seconds and call again.
        """
        return _ok(bridge.store.get_answer(job_id))

    @mcp.tool()
    def nuttyum_done(job_id: str, result: str) -> str:
        """Called by an agent to finish a task.

        ``result`` should be a structured summary: what was done, which files
        were changed, any tests that were run, and the final state.
        """
        if bridge.store.get_job(job_id) is None:
            return _err(_JOB_NOT_FOUND)
        bridge.store.set_result(job_id, result, status="completed")
        return _ok({"job_id": job_id, "status": "completed", "result": result})

    @mcp.tool()
    def nuttyum_get_log(job_id: str, lines: int = 50) -> str:
        """Return the last N lines of an agent's stdout/stderr log.

        Useful for diagnosing failures or inspecting progress. The log includes
        the command header and the agent's output.
        """
        job, err = _job_or_err(bridge, job_id)
        if err:
            return err
        return _ok({"job_id": job_id, "log": _read_log_tail(job["log_file"], lines)})

    @mcp.tool()
    def nuttyum_terminal_command(job_id: str) -> str:
        """Return a command to tail the agent's log in a local terminal.

        Provides both PowerShell and bash equivalents, plus the worktree path,
        process PID, and exact command used to start the agent.
        """
        job, err = _job_or_err(bridge, job_id)
        if err:
            return err
        return _ok(
            {
                "powershell": f"Get-Content -Path '{job['log_file']}' -Wait",
                "bash": f"tail -f {job['log_file']}",
                "worktree": job["worktree"],
                "pid": job["pid"],
                "cmd": job["cmd"],
            }
        )


async def _delegate_parallel(bridge: Bridge, tasks: str) -> str:
    """Parse tasks JSON and delegate them concurrently, returning results."""
    try:
        items = json.loads(tasks)
    except json.JSONDecodeError as exc:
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


def _register_orchestration_tools(mcp: FastMCP, bridge: Bridge) -> None:
    @mcp.tool()
    def nuttyum_cancel(job_id: str, remove_worktree: bool = False) -> str:
        """Cancel a running job: terminate the process and mark cancelled."""
        job, err = _job_or_err(bridge, job_id)
        if err:
            return err
        msgs = _terminate_process(bridge, job_id)
        bridge.store.update_status(job_id, "cancelled", finished_at=_now())
        if remove_worktree:
            msgs.append(wt.remove_worktree(bridge.root, job_id, Path(job["worktree"])))
        return _ok({"job_id": job_id, "status": "cancelled", "notes": msgs})

    @mcp.tool()
    def nuttyum_pause(job_id: str) -> str:
        """Soft-pause a job: mark status as paused. The process keeps running."""
        if bridge.store.get_job(job_id) is None:
            return _err(_JOB_NOT_FOUND)
        bridge.store.update_status(job_id, "paused")
        return _ok({"job_id": job_id, "status": "paused", "note": "soft pause (status only)"})

    @mcp.tool()
    def nuttyum_resume(job_id: str) -> str:
        """Resume a soft-paused job back to running."""
        job, err = _job_or_err(bridge, job_id)
        if err:
            return err
        if job["status"] != "paused":
            return _err(f"job is not paused (status={job['status']})")
        bridge.store.update_status(job_id, "running")
        return _ok({"job_id": job_id, "status": "running"})

    @mcp.tool()
    async def nuttyum_redelegate(job_id: str, new_task: str) -> str:
        """Create a new job that continues from the previous job's branch.

        The new worktree is based on the old job's branch, so the new agent
        starts with the previous work already in place.
        """
        old, err = _job_or_err(bridge, job_id)
        if err:
            return err
        new_id = f"nuttyum-{uuid.uuid4().hex[:8]}"
        max_turns = _estimate_max_turns(new_task)
        new_worktree = await _create_inherited_worktree(bridge, job_id, new_id)
        return _ok(bridge._start_process(old["agent"], new_task, new_id, new_worktree, max_turns))

    @mcp.tool()
    async def nuttyum_delegate_parallel(tasks: str) -> str:
        """Delegate multiple tasks concurrently.

        ``tasks`` is a JSON array of ``{"agent": ..., "task": ...}`` objects.
        Returns a list of job_ids.
        """
        return await _delegate_parallel(bridge, tasks)

    @mcp.tool()
    def nuttyum_merge(job_id: str, target_branch: str = "main") -> str:
        """Merge the job's branch into target_branch (default main).

        The worktree is snapshotted (committed) before the merge. Use this
        only when the user has approved integrating the result.
        """
        job, err = _job_or_err(bridge, job_id)
        if err:
            return err
        # Commit pending changes in the worktree first.
        wt.commit_worktree(Path(job["worktree"]), message=f"Nuttyum job {job_id} snapshot")
        return _ok(wt.merge_branch(bridge.root, job_id, target_branch))


def _terminate_process(bridge: Bridge, job_id: str) -> list[str]:
    """Terminate a job's subprocess and return any error messages."""
    p = bridge.processes.get(job_id)
    if p is None:
        return []
    msgs: list[str] = []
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
    return msgs


async def _create_inherited_worktree(bridge: Bridge, old_job_id: str, new_id: str) -> Path:
    """Create a worktree based on the old job's branch, falling back to base."""
    old_branch = f"nuttyum/{old_job_id}"
    new_branch = f"nuttyum/{new_id}"
    new_worktree = bridge.worktrees_dir / new_id
    if new_worktree.exists():
        import shutil
        shutil.rmtree(new_worktree, ignore_errors=True)
    r = await asyncio.to_thread(
        subprocess.run,
        ["git", "worktree", "add", "-b", new_branch, str(new_worktree), old_branch],
        cwd=bridge.root,
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        # fall back to base branch
        new_worktree = await asyncio.to_thread(
            wt.create_worktree, bridge.root, bridge.worktrees_dir, new_id
        )
    return new_worktree


def _is_old_enough(job: dict, older_than_seconds: float, now: datetime) -> bool:
    """True if a terminated job finished at least older_than_seconds ago."""
    if older_than_seconds <= 0:
        return True
    finished = job.get("finished_at")
    if not finished:
        return True
    try:
        age = (now - datetime.fromisoformat(finished)).total_seconds()
    except ValueError:
        return True
    return age >= older_than_seconds


def _remove_job_artifacts(job: dict) -> str | None:
    """Remove a job's worktree and log file. Returns error string on failure."""
    import shutil
    wt_path = Path(job["worktree"])
    if wt_path.exists():
        try:
            shutil.rmtree(wt_path, ignore_errors=False)
        except OSError as exc:
            return str(exc)
    log_path = Path(job["log_file"])
    if log_path.exists():
        try:
            log_path.unlink()
        except OSError:
            pass
    return None


def _cleanup_terminated_worktrees(bridge: Bridge, older_than_seconds: float = 0) -> dict:
    """Remove worktrees for jobs in terminal states. Returns summary dict."""
    removed, kept, errors = [], [], []
    now = datetime.now()
    for j in bridge.store.list_jobs():
        if j["status"] not in _TERMINAL_STATES:
            kept.append(j["job_id"])
            continue
        if not _is_old_enough(j, older_than_seconds, now):
            kept.append(j["job_id"])
            continue
        err = _remove_job_artifacts(j)
        if err:
            errors.append({"job_id": j["job_id"], "error": err})
        else:
            removed.append(j["job_id"])
    return {"removed": removed, "kept_running": kept, "errors": errors}


def _register_observability_tools(mcp: FastMCP, bridge: Bridge) -> None:
    @mcp.tool()
    def nuttyum_summary() -> str:
        """Return a summary of jobs by agent: counts, success rate, avg duration."""
        return _ok(bridge.store.summary())

    @mcp.tool()
    def nuttyum_cleanup(older_than_seconds: int = 0) -> str:
        """Remove worktrees and logs for terminated jobs (completed/failed/cancelled).

        ``older_than_seconds`` (default 0 = immediate) delays cleanup so the
        Core can read the result/log before the worktree is nuked.
        Running jobs are never touched. The SQLite record is preserved for
        ``nuttyum_list_jobs`` and ``nuttyum_summary``.
        """
        return _ok(_cleanup_terminated_worktrees(bridge, older_than_seconds))


def run(host: str = "127.0.0.1", port: int = 8000) -> None:
    """Start the Nuttyum MCP server over Streamable HTTP."""
    mcp, bridge = create_bridge()
    # Auto-cleanup: remove worktrees from terminated jobs of previous sessions.
    # Anything older than 60s is safe — the Core already read the result.
    cleaned = _cleanup_terminated_worktrees(bridge, older_than_seconds=60)
    if cleaned["removed"]:
        print(f"[cleanup] Removed {len(cleaned['removed'])} stale worktrees",
              file=sys.stderr)
    mcp.run(transport="http", host=host, port=port)
