"""Shim that runs the packaged ACP Bridge server.

Preserves backwards compatibility for ``uv run python acp_bridge.py``.
The real implementation lives in the ``acp_bridge`` package.
"""

from acp_bridge.server import run

if __name__ == "__main__":
    run()
