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
- **Testes automatizados** — 16 testes unitários + 8 testes de integração com agentes reais.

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
tests/               # testes unitários (agents, sessions, worktree)
it/                  # testes de integração (agentes reais via subprocess)
AUTO_REVIEW_TODOBOARD.md  # checklist de revisão com resultados dos testes
```

## Ferramentas do MCP

| Tool | Função |
|------|--------|
| `acp_list_agents` | Lista os agentes disponíveis e seus perfis |
| `acp_suggest_delegation` | Sugere um plano de delegação |
| `acp_estimate_turns` | Estima quantos turnos serão necessários |
| `acp_delegate` | Cria um worktree e inicia o agente ACP |
| `acp_status` | Verifica o status de um job |
| `acp_wait` | Bloqueia até o job terminar, levantar a mão, ou timeout (com log tail) |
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
| `acp_cleanup` | Remove worktrees/logs de jobs terminados (preserva SQLite) |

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

#### Esperar sem sleep-polling (`acp_wait`)

Em vez de ficar chamando `acp_status` em loop com sleeps, use `acp_wait` —
ela bloqueia no servidor até o job terminar, o agente levantar a mão, ou
atingir o timeout. Retorna o status final, o resultado e as últimas linhas
do log:

```powershell
uv run acp wait <job_id> --timeout 300
```

Via MCP (Devin):

```
acp_bridge:acp_wait(job_id, timeout=300)
```

Se `wait_reason` for `raised_hand`, responda com `acp_answer` e chame
`acp_wait` novamente para continuar esperando.

Se o ACP levantar a mão:

```
acp_bridge:acp_status(job_id)        # ver pending_question
acp_bridge:acp_answer(job_id, "resposta")
```

## Iniciar tudo com um clique (atalho na Área de Trabalho)

### Por que o bridge precisa rodar fora das IDEs

O `acp_bridge` MCP Server precisa ser executado **por fora das IDEs** (Devin Desktop, VS Code, etc.). Quando o bridge é spawnado como subprocesso de uma IDE, ele herda o ambiente restrito dela — o que quebra permissões que os agentes delegados (Vibe, Codex, Devin CLI) precisam para:

- ler as credenciais do `devin` CLI (`devin auth status` retorna `Not logged in.` dentro da IDE, mas `Logged in` quando o bridge roda standalone);
- executar `git worktree` e subprocessos sem bloqueio de sandbox;
- acessar o PATH completo do usuário.

Por isso existe o script `.devin/start-acp-bridge.ps1`: ele sobe o bridge como processo independente (janela hidden), aguarda o endpoint `http://127.0.0.1:8000/mcp` responder e só então devolve o controle.

### O atalho `DevinORK.lnk`

Foi criado um atalho em `C:\Users\pegyn\Desktop\DevinORK.lnk` que automatiza o fluxo completo:

1. executa `.devin/start-acp-bridge.ps1` (sobe o bridge fora da IDE);
2. em seguida abre o Devin Desktop.

Configuração do atalho:

| Campo | Valor |
|-------|-------|
| Target | `C:\WINDOWS\System32\WindowsPowerShell\v1.0\powershell.exe` |
| Arguments | `-WindowStyle Hidden -ExecutionPolicy Bypass -Command "& { . '<REPO>\.devin\start-acp-bridge.ps1'; Start-Process '<DEVIN_EXE>' }"` |
| WorkingDirectory | `<REPO>` (raiz do projeto) |
| IconLocation | `<DEVIN_EXE>,0` |

Com `<REPO> = C:\Users\pegyn\Projetos\ValidandoACPs` e `<DEVIN_EXE> = C:\Users\pegyn\AppData\Local\Programs\Devin\Devin.exe`.

### Como (re)criar o atalho

**Opção A — PowerShell (recomendado):**

```powershell
$repo = "C:\Users\pegyn\Projetos\ValidandoACPs"
$devinExe = "C:\Users\pegyn\AppData\Local\Programs\Devin\Devin.exe"
$ws = New-Object -ComObject WScript.Shell
$lnk = $ws.CreateShortcut("$env:USERPROFILE\Desktop\DevinORK.lnk")
$lnk.TargetPath = "C:\WINDOWS\System32\WindowsPowerShell\v1.0\powershell.exe"
$lnk.Arguments = "-WindowStyle Hidden -ExecutionPolicy Bypass -Command ""& { . '$repo\.devin\start-acp-bridge.ps1'; Start-Process '$devinExe' }"""
$lnk.WorkingDirectory = $repo
$lnk.IconLocation = "$devinExe,0"
$lnk.Save()
```

**Opção B — manual:**

1. Botão direito na Área de Trabalho → Novo → Atalho.
2. Local: `powershell.exe`.
3. Nome: `DevinORK`.
4. Botão direito no atalho → Propriedades:
   - **Destino:** adicione os argumentos acima após `powershell.exe`.
   - **Iniciar em:** a raiz do projeto.
   - **Alterar ícone…:** aponte para `Devin.exe`.

## Por que Streamable HTTP, e não stdio

O bridge é um **coordenador multiagente compartilhado**: Devin/Core, Vibe e Codex são clientes independentes que precisam acessar a mesma sessão, o mesmo `job_id`, as mesmas perguntas e respostas. Um servidor stdio seria iniciado separadamente por cada cliente, criando instâncias isoladas do `SessionStore` e quebrando o fluxo `acp_raise_hand` → `acp_answer` → `acp_get_answer`. HTTP local em `127.0.0.1` mantém um único estado compartilhado.

## Testes

### Unitários (rápidos, sem agentes)

```powershell
uv run python -m unittest discover tests/ -v
```

16 testes cobrindo `agents.toml` parsing, SessionStore SQLite (persistência, via dupla, reconciliação) e worktree (create/remove/commit/merge).

### Integração (sobem bridge + disparam agentes reais)

```powershell
uv run python -m unittest discover -s it -t . -v
```

8 testes que sobem o bridge como subprocess em porta livre e validam end-to-end com Vibe e Codex reais:

> **Última execução completa: 8/8 OK em ~176s** — commit `dfd59db`

| Teste | O que valida |
|-------|-------------|
| `test_vibe_simple` | Delegação simples → arquivo criado → `acp_done` |
| `test_vibe_raise_hand` | Via dupla `raise_hand`/`answer` (com retry por flakiness) |
| `test_codex_simple` | Delegação simples → arquivo criado → `acp_done` |
| `test_codex_raise_hand` | Via dupla `raise_hand`/`answer` |
| `test_cancel_and_crash` | `acp_cancel` + kill PID → reconciliação via exit code |
| `test_parallel` | `acp_delegate_parallel` com 2 jobs concorrentes |
| `test_merge` | `acp_merge` integrando branch do job em `main` |

Testes pulam automaticamente se o agente necessário não está no PATH. Tempo total: ~3 min.

## Configuração de agentes

`agents.toml` define cada agente declarativamente. Placeholders interpolados nos `args`:

- `{prompt}` — prompt construído pelo bridge
- `{worktree}` — caminho do git worktree
- `{max_turns}` — orçamento de turnos estimado
- `{job_id}` — id do job

```toml
[agents.vibe]
role = "generalist_fast"
cost = "cheap"
exec = "vibe"
args = ["-p", "{prompt}", "--workdir", "{worktree}", "--auto-approve", "--trust", "--max-turns", "{max_turns}", "--output", "text"]
use_for = ["tarefas_rapidas", "setup", "boilerplate"]

[agents.codex]
role = "specialist_deep"
cost = "expensive"
exec = "codex"
# --dangerously-bypass-approvals-and-sandbox é necessário no Windows porque
# codex-windows-sandbox-setup.exe não está disponível no codex-cli 0.145,
# fazendo -s workspace-write falhar em toda operação de escrita. O worktree
# já fornece isolamento de filesystem.
args = ["exec", "-C", "{worktree}", "--dangerously-bypass-approvals-and-sandbox", "{prompt}"]
use_for = ["features_grandes", "raciocinio_complexo", "debug_dificil"]
limits = "use com moderacao por custo"
```

## Notas

- O bridge faz `loopback` em `127.0.0.1` apenas. Sem autenticação para o protótipo local. **HTTP é intencional**: o tráfego nunca sai da máquina, e HTTPS com cert auto-assinado adicionaria complexidade (geração/config de cert, renovação) sem benefício de segurança real — pelo contrário, acostumaria os clientes a aceitar certs inválidos. Se o bridge passar a escutar em `0.0.0.0` ou numa rede compartilhada, remover o `NOSONAR` em `cli.py`/`server.py` e implementar HTTPS.
- O SQLite fica em `.worktrees/acp_bridge.sqlite3` (WAL mode).
- O `acp_merge` faz `git add -A && git commit` no worktree antes do merge, pois os agentes não commitam.
- `acp_status` reconcilia o exit code do processo: se o agente terminar sem chamar `acp_done`, o bridge marca `completed` (exit 0) ou `failed` (exit ≠ 0).
- O subprocesso do agente é iniciado com `stdin=DEVNULL` para evitar que o `codex exec` tente ler input adicional do stdin.

## Known issues

- `acp_get_log` mostra o cabeçalho do comando repetido no log. Detalhe de I/O do subprocesso que ainda precisa de cleanup.
- `vibe` é invocado com `--max-turns` estimado pela tarefa. Tarefas com loop `raise_hand`/`get_answer` longo podem precisar de mais turnos.
- `codex exec` não tem `--max-turns` nativo: o orçamento de turnos vai só no prompt como orientação textual.
- O sandbox do Codex no Windows (`-s workspace-write`) está quebrado no codex-cli 0.145 (`codex-windows-sandbox-setup.exe` não encontrado). O bridge usa `--dangerously-bypass-approvals-and-sandbox` como workaround; o worktree já isola o filesystem.
- A flag `--no-alt-screen` foi removida no codex-cli 0.145 e não deve ser usada.
