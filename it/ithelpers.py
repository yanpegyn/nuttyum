"""Shared fixtures and helpers for integration tests.

Starts the Nuttyum as a subprocess on a free port, provides a FastMCP
client to each test, and tears everything down cleanly.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
import unittest
from pathlib import Path
from typing import Any

# Ensure the it/ directory is on sys.path so test modules can import conftest
_IT_DIR = Path(__file__).resolve().parent
if str(_IT_DIR) not in sys.path:
    sys.path.insert(0, str(_IT_DIR))

from fastmcp import Client

ROOT = _IT_DIR.parent
BRIDGE_SCRIPT = ROOT / "nuttyum.py"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_for_port(port: int, timeout: float = 30.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(1)
                s.connect(("127.0.0.1", port))
                return True
        except (ConnectionRefusedError, socket.timeout, OSError):
            time.sleep(0.5)
    return False


class BridgeFixture:
    """Manages a running bridge subprocess and provides a client."""

    def __init__(self) -> None:
        self.port = _free_port()
        self.url = f"http://127.0.0.1:{self.port}/mcp"
        self._proc: subprocess.Popen | None = None

    def start(self) -> None:
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        self._proc = subprocess.Popen(
            [
                sys.executable, "-m", "nuttyum",
                "serve", "--port", str(self.port),
            ],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            env=env,
        )
        if not _wait_for_port(self.port):
            out = b""
            if self._proc and self._proc.stdout:
                out = self._proc.stdout.read(4096)
            raise RuntimeError(f"bridge did not start on port {self.port}: {out.decode(errors='replace')}")

    def stop(self) -> None:
        if self._proc:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._proc.kill()
            # Close any open pipes to avoid ResourceWarning
            if self._proc.stdout:
                self._proc.stdout.close()
            self._proc = None

    def client(self) -> Client:
        return Client(self.url)


# ---------------------------------------------------------------------------
# Async helpers for tests
# ---------------------------------------------------------------------------

async def call_tool(client: Client, name: str, args: dict[str, Any]) -> Any:
    """Call a tool and return the parsed JSON data."""
    result = await client.call_tool(name, args)
    data = result.data
    if isinstance(data, str):
        try:
            return json.loads(data)
        except json.JSONDecodeError:
            return data
    return data


async def wait_for_status(
    client: Client,
    job_id: str,
    target: str | set[str],
    timeout: float = 120.0,
    interval: float = 3.0,
) -> dict[str, Any]:
    """Poll nuttyum_status until status matches target or timeout."""
    if isinstance(target, str):
        target = {target}
    deadline = time.time() + timeout
    last: dict[str, Any] = {}
    while time.time() < deadline:
        last = await call_tool(client, "nuttyum_status", {"job_id": job_id})
        status = last.get("status", "")
        if status in target:
            return last
        await asyncio.sleep(interval)
    raise AssertionError(
        f"job {job_id} did not reach {target} within {timeout}s (last: {last.get('status')})"
    )


async def wait_for_pending_question(
    client: Client,
    job_id: str,
    timeout: float = 60.0,
    interval: float = 3.0,
) -> str:
    """Poll nuttyum_status until pending_question is non-null."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        status = await call_tool(client, "nuttyum_status", {"job_id": job_id})
        q = status.get("pending_question")
        if q:
            return q
        if status.get("status") in {"completed", "failed", "cancelled"}:
            raise AssertionError(
                f"job {job_id} finished with status {status.get('status')} "
                f"before raising hand"
            )
        await asyncio.sleep(interval)
    raise AssertionError(f"job {job_id} did not raise hand within {timeout}s")


# ---------------------------------------------------------------------------
# unittest base class that manages the bridge
# ---------------------------------------------------------------------------

class IntegrationTestCase(unittest.IsolatedAsyncioTestCase):
    """Base class for integration tests: starts/stops a bridge per test class."""

    bridge: BridgeFixture | None = None
    # Override in subclasses to skip agents that aren't available
    require_agents: list[str] = []

    @classmethod
    def setUpClass(cls) -> None:
        # Check required agents are on PATH
        from nuttyum.agents import load_agents
        agents = load_agents(ROOT / "agents.toml")
        for name in cls.require_agents:
            if not agents[name].is_available():
                raise unittest.SkipTest(f"agent '{name}' not on PATH")
        cls.bridge = BridgeFixture()
        cls.bridge.start()

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.bridge:
            cls.bridge.stop()
            cls.bridge = None

    async def asyncSetUp(self) -> None:
        self.client_ctx = self.bridge.client()
        await self.client_ctx.__aenter__()

    async def asyncTearDown(self) -> None:
        await self.client_ctx.__aexit__(None, None, None)

    @property
    def client(self) -> Client:
        return self.client_ctx

    async def delegate(self, agent: str, task: str) -> dict[str, Any]:
        return await call_tool(self.client, "nuttyum_delegate", {"agent": agent, "task": task})

    async def status(self, job_id: str) -> dict[str, Any]:
        return await call_tool(self.client, "nuttyum_status", {"job_id": job_id})

    async def answer(self, job_id: str, text: str) -> dict[str, Any]:
        return await call_tool(self.client, "nuttyum_answer", {"job_id": job_id, "answer": text})

    async def wait_done(self, job_id: str, timeout: float = 120.0) -> dict[str, Any]:
        return await wait_for_status(self.client, job_id, {"completed", "failed", "cancelled"}, timeout)

    async def wait_question(self, job_id: str, timeout: float = 60.0) -> str:
        return await wait_for_pending_question(self.client, job_id, timeout)
