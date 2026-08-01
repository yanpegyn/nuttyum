# Nuttyum

Projecto experimental para delegar tarefas da IA Core (Devin) para outros agentes (Vibe, Codex) via um bridge MCP escrito com FastMCP.

## Guia rápido para o Core (Devin)

Se estás a ler este ficheiro como agente Core, segue estas regras:

1. **Não inicies o bridge sozinho.** O bridge é iniciado pelo utilizador com `uv run nuttyum serve` (ou via `.devin/start-nuttyum.ps1`). Se não estiver a correr, pede ao utilizador.
2. **Delega trabalho isolável.** Não executes pessoalmente tarefas que um agente pode fazer (criar ficheiros, refactor, testes, pesquisa, etc.). Delega para `vibe` (rápido/cheap) ou `codex`/`devin` (complexo/expensive).
3. **Sempre que precisares do Devin CLI** (`devin auth status`, `devin models list`, etc.), usa `nuttyum_delegate("devin", ...)`. O Core não acede às credenciais do Devin CLI.
4. **Usa `nuttyum_wait` em vez de polling manual.** Chama `nuttyum_wait(job_id)` logo após `nuttyum_delegate`. Se o estado for `waiting_for_answer`, responde com `nuttyum_answer` e volta a fazer `nuttyum_wait`.
5. **Só fazes merge quando aprovado.** Só chama `nuttyum_merge` se o utilizador pedir ou se a tarefa for trivial e segura.
6. **Limpa depois de ti.** Usa `nuttyum_cleanup` para remover worktrees/logs antigos quando terminares um lote de tarefas.

## Quando delegar

| Tipo de tarefa | Agente | Modelo / complexidade | Notas |
|---|---|---|---|
| Criar/editar ficheiros simples, scaffolding, refactor pequeno, explorar | `vibe` | `task_type="simple"`, `complexity="low"` | Rápido, pode errar, pede-se orientação |
| Feature grande, debug difícil, raciocínio complexo, arquitetura | `codex` | `task_type="coding"`, `complexity="high"` | Profundo, usa bastante contexto |
| Precisas de correr `devin` CLI / models list | `devin` | default | Único com contexto de auth correcto |
| Várias tarefas independentes | `nuttyum_delegate_parallel` | — | Correm em paralelo |
| Continuação de um job anterior | `nuttyum_redelegate` | — | Herda o branch/worktree |
| Pesquisa e sumarização | `vibe` ou `codex` | `task_type="research"` | O selector escolhe |

Regra geral: se a tarefa envolver mudanças no repo e não precisar de explicações longas ao utilizador, delega.

## Stack

- Python 3.14 + `uv`
- `fastmcp` e `fastmcp-tasks` (pre-release)
- `nuttyum/` — pacote Python instalável (CLI `nuttyum`)
- `nuttyum.py` — shim de compatibilidade
- `agents.toml` — definição declarativa dos agentes
- SQLite (stdlib `sqlite3`) — estado persistente em `.worktrees/nuttyum.sqlite3`

## Start the bridge

> **Importante para o Core (Devin):** nunca tente reiniciar o bridge por conta
> própria. Se o bridge cair ou precisar de ser reiniciado (ex.: após mudanças no
> código), **peça ao utilizador para reiniciá-lo** com `uv run nuttyum serve`. O
> subprocesso do bridge herda o contexto do terminal do utilizador; tentar subi-lo
> a partir do Core não funciona de forma fiável.

Via CLI (recomendado):

```powershell
uv run nuttyum serve
```

Via módulo:

```powershell
uv run python -m nuttyum
```

Via shim (compatibilidade):

```powershell
uv run python nuttyum.py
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

- Name: `nuttyum`
- URL: `http://127.0.0.1:8000/mcp`
- Transport: Streamable HTTP

(Alternatively, use `.devin/config.json` with `mcpServers.nuttyum.url`.)

### Vibe

Vibe treats HTTP MCP servers as OAuth by default. Add a static `Authorization` header to bypass the login prompt:

```powershell
vibe mcp add nuttyum --url http://127.0.0.1:8000/mcp --header "Authorization=Bearer none"
```

To remove/re-register:

```powershell
vibe mcp remove nuttyum
vibe mcp add nuttyum --url http://127.0.0.1:8000/mcp --header "Authorization=Bearer none"
```

### Codex

O codex-cli 0.145+ suporta streamable HTTP nativamente:

```powershell
codex mcp add nuttyum --url http://127.0.0.1:8000/mcp
```

## Workflow padrão de delegação

Siga este fluxo em todas as delegações:

1. (Opcional) `nuttyum_suggest_delegation(task)` — obtém um plano.
2. (Opcional) `nuttyum_estimate_turns(task)` — verifica o orçamento de turnos.
3. `nuttyum_list_agents()` — confirma que o agente desejado está `available`.
4. `nuttyum_delegate(agent, task, model=None, task_type="...", complexity="...")`.
   - Use `model` só quando houver uma razão específica; deixe o bridge escolher.
   - Use `task_type` e `complexity` para ativar o selector.
5. `nuttyum_wait(job_id, max_wait_seconds=120, tail_lines=50)` — bloqueia até terminal, raise_hand ou timeout.
6. Se `status == "waiting_for_answer"`:
   - Analisa `pending_question`.
   - `nuttyum_answer(job_id, resposta)` com a informação que falta.
   - Volta ao passo 5.
7. Quando terminado, inspeciona `result` e o `log` (se necessário, `nuttyum_get_log`).
8. Se o resultado for insuficiente, `nuttyum_redelegate(job_id, nova_tarefa)` ou novo `nuttyum_delegate`.
9. Se for para integrar, `nuttyum_merge(job_id, target_branch="main")`.

> **Dica:** use `nuttyum_wait` em vez de chamar `nuttyum_status` em loop. `nuttyum_wait` faz o polling eficiente e já devolve o log final.

## Escolher agente e modelo

Se não souberes qual agente, usa `nuttyum_list_agents()` para ver os perfis. Cada perfil tem:
- `role`: `junior_rapid` (vibe) ou `specialist_deep` (codex/devin).
- `cost`: `cheap` (vibe, devin free) ou `expensive` (codex, devin pago).
- `available`: se o binário está no `PATH`.
- `models_supported`: modelos permitidos/descobertos.
- `model_details`: pricing, capabilities, cost_benefit.

### Critérios de escolha de `task_type` + `complexity`

| `task_type` | Capacidade principal | Quando usar |
|---|---|---|
| `planning` | raciocínio + tool_use | planear uma arquitetura, dividir uma feature |
| `coding` | code_quality | implementar/refactor/debug de código |
| `research` | reasoning | pesquisar, sumarizar, comparar opções |
| `debug` | code_quality + tool_use | encontrar e corrigir bugs |
| `simple` | equilibrado | tarefas pequenas e bem definidas |

| `complexity` | Significado | Gate mínimo de capability |
|---|---|---|
| `low` | tarefa pequena, bem definida | 2.0 |
| `medium` | alguma ambiguidade, múltiplos passos | 3.0 |
| `high` | arquitetura, muitos ficheiros, raciocínio profundo | 3.8 |

O selector prefere: 1) modelos gratuitos que passam o gate, 2) modelos pagos que passam o gate (melhor cost/benefit), 3) modelos gratuitos abaixo do gate, 4) modelos pagos abaixo do gate (mais baratos).

## Como escrever uma boa tarefa

O texto da `task` é o único input que o subagente recebe. Escreve-o como se fosses delegar a um colega:

1. **Contexto em 1-2 frases:** o que estamos a fazer e porquê.
2. **Objetivo concreto:** o que deve ser produzido (ficheiro, função, teste, resposta).
3. **Critérios de aceitação:** o que significa "pronto".
4. **Restrições:** não alterar X, manter Y compatível, usar Z padrão.
5. **Referências:** caminhos de ficheiros relevantes, nomes de funções, testes a manter/passar.
6. **Sinal de finalização:** "quando terminares, chama `nuttyum_done` com um sumário do que fizeste e quais ficheiros alteraste."

Exemplo de boa tarefa:

> "Implementa a função `parse_agent_toml(path: Path) -> dict` no módulo `nuttyum/agents.py`. A função deve ler o ficheiro TOML e devolver um dicionário de `AgentDef`. Usa a stdlib `tomllib`. Mantém compatibilidade com `load_agents`. Adiciona um teste unitário em `tests/test_agents.py`. Quando terminares, chama `nuttyum_done` com o sumário das alterações."

Exemplo de má tarefa:

> "Arranja o código." (demasiado vago; o subagente pode perder turnos a perguntar.)

## Para subagentes (Vibe, Codex, etc.)

Se estás a correr dentro de um worktree, estas regras aplicam-se a ti:

- O teu espaço de trabalho é o `worktree` indicado no prompt. Faz todas as alterações lá dentro.
- Podes usar as ferramentas MCP do `nuttyum`:
  - `nuttyum_raise_hand(job_id, question)`: quando estás bloqueado, em dúvida, ou precisas de decisão do Core. Seja específico.
  - `nuttyum_get_answer(job_id)`: lê a resposta do Core. Se estiver vazia, espera alguns segundos e tenta de novo.
  - `nuttyum_done(job_id, result)`: chama quando a tarefa está concluída. O `result` deve ser um sumário estruturado.
  - `nuttyum_get_log(job_id, lines=50)`: podes usar para ver o teu próprio log se precisares de debug.
- Não inicies outro Nuttyum. O bridge já está a correr em `http://127.0.0.1:8000/mcp`.
- Não saias do worktree. Não corras comandos globais que afetem o repo principal (usa sempre paths relativos ao worktree).
- Se a tarefa tiver vários passos, faz-os sequencialmente e sinaliza progresso no `result`.
- Se errares, levanta a mão com a descrição do erro e o que tentaste.

## Bridge tools — referência rápida

### Planeamento / informação

| Tool | Para quê | Quando usar |
|---|---|---|
| `nuttyum_list_agents()` | Lista agentes, disponibilidade, modelos e pricing. | Antes de delegar para confirmar escolhas. |
| `nuttyum_suggest_delegation(task)` | Sugere um plano de delegação. | Quando a tarefa é grande e tens dúvidas em como dividi-la. |
| `nuttyum_estimate_turns(task)` | Estima `max_turns` para a tarefa. | Para validar se o orçamento é suficiente. |

### Delegação

| Tool | Para quê | Notas |
|---|---|---|
| `nuttyum_delegate(agent, task, model, task_type, complexity)` | Cria um job e inicia o agente. | Use `task_type`+`complexity` em vez de `model`. |
| `nuttyum_delegate_parallel(tasks_json)` | Delega várias tarefas em paralelo. | `tasks` é JSON array de `{"agent": "...", "task": "..."}`. |
| `nuttyum_redelegate(job_id, new_task)` | Novo job a partir do branch do anterior. | Usa quando o resultado precisa de iteração. |

### Ciclo de vida e observabilidade

| Tool | Para quê | Quando usar |
|---|---|---|
| `nuttyum_wait(job_id, max_wait_seconds, tail_lines)` | Bloqueia até terminal, raise_hand ou timeout. | SEMPRE após `nuttyum_delegate`. |
| `nuttyum_status(job_id)` | Ver estado, pending_question, result. | Para verificações rápidas quando não queres bloquear. |
| `nuttyum_get_log(job_id, lines)` | Últimas linhas do log. | Para diagnosticar falhas. |
| `nuttyum_terminal_command(job_id)` | Comando para seguir o log em terminal local. | Quando queres ver em tempo real. |
| `nuttyum_list_jobs()` | Lista todos os jobs. | Visão geral. |

### Mão levantada

| Tool | Quem chama | Para quê |
|---|---|---|
| `nuttyum_raise_hand(job_id, question)` | Subagente | Pede ajuda ao Core. |
| `nuttyum_get_answer(job_id)` | Subagente | Lê a resposta do Core. |
| `nuttyum_answer(job_id, answer)` | Core | Responde a uma mão levantada. |

### Controlo e cleanup

| Tool | Para quê |
|---|---|
| `nuttyum_cancel(job_id, remove_worktree)` | Mata o job. |
| `nuttyum_pause(job_id)` / `nuttyum_resume(job_id)` | Pausa/resume soft. |
| `nuttyum_merge(job_id, target_branch)` | Merge do branch do worktree. |
| `nuttyum_cleanup(older_than_seconds)` | Remove worktrees/logs de jobs terminados. |
| `nuttyum_summary()` | Estatísticas por agente. |

## CLI commands

```powershell
uv run nuttyum serve                          # sobe o servidor MCP
uv run nuttyum discover [--force]             # descobre agentes, modelos, pricing e benchmarks
uv run nuttyum delegate <agent> <task> [--model X] [--task-type planning] [--complexity high]  # delega com auto-seleção de modelo
uv run nuttyum status <job_id>                # status de um job
uv run nuttyum wait <job_id> [--timeout 120]  # bloqueia até terminar/raise_hand/timeout
uv run nuttyum cleanup [--older-than 60]      # remove worktrees/logs de jobs terminados
uv run nuttyum jobs                           # lista todos os jobs

> **Auto-cleanup:** o bridge remove automaticamente worktrees de jobs
> terminados ao iniciar (`nuttyum serve`). Worktrees de jobs com menos de 60s
> de término são preservados para dar tempo ao Core de ler o resultado.
uv run nuttyum logs <job_id> [--lines N]      # últimas linhas do log
```

## Importante: interagindo com o Devin CLI

**Sempre que precisar interagir com o Devin CLI** (rodar comandos, checar auth, listar modelos, etc.), **use `nuttyum_delegate` com o agente `devin`.** O Core (Devin) não tem acesso direto às credenciais do Devin CLI no subprocesso — o `devin auth status` funciona mas `devin models list` falha com "Not logged in" quando chamado via `subprocess.run` a partir do bridge. Delegar para o agente `devin` via `nuttyum_delegate("devin", "...")` funciona porque o subprocesso do agente herda o contexto interativo correto.

## Discovery de agentes (`nuttyum discover`)

O comando `nuttyum discover` gera `.worktrees/agents.discovered.toml` (cache incremental, gitignored) com:

- **Agentes instalados** (detectados via `shutil.which`)
- **Modelos disponíveis** por agente:
  - devin: `devin models list` (via `nuttyum_delegate` — ver nota acima)
  - codex: `~/.codex/models_cache.json` + `~/.codex/config.toml` (default)
  - vibe: só o que o utilizador definir em `allowed_models` no `agents.toml`
- **Pricing**: do Devin (autoritativo) ou do OpenRouter (estimativa, marcada com `pricing_source = "openrouter_estimate"`)
- **Benchmarks** do OpenRouter (`GET /api/v1/models`, público):
  - `coding_index` → capability `code_quality` (1-5)
  - `agentic_index` → capability `tool_use` (1-5)
  - `intelligence_index` → capability `reasoning` (1-5)
  - `cost_benefit` = `coding_index / completion_per_mt`

### Cache incremental (não descarta por dia)

O cache **persiste indefinidamente** e é atualizado de três formas:

1. **`nuttyum discover --force`**: refresh completo. Re-busca tudo (CLIs + OpenRouter). Use quando quiser re-sincronizar pricing/benchmarks.
2. **`nuttyum discover --verify`**: checa só quais modelos ainda existem em cada CLI, remove os que saíram do catálogo, adiciona novos (sem pricing). Não faz chamadas ao OpenRouter. Rápido. **Roda automaticamente no startup do bridge (`nuttyum serve`)** se o cache já existe.
3. **Lazy refresh (automático)**: quando `nuttyum_delegate(model=X)` é chamado e o cache daquele modelo tem mais de 1 dia, o bridge faz **uma** chamada ao OpenRouter (que retorna todos os modelos de uma vez) e atualiza **todos** os modelos stale do cache, não só o pedido. Evita fetches repetidos quando múltiplos modelos são usados em sequência.

Cada modelo no cache tem `cached_at` (timestamp do último refresh individual).

### `allowed_models` no `agents.toml`

O utilizador pode restringir quais modelos um agente pode usar:

```toml
[agents.devin]
allowed_models = ["claude-opus-5", "gpt-5.6-luna", "glm-5.2"]

[agents.codex]
allowed_models = ["gpt-5.6-luna", "gpt-5.6-terra"]
```

Se `allowed_models` está vazio ou ausente, todos os modelos descobertos são permitidos. O `nuttyum_delegate(agent, task, model=...)` valida o modelo contra `allowed_models` e os modelos descobertos antes de criar o job.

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

8 testes que sobem o bridge como subprocess em porta livre e validam end-to-end com Vibe e Codex reais. Testes pulam automaticamente se o agente necessário não está no PATH.

Última execução completa: 8/8 OK em ~176s — commit `dfd59db`.

## Known issues

- `nuttyum_get_log` currently shows the command header repeated several times in the log file. This is a subprocess I/O detail that still needs cleanup.
- `vibe` is invoked with `--max-turns` estimated from the task. Tasks that require a long `nuttyum_raise_hand`/`nuttyum_get_answer` loop may need a higher value.
- `codex exec` não tem `--max-turns` nativo: o orçamento de turnos vai só no prompt como orientação textual.
- O sandbox do Codex no Windows (`-s workspace-write`) está quebrado no codex-cli 0.145 (`codex-windows-sandbox-setup.exe` não encontrado). O bridge usa `--dangerously-bypass-approvals-and-sandbox` como workaround; o worktree já isola o filesystem.
- A flag `--no-alt-screen` foi removida no codex-cli 0.145 e não deve ser usada.
- O subprocesso do agente é iniciado com `stdin=DEVNULL` para evitar que o `codex exec` tente ler input adicional do stdin.
- `devin models list` falha com "Not logged in" quando chamado via `subprocess.run` a partir do bridge, mesmo com `devin auth status` funcionando. Workaround: delegar a listagem de modelos para o agente `devin` via `nuttyum_delegate` (ver nota acima). O `nuttyum discover` reporta o agente como `available` com `auth_status = "logged_in"` mas `models_error` se a listagem falhar.
