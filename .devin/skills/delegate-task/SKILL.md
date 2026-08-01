---
name: delegate-task
description: Delegate a task to an agent (Vibe, Codex, or Devin) through the Nuttyum and wait for the result.
---

# Nuttyum — Delegar uma tarefa

## When to use

- When you need to perform isolated work that another AI agent can handle (file creation, refactoring, testing, research, etc.).
- When you need to run Devin CLI commands (`devin auth status`, `devin models list`, etc.).
- When you want to parallelize independent subtasks.

## Before you start

1. Ensure the Nuttyum is running at `http://127.0.0.1:8000/mcp`.
   - If it is not running, invoke the `nuttyum-start` skill or ask the user to run `uv run nuttyum serve`.
   - Do NOT start the bridge yourself as the Core; the subprocess needs the user's terminal context.
2. Verify the target agent is available with `nuttyum_list_agents()` if you are unsure.

## Choose the agent and parameters

Use these guidelines when calling `nuttyum_delegate`:

| Task | Agent | `task_type` | `complexity` |
|---|---|---|---|
| Small, well-defined file/code change, scaffolding, exploration | `vibe` | `simple` or `coding` | `low` |
| Large feature, hard bug, architecture, complex reasoning | `codex` | `coding` | `high` |
| Research, summarization, comparison | `vibe` or `codex` | `research` | `medium` |
| Devin CLI commands (auth, models list, etc.) | `devin` | `simple` | `medium` |

- Prefer `task_type` + `complexity` instead of an explicit `model`. The bridge will auto-select.
- Only set `model` if the user requested it or you are explicitly testing a model.

## How to write the task

The `task` string is the only information the subagent receives. Make it self-contained:

1. **Context** (1-2 sentences): what we are doing and why.
2. **Concrete objective**: what must be produced (file, function, test, answer).
3. **Acceptance criteria**: what "done" means.
4. **Constraints**: do not change X, keep Y compatible, use Z standard.
5. **References**: relevant file paths, function names, tests to keep/pass.
6. **Closing instruction**: "When you finish, call `nuttyum_done` with a structured summary of what you did and which files you changed."

## Standard procedure

### 1. Delegate

Call `nuttyum_delegate` with the chosen `agent`, `task`, `task_type`, and `complexity`.

### 2. Wait

Immediately call `nuttyum_wait(job_id, max_wait_seconds=120, tail_lines=50)`.

Do not poll `nuttyum_status` in a loop — `nuttyum_wait` handles that.

### 3. Handle raised hands

If the returned status is `waiting_for_answer`:

1. Read `pending_question`.
2. Call `nuttyum_answer(job_id, your_answer)` with the missing information or decision.
3. Call `nuttyum_wait(job_id, ...)` again.

Repeat until the job reaches a terminal state.

### 4. Check the result

When the job is terminal (`completed`, `failed`, or `cancelled`):

1. Read `result`.
2. If the result is insufficient or the job failed, call `nuttyum_get_log(job_id, lines=100)` to inspect the log.
3. Decide the next step:
   - If the work is good and you need a continuation, call `nuttyum_redelegate(job_id, new_task)`.
   - If you need a different angle, call `nuttyum_delegate` again with a refined task.

### 5. Merge or cleanup (optional)

- To integrate the worktree branch into `main`, call `nuttyum_merge(job_id)` only if the user approved or the change is trivial and safe.
- To remove old worktrees and logs, call `nuttyum_cleanup(older_than_seconds=60)`.

## Common mistakes to avoid

- Do not call `nuttyum_status` in a loop — use `nuttyum_wait`.
- Do not start the bridge yourself as the Core.
- Do not merge work into `main` without user approval.
- Do not call Devin CLI commands directly from the Core; always delegate to the `devin` agent.

## Example

```json
{
  "nuttyum_delegate": {
    "agent": "vibe",
    "task": "Create a file called report.md in the worktree with a summary of agents.toml. Then call nuttyum_done with a short summary.",
    "task_type": "simple",
    "complexity": "low"
  }
}

// Then:
{
  "nuttyum_wait": {
    "job_id": "<job_id>",
    "max_wait_seconds": 120,
    "tail_lines": 50
  }
}
```
