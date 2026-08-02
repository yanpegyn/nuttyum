# Nuttyum 🜛

> **nuntium** *(latim)* — *substantivo neutro, acusativo de `nuntius`*: **mensagem, mensageiro, aquele que traz notícias.**
>
> O nome **Nuttyum** é uma homenagem ao papel do bridge: ser o *mensageiro* que leva tarefas da IA Core até os agentes delegados (Vibe, Codex, Devin CLI) e traz de volta os resultados. Créditos ao meu mano [@RubensCastelani](https://github.com/RubensCastelani) pela ideia do nome. 🜛
>
> **Curiosidade:** depois de termos escolhido o nome, descobrimos o projeto [speedyfoxai/nuntius-mcp](https://github.com/speedyfoxai/nuntius-mcp), com uma ideia e nome muito parecidos (`nuntius` é a forma nominativa da mesma raiz latina). Coincidência feliz — parece que a metáfora do *mensageiro* se impôs. 😊

## O que é 🤔

O **Nuttyum** é uma **ponte MCP** (Model Context Protocol) que permite a uma **IA Core** **delegar e orquestrar tarefas** para outros agentes de IA em CLI — **Vibe**, **Codex** e o próprio **Devin CLI** — que correm como subprocessos isolados no teu próprio ambiente.

> 💡 **A Core é só uma sugestão.** O exemplo principal usa o [Devin Desktop](https://devin.ai) como Core, mas dentro do Devin Desktop podes escolher **outra IA via ACP** (Agent Client Protocol) para fazer esse papel. Qualquer cliente que fale MCP e consiga chamar as tools do bridge pode ser a Core. E atenção: o **Devin CLI** é também um dos agentes delegáveis — não tem de ser a Core.

Em vez de a IA Core fazer tudo sozinha, ela **delega** trabalho isolável a agentes mais baratos/rápidos (Vibe) ou mais profundos (Codex, Devin CLI), acompanha o progresso, responde a pedidos de ajuda ("mão levantada") e integra os resultados — tudo através de um único servidor MCP partilhado por todos os clientes.

### Para quê serve 🎯

- **Distribuir trabalho** entre vários agentes de IA com perfis e custos diferentes (cheap vs. expensive, rápido vs. profundo).
- **Isolar cada tarefa** num `git worktree` próprio — sem risco de os agentes pisarem uns nos outros nem no repo principal.
- **Manter estado persistente** (SQLite) de jobs, perguntas, respostas e resultados — sobrevive a reinícios do bridge.
- **Comunicação bidirecional** Core ↔ subagente: o agente pode "levantar a mão" e pedir esclarecimento; a Core responde sem interromper o fluxo.
- **Auto-seleção de modelo** por tipo de tarefa e complexidade, com cache incremental de pricing e benchmarks do OpenRouter.
- **Observabilidade** completa: logs, duração, `cost_tier`, sumários por agente.

### Como funciona ⚙️

```mermaid
flowchart LR
    Core["🧠 IA Core<br/>(qualquer cliente MCP)"] <-->|"MCP · Streamable HTTP<br/>delegate / wait / answer / merge ..."| Bridge["🜛 Nuttyum<br/>bridge"]
    Bridge -->|subprocesso| Vibe["⚡ Vibe<br/>(cheap, rápido)"]
    Bridge -->|subprocesso| Codex["🔬 Codex<br/>(deep, caro)"]
    Bridge -->|subprocesso| Devin["🤖 Devin CLI<br/>(deep)"]
    Vibe -.-> WT["📂 git worktree isolado"]
    Codex -.-> WT
    Devin -.-> WT
```

Cada delegação cria um job, um worktree e um subprocesso. O Nuttyum expõe ~20 tools para delegar, esperar, cancelar, pausar, responder, fazer merge e limpar. Tudo corre em `127.0.0.1` — sem sair da tua máquina.

## O que já funciona

- **Pacote instalável `src/nuttyum/`** com CLI própria (`nuttyum serve`, `nuttyum delegate`, `nuttyum status`, `nuttyum jobs`, `nuttyum logs`).
- **Agentes declarativos em `agents.toml`** — adicione ou ajuste agentes sem mexer no código.
- **Estado persistente em SQLite** — jobs, perguntas, respostas e resultados sobrevivem a reinícios do bridge.
- **Sessões isoladas por tarefa** — cada delegação cria um `git worktree` em `.worktrees/<job-id>`.
- **Delegação para Vibe e Codex** — ambos via subprocesso, mesmo padrão.
- **Comunicação bidirecional Core ↔ Nuttyum** — `nuttyum_raise_hand` / `nuttyum_answer` / `nuttyum_get_answer`.
- **Orquestração rica** — `nuttyum_cancel`, `nuttyum_pause`/`nuttyum_resume`, `nuttyum_redelegate`, `nuttyum_delegate_parallel`, `nuttyum_merge`.
- **Observabilidade** — `nuttyum_summary`, timestamps, duração e `cost_tier` por job.
- **Reconciliação ao reiniciar** — jobs órfãos (PID morto) são marcados; histórico preservado.
- **Testes automatizados** — 16 testes unitários + 8 testes de integração com agentes reais.

## Estrutura do projeto

```
src/nuttyum/
  __init__.py
  __main__.py        # python -m nuttyum
  cli.py             # CLI argparse (nuttyum serve / delegate / status / jobs / logs)
  server.py          # FastMCP server + todas as tools
  sessions.py        # SessionStore SQLite (stdlib sqlite3)
  worktree.py        # git worktree create/remove/commit/merge
  agents.py          # carrega agents.toml (stdlib tomllib)
  prompts.py         # build_prompt para subagentes
agents.toml          # definição declarativa dos agentes
tests/               # testes unitários (agents, sessions, worktree)
it/                  # testes de integração (agentes reais via subprocess)
AUTO_REVIEW_TODOBOARD.md  # checklist de revisão com resultados dos testes
```

## Ferramentas do MCP

| Tool | Função |
|------|--------|
| `nuttyum_list_agents` | Lista os agentes disponíveis e seus perfis |
| `nuttyum_suggest_delegation` | Sugere um plano de delegação |
| `nuttyum_estimate_turns` | Estima quantos turnos serão necessários |
| `nuttyum_delegate` | Cria um worktree e inicia o agente |
| `nuttyum_status` | Verifica o status de um job |
| `nuttyum_wait` | Bloqueia até o job terminar, levantar a mão, ou timeout (com log tail) |
| `nuttyum_list_jobs` | Lista todos os jobs com `max_turns`, `duration`, `cost_tier` |
| `nuttyum_raise_hand` | O agente pede ajuda para a Core |
| `nuttyum_answer` | Core responde a uma pergunta do agente |
| `nuttyum_get_answer` | O agente lê a resposta da Core (one-shot) |
| `nuttyum_done` | O agente sinaliza conclusão da tarefa |
| `nuttyum_get_log` | Lê as últimas linhas do log do agente |
| `nuttyum_terminal_command` | Comando para acompanhar o log ao vivo |
| `nuttyum_cancel` | Cancela um job (terminate + status cancelled) |
| `nuttyum_pause` | Pausa soft (status only) |
| `nuttyum_resume` | Retoma um job pausado |
| `nuttyum_redelegate` | Cria novo job herdando o branch do anterior |
| `nuttyum_delegate_parallel` | Dispara múltiplos jobs concorrentes (JSON) |
| `nuttyum_merge` | Faz merge do branch do job em `main` |
| `nuttyum_summary` | Resumo por agente: total, sucesso, tempo médio |
| `nuttyum_cleanup` | Remove worktrees/logs de jobs terminados (preserva SQLite) |

## Quick start

### 1. Subir o bridge

Via CLI (recomendado):

```powershell
uv run nuttyum serve
```

Ou via módulo:

```powershell
uv run python -m nuttyum
```

O servidor fica em `http://127.0.0.1:8000/mcp`.

### 2. Registrar no Devin Desktop

- Name: `nuttyum`
- URL: `http://127.0.0.1:8000/mcp`
- Transport: Streamable HTTP

### 3. Registrar no Vibe

Vibe exige um header de autenticação para evitar o prompt OAuth:

```powershell
vibe mcp add nuttyum --url http://127.0.0.1:8000/mcp --header "Authorization=Bearer none"
```

### 4. Registrar no Codex

O codex-cli 0.145+ suporta streamable HTTP nativamente:

```powershell
codex mcp add nuttyum --url http://127.0.0.1:8000/mcp
```

### 5. Delegar uma tarefa

Via MCP (Devin):

```
nuttyum:nuttyum_delegate com agent=vibe, task="Create a file README.md ..."
```

Via CLI:

```powershell
uv run nuttyum delegate vibe "Create a file marker.txt with hello"
```

### 6. Acompanhar

```powershell
uv run nuttyum status <job_id>
uv run nuttyum logs <job_id>
uv run nuttyum jobs
```

#### Esperar sem sleep-polling (`nuttyum_wait`)

Em vez de ficar chamando `nuttyum_status` em loop com sleeps, use `nuttyum_wait` —
ela bloqueia no servidor até o job terminar, o agente levantar a mão, ou
atingir o timeout. Retorna o status final, o resultado e as últimas linhas
do log:

```powershell
uv run nuttyum wait <job_id> --timeout 300
```

Via MCP (Devin):

```
nuttyum:nuttyum_wait(job_id, timeout=300)
```

Se `wait_reason` for `raised_hand`, responda com `nuttyum_answer` e chame
`nuttyum_wait` novamente para continuar esperando.

Se o agente levantar a mão:

```
nuttyum:nuttyum_status(job_id)        # ver pending_question
nuttyum:nuttyum_answer(job_id, "resposta")
```

## Iniciar tudo com um clique (atalho na Área de Trabalho)

### Por que o bridge precisa rodar fora das IDEs

O `nuttyum` MCP Server precisa ser executado **por fora das IDEs** (Devin Desktop, VS Code, etc.). Quando o bridge é spawnado como subprocesso de uma IDE, ele herda o ambiente restrito dela — o que quebra permissões que os agentes delegados (Vibe, Codex, Devin CLI) precisam para:

- ler as credenciais do `devin` CLI (`devin auth status` retorna `Not logged in.` dentro da IDE, mas `Logged in` quando o bridge roda standalone);
- executar `git worktree` e subprocessos sem bloqueio de sandbox;
- acessar o PATH completo do usuário.

Por isso existe o script `.devin/start-nuttyum.ps1`: ele sobe o bridge como processo independente (janela hidden), aguarda o endpoint `http://127.0.0.1:8000/mcp` responder e só então devolve o controle.

### O atalho `DevinORK.lnk`

Foi criado um atalho em `%USERPROFILE%\Desktop\DevinORK.lnk` que automatiza o fluxo completo:

1. executa `.devin/start-nuttyum.ps1` (sobe o bridge fora da IDE);
2. em seguida abre o Devin Desktop.

Configuração do atalho:

| Campo | Valor |
|-------|-------|
| Target | `C:\WINDOWS\System32\WindowsPowerShell\v1.0\powershell.exe` |
| Arguments | `-WindowStyle Hidden -ExecutionPolicy Bypass -Command "& { . '<REPO>\.devin\start-nuttyum.ps1'; Start-Process '<DEVIN_EXE>' }"` |
| WorkingDirectory | `<REPO>` (raiz do projeto) |
| IconLocation | `<DEVIN_EXE>,0` |

Com `<REPO> = %USERPROFILE%\Projetos\nuttyum` e `<DEVIN_EXE> = %LOCALAPPDATA%\Programs\Devin\Devin.exe`.

### Como (re)criar o atalho

**Opção A — PowerShell (recomendado):**

```powershell
$repo = Join-Path $env:USERPROFILE "Projetos\nuttyum"
$devinExe = Join-Path $env:LOCALAPPDATA "Programs\Devin\Devin.exe"
$ws = New-Object -ComObject WScript.Shell
$lnk = $ws.CreateShortcut("$env:USERPROFILE\Desktop\DevinORK.lnk")
$lnk.TargetPath = "C:\WINDOWS\System32\WindowsPowerShell\v1.0\powershell.exe"
$lnk.Arguments = "-WindowStyle Hidden -ExecutionPolicy Bypass -Command ""& { . '$repo\.devin\start-nuttyum.ps1'; Start-Process '$devinExe' }"""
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

O bridge é um **coordenador multiagente compartilhado**: Devin/Core, Vibe e Codex são clientes independentes que precisam acessar a mesma sessão, o mesmo `job_id`, as mesmas perguntas e respostas. Um servidor stdio seria iniciado separadamente por cada cliente, criando instâncias isoladas do `SessionStore` e quebrando o fluxo `nuttyum_raise_hand` → `nuttyum_answer` → `nuttyum_get_answer`. HTTP local em `127.0.0.1` mantém um único estado compartilhado.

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
| `test_vibe_simple` | Delegação simples → arquivo criado → `nuttyum_done` |
| `test_vibe_raise_hand` | Via dupla `raise_hand`/`answer` (com retry por flakiness) |
| `test_codex_simple` | Delegação simples → arquivo criado → `nuttyum_done` |
| `test_codex_raise_hand` | Via dupla `raise_hand`/`answer` |
| `test_cancel_and_crash` | `nuttyum_cancel` + kill PID → reconciliação via exit code |
| `test_parallel` | `nuttyum_delegate_parallel` com 2 jobs concorrentes |
| `test_merge` | `nuttyum_merge` integrando branch do job em `main` |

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
- O SQLite fica em `.worktrees/nuttyum.sqlite3` (WAL mode).
- O `nuttyum_merge` faz `git add -A && git commit` no worktree antes do merge, pois os agentes não commitam.
- `nuttyum_status` reconcilia o exit code do processo: se o agente terminar sem chamar `nuttyum_done`, o bridge marca `completed` (exit 0) ou `failed` (exit ≠ 0).
- O subprocesso do agente é iniciado com `stdin=DEVNULL` para evitar que o `codex exec` tente ler input adicional do stdin.

## Known issues

- `nuttyum_get_log` mostra o cabeçalho do comando repetido no log. Detalhe de I/O do subprocesso que ainda precisa de cleanup.
- `vibe` é invocado com `--max-turns` estimado pela tarefa. Tarefas com loop `raise_hand`/`get_answer` longo podem precisar de mais turnos.
- `codex exec` não tem `--max-turns` nativo: o orçamento de turnos vai só no prompt como orientação textual.
- O sandbox do Codex no Windows (`-s workspace-write`) está quebrado no codex-cli 0.145 (`codex-windows-sandbox-setup.exe` não encontrado). O bridge usa `--dangerously-bypass-approvals-and-sandbox` como workaround; o worktree já isola o filesystem.
- A flag `--no-alt-screen` foi removida no codex-cli 0.145 e não deve ser usada.
