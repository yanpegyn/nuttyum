---
name: add-new-agent
description: Add a new agent to the Nuttyum by editing agents.toml, registering the MCP server in the agent's client, and writing an integration test.
---

# Add a New Agent

## When to use

- When you want to delegate tasks to a new CLI agent (e.g., `claude`, `gemini`, `aider`)
- When an existing agent's command-line flags have changed and you need to update `agents.toml`

## Procedure

### Step 1: Edit `agents.toml`

Add a new `[agents.<name>]` section. Required fields:

```toml
[agents.<name>]
role = "generalist_fast"       # or "specialist_deep"
cost = "cheap"                 # or "expensive"
exec = "<binary>"              # must be on PATH
args = ["<flag>", "{prompt}", "--workdir", "{worktree}", ...]
use_for = ["tarefas_rapidas"]  # descriptive tags
limits = "optional note"
```

**Available placeholders** (interpolated by `src/nuttyum/agents.py`):

| Placeholder | Replaced with |
|-------------|---------------|
| `{prompt}` | Full prompt built by `prompts.py` (includes job_id, task, MCP tool instructions, rules) |
| `{worktree}` | Absolute path to the git worktree for this job |
| `{max_turns}` | Estimated turn budget (integer) |
| `{job_id}` | The job ID (e.g., `nuttyum-abc12345`) |

**Important constraints:**

- The agent **must** be able to call MCP tools. If the agent's CLI doesn't support MCP servers, it won't be able to call `nuttyum_done`, `nuttyum_raise_hand`, etc. The bridge will still work (reconciliation via exit code), but the via dupla flow won't.
- Use `stdin=DEVNULL` is already handled by the bridge — don't add stdin redirection to the agent args.
- If the agent needs `--auto-approve` or `--trust` flags to avoid interactive prompts, include them in `args`.

### Step 2: Verify the agent is detected

```powershell
uv run python -c "from nuttyum.agents import load_agents; from pathlib import Path; a = load_agents(Path('agents.toml')); print(a['<name>'].is_available())"
```

Should print `True`. If `False`, the `exec` binary is not on PATH.

### Step 3: Register the bridge MCP in the agent's client

The agent's CLI must know about the `nuttyum` MCP server. The registration command depends on the agent:

```powershell
# Vibe (needs auth header to skip OAuth)
vibe mcp add nuttyum --url http://127.0.0.1:8000/mcp --header "Authorization=Bearer none"

# Codex (native streamable HTTP)
codex mcp add nuttyum --url http://127.0.0.1:8000/mcp

# Other agents: check their docs for MCP server registration
```

### Step 4: Test manually

Start the bridge and delegate a simple task:

```powershell
uv run nuttyum serve
# in another terminal:
uv run python -c "
import asyncio
from fastmcp import Client
async def main():
    async with Client('http://127.0.0.1:8000/mcp') as c:
        r = await c.call_tool('nuttyum_delegate', {'agent': '<name>', 'task': 'Create a file called test.txt with the text hello. Then call nuttyum_done.'})
        print(r.data)
asyncio.run(main())
"
```

Check:
- The job status reaches `completed` (not just exit 0 with `result: null`)
- The file was actually created in `.worktrees/<job_id>/`
- The agent called `nuttyum_done` (result is non-null)

If the agent terminates with exit 0 but `result: null`, it didn't call `nuttyum_done`. Check the log at `.worktrees/<job_id>.log` — likely the agent couldn't connect to the MCP server or doesn't support MCP tools.

### Step 5: Write an integration test

Create `it/test_<name>_simple.py`:

```python
"""Integration test: delegate a simple file-creation task to <name>."""

from __future__ import annotations
from pathlib import Path
from ithelpers import IntegrationTestCase


class Test<Name>Simple(IntegrationTestCase):
    require_agents = ["<name>"]

    async def test_<name>_creates_file_and_calls_done(self) -> None:
        result = await self.delegate(
            "<name>",
            "Create a file called it_<name>_simple.txt in the worktree with the text "
            "integration-test-ok. Then call nuttyum_done with a summary.",
        )
        job_id = result["job_id"]
        self.assertEqual(result["status"], "running")

        final = await self.wait_done(job_id, timeout=120)
        self.assertEqual(final["status"], "completed")
        self.assertIsNotNone(final["result"])

        marker = Path(final["worktree"]) / "it_<name>_simple.txt"
        self.assertTrue(marker.exists(), f"file not created: {marker}")
        self.assertEqual(marker.read_text().strip(), "integration-test-ok")
```

Run it:

```powershell
uv run python -m unittest it.test_<name>_simple -v
```

### Step 6: Update AGENTS.md

Add the new agent to the "Register the bridge in clients" section with the correct `mcp add` command.

### Step 7: Commit

```powershell
git add agents.toml it/test_<name>_simple.py AGENTS.md
git commit -m "feat: adiciona agente <name> ao bridge"
```

## Checklist

- [ ] `agents.toml` has `[agents.<name>]` with correct `exec` and `args`
- [ ] `is_available()` returns `True`
- [ ] MCP server registered in the agent's client
- [ ] Manual test: file created + `nuttyum_done` called (result non-null)
- [ ] `it/test_<name>_simple.py` created and passing
- [ ] AGENTS.md updated with registration command
- [ ] Committed
