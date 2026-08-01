# PLAN — Melhorar a decisão de delegação do ACP Bridge

> Status: proposta em avaliação. Gerado pelo Core (Devin) em 2026-08-01.
> Objetivo: melhorar (1) a **classificação** de cada ferramenta de IA disponível
> e (2) a **decisão de delegação** de tarefas, e (3) permitir **iniciar cada
> agente com um LLM específico**.

## Contexto atual

- `agents.toml` descreve cada agente com `role`, `cost` (string livre), `use_for`
  (lista de tags soltas) e `limits`. <ref_file file="agents.toml" />
- `acp_suggest_delegation(task)` roteia por **keyword matching** com 3 branches
  hardcoded (`refactor/pesquisar` → vibe+devin; `implementar/sistema` →
  vibe+codex+devin; default → vibe+devin).
  <ref_snippet file="acp_bridge/server.py" lines="230-247" />
- `acp_estimate_turns(task)` estima o orçamento de turnos por contagem de
  palavras + keywords. <ref_snippet file="acp_bridge/server.py" lines="31-42" />
- `agent_profiles()` expõe os perfis ao Core via `acp_list_agents`.
  <ref_snippet file="acp_bridge/server.py" lines="65-84" />
- O startup do agente é `build_command()` em `agents.py`, que interpola
  `{prompt}`, `{worktree}`, `{max_turns}`, `{job_id}` nos `args` — **sem
  seletor de modelo**. <ref_snippet file="acp_bridge/agents.py" lines="21-38" />
- O `SessionStore` (SQLite) já grava `agent`, `task`, `status`, `max_turns`,
  `duration_seconds`, `cost_tier` por job — base para estatísticas históricas.

## Problemas identificados

1. **Classificação não comparável.** `cost = "cheap"` vs `"expensive"` é texto
   livre; `use_for` é uma lista de tags sem pesos. O Core não consegue ranquear
   agentes objetivamente.
2. **Decisão de delegação frágil.** 3 branches hardcoded cobrem só os casos que
   o autor previu; tudo o resto cai no default `vibe + devin`. Não usa o
   histórico real do SQLite.
3. **Sem seletor de LLM.** Cada CLI suporta escolher modelo, mas o bridge não
   expõe isso — todos os jobs rodam com o modelo default da CLI.
4. **Sem fallback gracioso.** Se o agente escolhido não está no PATH, o erro
   só aparece no `_start_process` (<ref_snippet file="acp_bridge/server.py"
   lines="89-96" />), depois da worktree já criada.

## Proposta

### Parte A — Schema enriquecido de agentes (`agents.toml`)

Tornar as dimensões **estruturadas e comparáveis**:

```toml
[agents.vibe]
role = "junior_rapid"
cost_tier = 1                       # 1=barato .. 3=caro (era string "cheap")
exec = "vibe"
args = ["-p", "{prompt}", "--workdir", "{worktree}", "--auto-approve",
        "--trust", "--max-turns", "{max_turns}", "--output", "text"]
model = "gpt-5-codex"               # default (novo)
models = ["gpt-5-codex", "claude-sonnet-4", "local"]   # suportados (novo)
model_env = "VIBE_ACTIVE_MODEL"     # como injetar o modelo via env (novo)
capabilities = { reasoning = 2, speed = 5, code_quality = 3,
                 tool_use = 4, context_window = 200000 }   # novo
use_for = ["exploration", "scaffolding", "small_refactor"]
limits = "pode errar; exige orientacao"
```

Novos campos: `cost_tier` (int), `capabilities` (dict de scores 1–5 +
`context_window`), `model` (default), `models` (lista de suportados),
`model_env` (nome da env var, quando a CLI não tem flag).

### Parte B — Router por scoring (substitui `_suggest_delegation_plan`)

1. **Classificador de task** → produz `task_category`
   (`exploration | scaffolding | complex_implementation | debug | refactor |
   research | review`) e `complexity` (1–3). Generaliza a heurística de turns
   que já existe.
2. **Scoring por agente** (apenas os `available`):

   ```
   score = w1 * capability_match(category)
         + w2 * (4 - cost_tier)
         + w3 * success_rate(category)        # do SessionStore
         - w4 * avg_turns(category)           # do SessionStore
   ```

3. **Saída**: ranking ordenado dos 2–3 melhores + subtasks sugeridas, em vez
   de um plano fixo. O Core decide, mas com evidência.
4. **Fallback gracioso**: agentes não-`available` são filtrados antes do
   scoring, e o router já devolve o #2 se o #1 falta.
5. **Aprendizado contínuo**: quanto mais o bridge roda, mais
   `success_rate`/`avg_turns` refletem a realidade do repositório — sem LLM
   no router.

### Parte C — Seleção de LLM por delegação

Mapeamento verificado das três CLIs (2026-08-01):

| CLI    | Mecanismo                                  |
|--------|--------------------------------------------|
| devin  | flag `--model <MODEL>` ou env `DEVIN_MODEL`|
| codex  | flag `-m <MODEL>` / `--model <MODEL>`      |
| vibe   | env `VIBE_ACTIVE_MODEL=<model>` (sem flag) |

Implementação:

- Placeholder `{model}` nos `args` (devin, codex) — interpolado em
  `build_command` com o modelo default do toml ou override da chamada.
- Campo `model_env` (vibe) — o `_start_process` já constrói `env`
  (<ref_snippet file="acp_bridge/server.py" lines="111-114" />); basta
  setar `env[model_env] = model` antes do `Popen`.
- Validação: se `model` pedido não está em `models`, rejeitar cedo com erro
  claro (antes de criar worktree).
- API: `acp_delegate(agent, task, model=None)` — `None` usa o default do
  agente; string faz override. Mantém o fluxo atual intacto.

### Parte D — Estatísticas históricas no perfil

`agent_profiles()` passa a incluir, por agente:

- `success_rate` (global e por `task_category`)
- `avg_turns`, `avg_duration_seconds`
- `jobs_total`

Computados a partir do `SessionStore`. O Core vê, no `acp_list_agents`, algo
como `"vibe | scaffolding: 92% sucesso, 8 turnos médio"` em vez de só
`"use_for: scaffolding"`.

## Plano de implementação (sugerido)

| Fase | Escopo                                          | Risco |
|------|-------------------------------------------------|-------|
| 1    | Parte C — seletor de LLM (isolado, baixo risco) | baixo |
| 2    | Parte A — schema enriquecido do `agents.toml`   | baixo |
| 3    | Parte D — stats históricas no perfil            | médio |
| 4    | Parte B — router por scoring                    | médio |

Cada fase com testes unitários em `tests/` (schema do toml, scoring, stats)
e, quando aplicável, testes de integração em `it/`.

## Questões em aberto

- Pesos `w1..w4` do scoring: defaults razoáveis vs. calibráveis via toml?
- `task_category` é inferida por keywords (como hoje) ou por um classificador
  mais robusto (ex.: embeddings / LLM leve)? Keyword é mais barato e
  determinístico; LLM é mais flexível mas custa um turno.
- `models` deve ser validado contra a conta do usuário, ou só contra a lista
  declarada no toml? (Validar contra a conta exige chamar a CLI; contra o
  toml é estático e barato.)
- Vale expor `acp_delegate(agent, task, model=...)` também no CLI
  `uv run acp delegate`?

## Nota sobre MCPs de pesquisa (Playwright / Brave Search)

Para o router decidir bem, ele precisa de **fatos sobre os agentes e seus
modelos** (capabilities, preços, context window, changelog de versões da
CLI). Hoje isso é hardcoded no `agents.toml`. MCPs de pesquisa seriam úteis
para:

- **Brave Search**: checar release notes / breaking changes das CLIs
  (ex.: a flag `--no-alt-screen` removida no codex 0.145, já documentada nos
  Known issues), preços correntes de modelos, novos modelos lançados.
  Leve, rápido, ideal para refresh periódico do `agents.toml`.
- **Playwright**: necessário só se a fonte não tiver API/HTML estático
  (ex.: dashboards com JS, páginas de pricing dinâmicas). Mais pesado e
  frágil; usar só quando o Brave não bastar.

**Recomendação**: registrar **Brave Search** no bridge (ou no Core) para
manter o `agents.toml` atualizado sem depender de edição manual; Playwright
só como fallback pontual. Nenhum dos dois pertence ao hot-path do router —
são ferramentas de **manutenção do catálogo de agentes**, não de decisão
por task.
