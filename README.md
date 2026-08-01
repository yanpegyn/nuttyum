# Validando ACPs — ACP Bridge

Experimento de **Agent Communication Protocol (ACP)** para delegar tarefas de uma IA Core (Devin) para outros agentes, como **Vibe** e **Codex**, usando um bridge MCP escrito com [FastMCP](https://gofastmcp.com).

## O que já funciona

- **Pacote instalável `acp_bridge/`** com CLI própria (`acp serve`, `acp delegate`, `acp status`, `acp jobs`, `acp logs`).
- **Agentes declarativos em `agents.toml`** — adicione ou ajuste agentes sem mexer no código.
- **Estado persistente em SQLite** — jobs, perguntas, respostas e resultados sobrevivem a reinícios do bridge.
- **Sessões isoladas por tarefa** — cada delegação cria um `git worktree` em `.worktrees/<job-id>`.
- **Delegação para Vibe e Codex** — ambos via subprocesso, mesmo padrão.
- **Comunicação bidirecional Core ↔ ACP** — `acp_raise_hand` / `acp_answer` / `acp_get_answer`.
- **Orquestração rica** — `acp_cancel`, `acp_pause`/`acp_resume`, `acp_redelegate`, `acp_delegate_parallel`, `acp_merge`.
- **Observabilidade** — `acp_summary`, timestamps, duração e `cost_tier` por job.
- **Reconciliação ao reiniciar** — jobs órfãos (PID morto) são marcados; histórico preservado.

## Estrutura do projeto

```
acp_bridge/
  __init__.py
  __main__.py        # python -m acp_bridge
  cli.py             # CLI argparse (acp serve / delegate / status / jobs / logs)
  server.py          # FastMCP server + todas as tools
  sessions.py        # SessionStore SQLite (stdlib sqlite3)
  worktree.py        # git worktree create/remove/commit/merge
  agents.py          # carrega agents.toml (stdlib tomllib)
  prompts.py         # build_prompt para subagentes
acp_bridge.py        # shim que roda acp_bridge.server (compatibilidade)
agents.toml          # definição declarativa dos agentes
tests/
  test_agents.py
  test_worktree.py
  test_sessions.py
```

## Ferramentas do MCP

| Tool | Função |
|------|--------|
| `acp_list_agents` | Lista os agentes disponíveis e seus perfis |
| `acp_suggest_delegation` | Sugere um plano de delegação |
| `acp_estimate_turns` | Estima quantos turnos serão necessários |
| `acp_delegate` | Cria um worktree e inicia o agente ACP |
| `acp_status` | Verifica o status de um job |
| `acp_list_jobs` | Lista todos os jobs com `max_turns`, `duration`, `cost_tier` |
| `acp_raise_hand` | ACP pede ajuda para a Core |
| `acp_answer` | Core responde a uma pergunta do ACP |
| `acp_get_answer` | ACP lê a resposta da Core (one-shot) |
| `acp_done` | ACP sinaliza conclusão da tarefa |
| `acp_get_log` | Lê as últimas linhas do log do agente |
| `acp_terminal_command` | Comando para acompanhar o log ao vivo |
| `acp_cancel` | Cancela um job (terminate + status cancelled) |
| `acp_pause` | Pausa soft (status only) |
| `acp_resume` | Retoma um job pausado |
| `acp_redelegate` | Cria novo job herdando o branch do anterior |
| `acp_delegate_parallel` | Dispara múltiplos jobs concorrentes (JSON) |
| `acp_merge` | Faz merge do branch do job em `main` |
| `acp_summary` | Resumo por agente: total, sucesso, tempo médio |

## Quick start

### 1. Subir o bridge

Via CLI (recomendado):

```powershell
uv run acp serve
```

Ou via módulo:

```powershell
uv run python -m acp_bridge
```

Ou via shim (compatibilidade):

```powershell
uv run python acp_bridge.py
```

O servidor fica em `http://127.0.0.1:8000/mcp`.

### 2. Registrar no Devin Desktop

- Name: `acp_bridge`
- URL: `http://127.0.0.1:8000/mcp`
- Transport: Streamable HTTP

### 3. Registrar no Vibe

Vibe exige um header de autenticação para evitar o prompt OAuth:

```powershell
vibe mcp add acp_bridge --url http://127.0.0.1:8000/mcp --header "Authorization=Bearer none"
```

### 4. Registrar no Codex

O codex-cli 0.145+ suporta streamable HTTP nativamente:

```powershell
codex mcp add acp_bridge --url http://127.0.0.1:8000/mcp
```

### 5. Delegar uma tarefa

Via MCP (Devin):

```
acp_bridge:acp_delegate com agent=vibe, task="Create a file README.md ..."
```

Via CLI:

```powershell
uv run acp delegate vibe "Create a file marker.txt with hello"
```

### 6. Acompanhar

```powershell
uv run acp status <job_id>
uv run acp logs <job_id>
uv run acp jobs
```

Se o ACP levantar a mão:

```
acp_bridge:acp_status(job_id)        # ver pending_question
acp_bridge:acp_answer(job_id, "resposta")
```

## Por que Streamable HTTP, e não stdio

O bridge é um **coordenador multiagente compartilhado**: Devin/Core, Vibe e Codex são clientes independentes que precisam acessar a mesma sessão, o mesmo `job_id`, as mesmas perguntas e respostas. Um servidor stdio seria iniciado separadamente por cada cliente, criando instâncias isoladas do `SessionStore` e quebrando o fluxo `acp_raise_hand` → `acp_answer` → `acp_get_answer`. HTTP local em `127.0.0.1` mantém um único estado compartilhado.

## Testes

```powershell
uv run python -m unittest discover tests/ -v
```

## Configuração de agentes

`agents.toml` define cada agente declarativamente. Placeholders interpolados nos `args`:

- `{prompt}` — prompt construído pelo bridge
- `{worktree}` — caminho do git worktree
- `{max_turns}` — orçamento de turnos estimado
- `{job_id}` — id do job

```toml
[agents.codex]
role = "specialist_deep"
cost = "expensive"
exec = "codex"
args = ["exec", "-C", "{worktree}", "-s", "workspace-write", "{prompt}"]
use_for = ["features_grandes", "raciocinio_complexo", "debug_dificil"]
limits = "use com moderacao por custo"
```

## Notas

- O bridge faz `loopback` em `127.0.0.1` apenas. Sem autenticação para o protótipo local.
- O SQLite fica em `.worktrees/acp_bridge.sqlite3` (WAL mode).
- O `acp_merge` faz `git add -A && git commit` no worktree antes do merge, pois os agentes não commitam.
- `acp_status` reconcilia o exit code do processo: se o agente terminar sem chamar `acp_done`, o bridge marca `completed` (exit 0) ou `failed` (exit ≠ 0).
