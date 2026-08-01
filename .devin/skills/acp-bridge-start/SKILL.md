---
name: acp-bridge-start
description: Start the ACP Bridge MCP server (uv run acp serve) on http://127.0.0.1:8000/mcp, freeing the port if busy and verifying it is reachable.
allowed-tools:
  - exec
  - read
---

Start the ACP Bridge MCP server so that Devin Desktop, Vibe, and Codex can connect to `http://127.0.0.1:8000/mcp`.

## Steps

1. **Check if the bridge is already running** on port 8000:

   ```powershell
   netstat -ano | findstr :8000
   ```

   - If a process is already listening on `:8000`, the bridge is likely up. Verify with a quick HTTP probe (step 4) before doing anything else. If the probe succeeds, report that the bridge is already running and stop.
   - If a process is holding `:8000` but the probe fails (stale/zombie process), kill it:
     ```powershell
     taskkill /PID <PID> /F
     ```

2. **Start the bridge** as a backgrounded process from the project root (`C:\Users\pegyn\Projetos\ValidandoACPs`):

   ```powershell
   uv run acp serve
   ```

   Use `timeout: 0` (background) so the server keeps running for the rest of the session. Do NOT wait for it to exit — `acp serve` is a long-running server.

3. **Wait a couple of seconds** for the server to bind, then verify it is listening:

   ```powershell
   netstat -ano | findstr :8000
   ```

4. **Probe the MCP endpoint** to confirm it responds:

   ```powershell
   Invoke-WebRequest -UseBasicParsing -Method Post -Uri "http://127.0.0.1:8000/mcp" -Headers @{ "Accept" = "application/json, text/event-stream" } -Body '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"probe","version":"0"}}}' -ContentType "application/json"
   ```

   A `200` status or a JSON-RPC response means the bridge is up. A connection error means it failed to start — re-check the background shell output for the traceback.

5. **Report** one of:
   - `ACP Bridge is running at http://127.0.0.1:8000/mcp` (with the PID from `netstat`), or
   - `ACP Bridge failed to start: <reason>` (with the last lines of the server log).

## Notes

- Do NOT start a second bridge instance. The bridge is shared by Devin, Vibe, and Codex.
- The SQLite store lives at `.worktrees/acp_bridge.sqlite3` and is reused across restarts.
- If `uv run acp serve` exits immediately with an import error, run `uv sync` first and retry.
