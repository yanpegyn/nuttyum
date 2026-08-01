# Validando ACPs — ACP Bridge

Experimento de **Agent Communication Protocol (ACP)** para delegar tarefas de uma IA Core (Devin) para outros agentes, como **Vibe** e **Codex**, usando um bridge MCP escrito com [FastMCP](https://gofastmcp.com).

## O que já funciona

- **Sessões isoladas por tarefa**  
  Cada delegação cria um `git worktree` em `.worktrees/<job-id>`, garantindo que o agente ACP não suje o repositório principal.

- **Registro automático de jobs**  
  O bridge guarda `job_id`, agente, tarefa, PID, diretório de trabalho, status e resultado.

- **Orquestração com MCP**  
  O Devin chama o bridge como um servidor MCP via Devin Desktop (ou `.devin/config.json`) e dispara tarefas.

- **Delegação para Vibe (experimental)**  
  - Cria o worktree.
  - Inicia o Vibe com `--auto-approve`, `--trust` e limite de turnos.
  - Captura stdout/stderr em `.worktrees/<job-id>.log`.
  - Vibe consegue criar arquivos e executar tarefas no worktree.

- **Comunicação bidirecional Core ↔ ACP**  
  - O agente ACP pode **levantar a mão** com `acp_raise_hand(job_id, question)`.
  - A Core responde com `acp_answer(job_id, answer)`.
  - O agente lê a resposta com `acp_get_answer(job_id)`.
  - A Core monitora via `acp_status` e `acp_pending_question`.

- **Sugestão de delegação**  
  `acp_suggest_delegation(task)` devolve um plano com quem faz o quê (Vibe para partes rápidas, Codex para partes profundas, Devin para integrar).

- **Estimativa flexível de turnos**  
  `acp_estimate_turns(task)` calcula um orçamento de turnos com base no tamanho e nas palavras-chave da tarefa. O agente Vibe é informado desse orçamento e pode pedir mais via `acp_raise_hand`.

- **Ferramentas de acompanhamento**  
  - `acp_list_jobs` — lista todos os jobs.
  - `acp_status(job_id)` — status completo, pergunta pendente e resposta pronta.
  - `acp_get_log(job_id, lines)` — últimas linhas do log do agente.
  - `acp_terminal_command(job_id)` — comando para fazer `tail` no log no terminal do Devin Desktop.

## Ferramentas do MCP

| Tool | Função |
|------|--------|
| `acp_list_agents` | Lista os agentes disponíveis e seus perfis |
| `acp_suggest_delegation` | Sugere um plano de delegação |
| `acp_estimate_turns` | Estima quantos turnos serão necessários |
| `acp_delegate` | Cria um worktree e inicia o agente ACP |
| `acp_status` | Verifica o status de um job |
| `acp_list_jobs` | Lista todos os jobs ativos/finalizados |
| `acp_raise_hand` | ACP pede ajuda para a Core |
| `acp_answer` | Core responde a uma pergunta do ACP |
| `acp_get_answer` | ACP lê a resposta da Core |
| `acp_done` | ACP sinaliza conclusão da tarefa |
| `acp_get_log` | Lê o log do agente |
| `acp_terminal_command` | Comando para acompanhar o log |

## Quick start

### 1. Subir o bridge

```powershell
uv run python acp_bridge.py
```

O servidor fica em `http://127.0.0.1:8000/mcp`.

### 2. Registrar no Devin Desktop

- Name: `acp_bridge`
- URL: `http://127.0.0.1:8000/mcp`
- Transport: Streamable HTTP

A visualização no Devin Desktop (inclusive terminais) já funciona após o cadastro.

### 3. Registrar no Vibe

Vibe exige um header de autenticação para evitar o prompt OAuth:

```powershell
vibe mcp add acp_bridge --url http://127.0.0.1:8000/mcp --header "Authorization=Bearer none"
```

### 4. Delegar uma tarefa

No Devin:

```
pedir para acp_bridge:acp_delegate com agent=vibe, task="Create a file README.md ..."
```

Ou via `mcp_call_tool`.

### 5. Acompanhar

```
acp_bridge:acp_status(job_id)
acp_bridge:acp_get_log(job_id)
```

Se o ACP levantar a mão:

```
acp_bridge:acp_status(job_id)  # ver pending_question
acp_bridge:acp_answer(job_id, "resposta")
```

## O que ainda não é perfeito

- **Log duplicado**: o arquivo de log `.worktrees/<job-id>.log` repete o cabeçalho. É um detalhe de I/O do `subprocess.Popen` que ainda precisa ser ajustado.
- **Codex**: ainda não integrado como ACP consumidor do bridge. `codex exec` roda, mas sem acesso às tools do bridge.
- **MCP OAuth**: o workaround é o header `Authorization=Bearer none` no Vibe.

## Próximos passos

1. Limpar o log do agente.
2. Integrar Codex como agente ACP com MCP.
3. Persistir o estado dos jobs em disco/Redis em vez de memória.
4. Adicionar `acp_pause`/`acp_resume` para maior controle da Core.
