"""Integration tests for the ACP Bridge.

Run with:
    uv run python -m unittest discover -s it -t . -v
"""

import sys
from pathlib import Path

# Add the it/ directory to sys.path so test modules can import ithelpers
_IT_DIR = str(Path(__file__).resolve().parent)
if _IT_DIR not in sys.path:
    sys.path.insert(0, _IT_DIR)
