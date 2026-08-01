# ValidandoACPs — ACP Bridge

Projecto experimental para delegar tarefas da IA Core (Devin) para outros agentes (Vibe, Codex) via um bridge MCP escrito com FastMCP.

## Stack

- Python 3.14 + `uv`
- `fastmcp` e `fastmcp-tasks` (pre-release)
- `acp_bridge.py` — servidor MCP HTTP local

## Start the bridge

```powershell
uv run python acp_bridge.py
```

O servidor sobe em `http://127.0.0.1:8000/mcp`.

If the port is busy, find and kill the old process:

```powershell
netstat -ano | findstr :8000
taskkill /PID <PID> /F
```

## Register the bridge in clients

### Devin Desktop

The MCP server is detected automatically when registered via the Devin Desktop UI:

- Name: `acp_bridge`
- URL: `http://127.0.0.1:8000/mcp`
- Transport: Streamable HTTP

(Alternatively, use `.devin/config.json` with `mcpServers.acp_bridge.url`.)

### Vibe

Vibe treats HTTP MCP servers as OAuth by default. Add a static `Authorization` header to bypass the login prompt:

```powershell
vibe mcp add acp_bridge --url http://127.0.0.1:8000/mcp --header "Authorization=Bearer none"
```

To remove/re-register:

```powershell
vibe mcp remove acp_bridge
vibe mcp add acp_bridge --url http://127.0.0.1:8000/mcp --header "Authorization=Bearer none"
```

## Bridge tools

- `acp_list_agents` — profiles (Core, Vibe, Codex)
- `acp_suggest_delegation(task)` — proposes a plan
- `acp_delegate(agent, task)` — creates a git worktree and spawns the agent
- `acp_status(job_id)` — job status, pending questions, PID, worktree
- `acp_list_jobs` — all jobs
- `acp_raise_hand(job_id, question)` — called by an ACP agent to ask Core
- `acp_answer(job_id, answer)` — Core answers the raised hand
- `acp_get_answer(job_id)` — ACP agent reads the answer
- `acp_done(job_id, result)` — ACP agent marks completion
- `acp_get_log(job_id, lines)` — tail the agent output log
- `acp_terminal_command(job_id)` — PowerShell command to follow the log live

## Typical flow

1. Core (Devin) calls `acp_suggest_delegation` and then `acp_delegate`.
2. The ACP agent runs inside `.worktrees/<job-id>`.
3. If the agent needs help, it calls `acp_raise_hand`.
4. Core sees `pending_question` in `acp_status` and replies with `acp_answer`.
5. The agent reads the answer via `acp_get_answer` and continues.
6. On finish, the agent calls `acp_done`; the bridge updates the job to `completed`.

## Known issues

- `acp_get_log` currently shows the command header repeated several times in the log file. This is a subprocess I/O detail that still needs cleanup.
- `vibe` is invoked with `--max-turns 5` by default. Tasks that require a long `acp_raise_hand`/`acp_get_answer` loop may need a higher value.
- `codex exec` can be launched as a non-interactive agent, but it cannot yet use the bridge tools out-of-the-box (Codex needs its own MCP server registration).
