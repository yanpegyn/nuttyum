"""CLI entry point for the Nuttyum (``nuttyum`` command)."""

from __future__ import annotations

import argparse
import json
import sys

from . import rankings as rankings_mod
from . import server as server_mod


def _print_json(text: str) -> None:
    try:
        parsed = json.loads(text)
        print(json.dumps(parsed, indent=2, ensure_ascii=False))
    except (json.JSONDecodeError, TypeError):
        print(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="nuttyum",
        description="Nuttyum — delegate tasks to Vibe/Codex via a local MCP server.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_serve = sub.add_parser("serve", help="Start the MCP HTTP server.")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8000)

    p_rankings = sub.add_parser("rankings", help="Start the standalone model rankings HTTP server.")
    p_rankings.add_argument("--host", default="127.0.0.1")
    p_rankings.add_argument("--port", type=int, default=8001)

    p_delegate = sub.add_parser("delegate", help="Delegate a task to an agent.")
    p_delegate.add_argument("agent", help="Agent name (e.g. vibe, codex).")
    p_delegate.add_argument("task", help="Task description.")
    p_delegate.add_argument("--model", default=None, help="Model to use (auto-selects if omitted with --task-type).")
    p_delegate.add_argument("--task-type", default=None, choices=["planning", "coding", "research", "debug", "simple"],
                            help="Task type for auto model selection.")
    p_delegate.add_argument("--complexity", default=None, choices=["low", "medium", "high"],
                            help="Task complexity for auto model selection.")
    p_delegate.add_argument("--host", default="127.0.0.1")
    p_delegate.add_argument("--port", type=int, default=8000)

    p_status = sub.add_parser("status", help="Show status of a job.")
    p_status.add_argument("job_id")
    p_status.add_argument("--host", default="127.0.0.1")
    p_status.add_argument("--port", type=int, default=8000)

    p_jobs = sub.add_parser("jobs", help="List all jobs.")
    p_jobs.add_argument("--host", default="127.0.0.1")
    p_jobs.add_argument("--port", type=int, default=8000)

    p_logs = sub.add_parser("logs", help="Tail a job's log.")
    p_logs.add_argument("job_id")
    p_logs.add_argument("--lines", type=int, default=50)
    p_logs.add_argument("--host", default="127.0.0.1")
    p_logs.add_argument("--port", type=int, default=8000)

    p_wait = sub.add_parser("wait", help="Block until a job finishes, raises hand, or times out.")
    p_wait.add_argument("job_id")
    p_wait.add_argument("--timeout", type=int, default=120, help="Max seconds to wait (default 120).")
    p_wait.add_argument("--poll-interval", type=float, default=0.5, help="Seconds between polls (default 0.5).")
    p_wait.add_argument("--tail-lines", type=int, default=50, help="Lines of log to include in result (default 50).")
    p_wait.add_argument("--host", default="127.0.0.1")
    p_wait.add_argument("--port", type=int, default=8000)

    p_discover = sub.add_parser(
        "discover",
        help="Discover installed agents, their models, pricing and benchmarks. "
        "Writes agents.discovered.toml (incremental cache).",
    )
    p_discover.add_argument(
        "--force", action="store_true",
        help="Full refresh: re-fetch all pricing and benchmarks from OpenRouter.",
    )
    p_discover.add_argument(
        "--verify", action="store_true",
        help="Verify mode: check which models still exist, remove stale ones. "
        "Does NOT re-fetch pricing/benchmarks. New models are added without pricing.",
    )

    p_cleanup = sub.add_parser("cleanup", help="Remove worktrees/logs for terminated jobs.")
    p_cleanup.add_argument("--older-than", type=int, default=0, help="Only clean jobs finished at least N seconds ago (default 0 = immediate).")
    p_cleanup.add_argument("--host", default="127.0.0.1")
    p_cleanup.add_argument("--port", type=int, default=8000)

    args = parser.parse_args(argv)

    if args.command == "serve":
        server_mod.run(host=args.host, port=args.port)
        return 0

    if args.command == "rankings":
        rankings_mod.run_rankings_server(host=args.host, port=args.port)
        return 0

    if args.command == "discover":
        _run_discover(args)
        return 0

    # Remote commands talk to a running bridge over HTTP via FastMCP client.
    return _remote_command(args)


def _build_tool_call(args: argparse.Namespace) -> tuple[str, dict] | None:
    """Map a CLI command to (tool_name, kwargs). Returns None if unknown."""
    mapping: dict[str, tuple[str, dict]] = {
        "delegate": ("nuttyum_delegate", {
            "agent": args.agent, "task": args.task,
            "model": args.model,
            "task_type": args.task_type,
            "complexity": args.complexity,
        }),
        "status": ("nuttyum_status", {"job_id": args.job_id}),
        "jobs": ("nuttyum_list_jobs", {}),
        "logs": ("nuttyum_get_log", {"job_id": args.job_id, "lines": args.lines}),
        "wait": ("nuttyum_wait", {
            "job_id": args.job_id,
            "max_wait_seconds": args.timeout,
            "poll_interval": args.poll_interval,
            "tail_lines": args.tail_lines,
        }),
        "cleanup": ("nuttyum_cleanup", {"older_than_seconds": args.older_than}),
    }
    return mapping.get(args.command)


def _print_result(result) -> None:
    for item in result.content:
        if hasattr(item, "text"):
            _print_json(item.text)
        else:
            print(item)
    if result.data and not result.content:
        _print_json(result.data)


def _run_discover(args: argparse.Namespace) -> None:
    """Run ``nuttyum discover`` — local, no server needed."""
    from pathlib import Path

    from .discover import is_cache_valid, run_discover, run_verify

    root = Path(__file__).resolve().parent.parent.parent
    agents_toml = root / "agents.toml"
    worktrees_dir = root / ".worktrees"
    worktrees_dir.mkdir(exist_ok=True)
    output = worktrees_dir / "agents.discovered.toml"

    if args.verify:
        print("Verifying model lists...", file=sys.stderr)
        run_verify(agents_toml, output)
        return

    if not args.force and is_cache_valid(output):
        print(f"Cache exists: {output}")
        print("Use --force for full refresh, or --verify to check model lists only.")
        return

    print("Discovering agents...", file=sys.stderr)
    run_discover(agents_toml, output, force=args.force)


def _remote_command(args: argparse.Namespace) -> int:
    # Import lazily so `nuttyum serve` doesn't require the client dependency path.
    try:
        from fastmcp import Client
    except ImportError as exc:
        print(f"fastmcp client not available: {exc}", file=sys.stderr)
        return 2

    # HTTP is intentional: the bridge binds to 127.0.0.1 only (loopback),
    # so traffic never leaves the host. HTTPS with a self-signed cert would
    # add cert management overhead and accustom users to accepting invalid
    # certs, which reduces real security. If the bridge ever binds to
    # 0.0.0.0 or a shared network, remove the suppression below and
    # implement HTTPS.
    url = f"http://{args.host}:{args.port}/mcp"  # NOSONAR

    tool_call = _build_tool_call(args)
    if tool_call is None:
        print(f"unknown command: {args.command}", file=sys.stderr)
        return 2
    tool_name, tool_kwargs = tool_call

    async def _run() -> int:
        async with Client(url) as client:
            result = await client.call_tool(tool_name, tool_kwargs)
            _print_result(result)
        return 0

    import asyncio
    return asyncio.run(_run())


if __name__ == "__main__":
    raise SystemExit(main())
