"""Shim that runs the packaged Nuttyum server.

Preserves backwards compatibility for ``uv run python nuttyum.py``.
The real implementation lives in the ``nuttyum`` package.
"""

from nuttyum.server import run

if __name__ == "__main__":
    run()
