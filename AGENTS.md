# ValidandoACPs — ACP Bridge

Projecto experimental para delegar tarefas da IA Core (Devin) para outros agentes (Vibe, Codex) via um bridge MCP escrito com FastMCP.

## Stack

- Python 3.14 + `uv`
- `fastmcp` e `fastmcp-tasks` (pre-release)
- `acp_bridge/` — pacote Python instalável (CLI `acp`)
- `acp_bridge.py` — shim de compatibilidade
- `agents.toml` — definição declarativa dos agentes
- SQLite (stdlib `sqlite3`) — estado persistente em `.worktrees/acp_bridge.sqlite3`

## Start the bridge

Via CLI (recomendado):

```powershell
uv run acp serve
```

Via módulo:

```powershell
uv run python -m acp_bridge
```

Via shim (compatibilidade):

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

### Codex

O codex-cli 0.145+ suporta streamable HTTP nativamente:

```powershell
codex mcp add acp_bridge --url http://127.0.0.1:8000/mcp
```

## CLI commands

```powershell
uv run acp serve                          # sobe o servidor MCP
uv run acp delegate <agent> <task>        # delega uma tarefa
uv run acp status <job_id>                # status de um job
uv run acp wait <job_id> [--timeout 120]  # bloqueia até terminar/raise_hand/timeout
uv run acp jobs                           # lista todos os jobs
uv run acp logs <job_id> [--lines N]      # últimas linhas do log
```

## Bridge tools

- `acp_list_agents` — profiles (Core, Vibe, Codex) com `available` flag
- `acp_suggest_delegation(task)` — proposes a plan
- `acp_estimate_turns(task)` — estima orçamento de turnos
- `acp_delegate(agent, task)` — creates a git worktree and spawns the agent
- `acp_status(job_id)` — job status, pending questions, PID, worktree, timestamps
- `acp_wait(job_id, timeout=120, poll_interval=0.5, tail_lines=50)` — bloqueia até o job terminar, levantar a mão, ou timeout; retorna status + result + log tail (elimina sleep-polling)
- `acp_list_jobs` — all jobs com `max_turns`, `duration_seconds`, `cost_tier`
- `acp_raise_hand(job_id, question)` — called by an ACP agent to ask Core
- `acp_answer(job_id, answer)` — Core answers the raised hand
- `acp_get_answer(job_id)` — ACP agent reads the answer (one-shot)
- `acp_done(job_id, result)` — ACP agent marks completion
- `acp_get_log(job_id, lines)` — tail the agent output log
- `acp_terminal_command(job_id)` — PowerShell command to follow the log live
- `acp_cancel(job_id, remove_worktree?)` — mata o processo e marca `cancelled`
- `acp_pause(job_id)` / `acp_resume(job_id)` — pausa soft (status only)
- `acp_redelegate(job_id, new_task)` — novo job herdando o branch do anterior
- `acp_delegate_parallel(tasks_json)` — dispara múltiplos jobs concorrentes
- `acp_merge(job_id, target_branch?)` — merge do branch do job em `main`
- `acp_summary()` — resumo por agente: total, sucesso, tempo médio

## Typical flow

1. Core (Devin) calls `acp_suggest_delegation` and then `acp_delegate`.
2. The ACP agent runs inside `.worktrees/<job-id>`.
3. If the agent needs help, it calls `acp_raise_hand`.
4. Core sees `pending_question` in `acp_status` and replies with `acp_answer`.
5. The agent reads the answer via `acp_get_answer` and continues.
6. On finish, the agent calls `acp_done`; the bridge updates the job to `completed`.
7. Se o agente terminar sem chamar `acp_done`, o bridge reconcilia via exit code.

## Tests

### Unitários (rápidos, sem agentes)

```powershell
uv run python -m unittest discover tests/ -v
```

16 testes cobrindo `agents.toml` parsing, SessionStore SQLite e worktree.

### Integração (sobem bridge + agentes reais, ~3min)

```powershell
uv run python -m unittest discover -s it -t . -v
```

8 testes que sobem o bridge como subprocess em porta livre e validam
end-to-end com Vibe e Codex reais. Testes pulam automaticamente se o
agente necessário não está no PATH.

Última execução completa: 8/8 OK em ~176s — commit `dfd59db`.

## Known issues

- `acp_get_log` currently shows the command header repeated several times in the log file. This is a subprocess I/O detail that still needs cleanup.
- `vibe` is invoked with `--max-turns` estimated from the task. Tasks that require a long `acp_raise_hand`/`acp_get_answer` loop may need a higher value.
- `codex exec` não tem `--max-turns` nativo: o orçamento de turnos vai só no prompt como orientação textual.
- O sandbox do Codex no Windows (`-s workspace-write`) está quebrado no codex-cli 0.145 (`codex-windows-sandbox-setup.exe` não encontrado). O bridge usa `--dangerously-bypass-approvals-and-sandbox` como workaround; o worktree já isola o filesystem.
- A flag `--no-alt-screen` foi removida no codex-cli 0.145 e não deve ser usada.
- O subprocesso do agente é iniciado com `stdin=DEVNULL` para evitar que o `codex exec` tente ler input adicional do stdin.
