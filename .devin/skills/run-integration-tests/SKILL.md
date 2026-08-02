---
name: run-integration-tests
description: Run the Nuttyum integration test suite (it/) that spins up the bridge and delegates real tasks to Vibe and Codex.
---

# Run Integration Tests

## When to use

- After changes to `src/nuttyum/server.py`, `agents.toml`, `src/nuttyum/sessions.py`, `src/nuttyum/worktree.py`, or `src/nuttyum/prompts.py`
- Before committing a feature that touches delegation, raise_hand/answer, cancel, merge, or parallel
- To verify the bridge still works end-to-end with real agents

## Prerequisites

1. **`vibe` and `codex` must be on PATH.** Tests auto-skip if an agent is missing, but a full green run requires both.
2. **Port 8000 must be free** (or any port — the test harness uses a free port, but make sure no stale bridge is running).
3. **No uncommitted changes to `agents.toml`** — the bridge loads it at startup; mid-test changes won't take effect.

## Procedure

### Step 1: Kill any stale bridge

```powershell
netstat -ano | findstr :8000
# if something is listening:
taskkill /PID <PID> /F
```

### Step 2: Run the suite

```powershell
uv run python -m unittest discover -s it -t . -v
```

This takes approximately **3 minutes** (8 tests, real agent subprocesses).

### Step 3: Interpret results

- **8/8 OK** — all good, safe to commit.
- **Skipped tests** — an agent is not on PATH. Install it or accept the partial run.
- **`test_vibe_raise_hand` FAIL** — this test is resilient (retries 2x, accepts completion without raise_hand), but Vibe can still occasionally fail to connect to MCP. Re-run just that test:
  ```powershell
  uv run python -m unittest it.test_vibe_raise_hand -v
  ```
- **`test_parallel` FAIL** — requires at least 1 of 2 jobs to complete. If both fail, Vibe may be overloaded or rate-limited. Re-run.
- **`test_merge` FAIL** — check if `main` has uncommitted changes that conflict with the merge. The test cleans up after itself, but a dirty `main` can break it.

### Step 4: Run unit tests too (fast, <1s)

```powershell
uv run python -m unittest discover tests/ -v
```

16 tests, no agents needed.

## What each test validates

| Test | Validates |
|------|-----------|
| `test_vibe_simple` | Delegate → file created → `nuttyum_done` called |
| `test_vibe_raise_hand` | `raise_hand` → `answer` → `get_answer` → file created |
| `test_codex_simple` | Delegate → file created → `nuttyum_done` called |
| `test_codex_raise_hand` | `raise_hand` → `answer` → `get_answer` → file created |
| `test_cancel_and_crash` | `nuttyum_cancel` marks cancelled; killed PID reconciled as failed |
| `test_parallel` | `nuttyum_delegate_parallel` with 2 concurrent jobs |
| `test_merge` | `nuttyum_merge` integrates worktree branch into `main` |

## How the harness works

- `it/ithelpers.py` → `BridgeFixture` starts the bridge as a subprocess on a **free port** (not 8000), so it doesn't conflict with a dev bridge.
- `IntegrationTestCase` (async) creates a `FastMCP Client` per test, connects to the test bridge.
- `require_agents` on each test class checks `agents.toml` + PATH and skips if missing.
- Tests poll `nuttyum_status` with timeout (120s for completion, 60-90s for raise_hand).

## Common pitfalls

- **Don't run with `pytest`** — the project uses `unittest` only. There's no `conftest.py` for pytest.
- **Don't forget `-t .`** — without `--top-level-directory .`, the `it/` package won't be importable.
- **Don't run unit and integration tests together** with a single `discover` call — they have different top-level dirs. Run them separately.
