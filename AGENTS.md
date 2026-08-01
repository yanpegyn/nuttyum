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

> **Importante para o Core (Devin):** nunca tente reiniciar o bridge por conta
> própria. Se o bridge cair ou precisar ser reiniciado (ex.: após mudanças no
> código), **peça ao usuário para reiniciá-lo** com `uv run acp serve`. O
> subprocesso do bridge herda o contexto do terminal do usuário; tentar subi-lo
> a partir do Core não funciona de forma confiável.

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
uv run acp discover [--force]             # descobre agentes, modelos, pricing e benchmarks
uv run acp delegate <agent> <task> [--model X] [--task-type planning] [--complexity high]  # delega com auto-seleção de modelo
uv run acp status <job_id>                # status de um job
uv run acp wait <job_id> [--timeout 120]  # bloqueia até terminar/raise_hand/timeout
uv run acp cleanup [--older-than 60]      # remove worktrees/logs de jobs terminados
uv run acp jobs                           # lista todos os jobs

> **Auto-cleanup:** o bridge remove automaticamente worktrees de jobs
> terminados ao iniciar (`acp serve`). Worktrees de jobs com menos de 60s
> de término são preservados para dar tempo ao Core de ler o resultado.
uv run acp logs <job_id> [--lines N]      # últimas linhas do log
```

## Importante: interagindo com o Devin CLI

**Sempre que precisar interagir com o Devin CLI (rodar comandos, checar auth,
listar modelos, etc.), use `acp_delegate` com o agente `devin`.** O Core
(Devin) não tem acesso direto às credenciais do Devin CLI no subprocesso — o
`devin auth status` funciona mas `devin models list` falha com "Not logged in"
quando chamado via `subprocess.run` a partir do bridge. Delegar para o agente
`devin` via `acp_delegate("devin", "...")` funciona porque o subprocesso do
agente herda o contexto interativo correto.

## Discovery de agentes (`acp discover`)

O comando `acp discover` gera `.worktrees/agents.discovered.toml` (cache
incremental, gitignored) com:

- **Agentes instalados** (detectados via `shutil.which`)
- **Modelos disponíveis** por agente:
  - devin: `devin models list` (via `acp_delegate` — ver nota acima)
  - codex: `~/.codex/models_cache.json` + `~/.codex/config.toml` (default)
  - vibe: só o que o usuário definir em `allowed_models` no `agents.toml`
- **Pricing**: do Devin (autoritativo) ou do OpenRouter (estimativa, marcada
  com `pricing_source = "openrouter_estimate"`)
- **Benchmarks** do OpenRouter (`GET /api/v1/models`, público):
  - `coding_index` → capability `code_quality` (1-5)
  - `agentic_index` → capability `tool_use` (1-5)
  - `intelligence_index` → capability `reasoning` (1-5)
  - `cost_benefit` = `coding_index / completion_per_mt`

### Cache incremental (não descarta por dia)

O cache **persiste indefinidamente** e é atualizado de três formas:

1. **`acp discover --force`**: refresh completo. Re-busca tudo (CLIs +
   OpenRouter). Use quando quiser re-sincronizar pricing/benchmarks.
2. **`acp discover --verify`**: checa só quais modelos ainda existem em cada
   CLI, remove os que saíram do catálogo, adiciona novos (sem pricing).
   Não faz chamadas ao OpenRouter. Rápido. **Roda automaticamente no startup
   do bridge (`acp serve`)** se o cache já existe.
3. **Lazy refresh (automático)**: quando `acp_delegate(model=X)` é chamado e
   o cache daquele modelo tem mais de 1 dia, o bridge faz **uma** chamada ao
   OpenRouter (que retorna todos os modelos de uma vez) e atualiza **todos**
   os modelos stale do cache, não só o pedido. Evita fetches repetidos quando
   múltiplos modelos são usados em sequência.

Cada modelo no cache tem `cached_at` (timestamp do último refresh individual).

### `allowed_models` no `agents.toml`

O usuário pode restringir quais modelos um agente pode usar:

```toml
[agents.devin]
allowed_models = ["claude-opus-5", "gpt-5.6-luna", "glm-5.2"]

[agents.codex]
allowed_models = ["gpt-5.6-luna", "gpt-5.6-terra"]
```

Se `allowed_models` está vazio ou ausente, todos os modelos descobertos são
permitidos. O `acp_delegate(agent, task, model=...)` valida o modelo contra
`allowed_models` e os modelos descobertos antes de criar o job.

## Bridge tools

- `acp_list_agents` — profiles (Core, Vibe, Codex) com `available` flag, `model_default`, `models_supported`, `model_details` (pricing, capabilities, cost_benefit)
- `acp_suggest_delegation(task)` — proposes a plan
- `acp_estimate_turns(task)` — estima orçamento de turnos
- `acp_delegate(agent, task, model=None, task_type=None, complexity=None)` — creates a git worktree and spawns the agent; `model` opcional valida contra `allowed_models` e discovered. Se `model` omitido mas `task_type`+`complexity` passados, o bridge auto-seleciona o melhor modelo (prefere free, matching por capability). Fallback automático em falha de tokens/limite.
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
- `acp_cleanup(older_than_seconds=0)` — remove worktrees e logs de jobs terminados (completed/failed/cancelled); jobs em running nunca são tocados; registro SQLite preservado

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
- `devin models list` falha com "Not logged in" quando chamado via `subprocess.run` a partir do bridge, mesmo com `devin auth status` funcionando. Workaround: delegar a listagem de modelos para o agente `devin` via `acp_delegate` (ver nota acima). O `acp discover` reporta o agente como `available` com `auth_status = "logged_in"` mas `models_error` se a listagem falhar.
