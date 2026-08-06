"""Simple HTTP server that exposes model rankings from ``agents.discovered.toml``."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

try:
    import tomllib
except ImportError:  # pragma: no cover
    import tomli as tomllib  # type: ignore[no-redef]

_DISCOVERED_TOML = Path(__file__).resolve().parent.parent.parent / ".worktrees" / "agents.discovered.toml"
_RANKINGS_HTML = Path(__file__).resolve().parent / "rankings.html"


def _load_models() -> tuple[list[dict], str | None]:
    """Load models from ``agents.discovered.toml``.

    Returns ``(models, warning)`` where ``warning`` is set when the cache is
    missing or cannot be read.
    """
    if not _DISCOVERED_TOML.exists():
        return [], f"Missing discovery cache: {_DISCOVERED_TOML}"

    try:
        with open(_DISCOVERED_TOML, "rb") as f:
            data = tomllib.load(f)
    except (tomllib.TOMLDecodeError, OSError) as exc:
        return [], f"Failed to load discovery cache: {exc}"

    models: list[dict] = []
    for agent_name, agent_cfg in data.get("agents", {}).items():
        for slug, model_cfg in agent_cfg.get("models", {}).items():
            models.append(
                {
                    "slug": slug,
                    "agent": agent_name,
                    "description": model_cfg.get("description", ""),
                    "context_window": model_cfg.get("context_window"),
                    "pricing": model_cfg.get("pricing", {}),
                    "capabilities": model_cfg.get("capabilities", {}),
                    "cost_benefit": model_cfg.get("cost_benefit"),
                    "source": model_cfg.get("source", agent_name),
                }
            )

    return models, None


class _RankingsHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/":
            self._serve_index()
        elif self.path == "/api/rankings":
            self._serve_api()
        else:
            self._send_error(404, "Not Found")

    def _serve_index(self) -> None:
        if _RANKINGS_HTML.exists():
            content = _RANKINGS_HTML.read_text(encoding="utf-8")
            status = 200
        else:
            content = "<html><body><h1>rankings.html not found</h1></body></html>"
            status = 404

        self._send_response(status, "text/html; charset=utf-8", content)

    def _serve_api(self) -> None:
        models, warning = _load_models()
        body: dict = {
            "models": models,
            "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        }
        if warning:
            body["warning"] = warning

        content = json.dumps(body, ensure_ascii=False, indent=2)
        self._send_response(200, "application/json; charset=utf-8", content)

        if warning:
            print(warning, file=sys.stderr)

    def _send_response(self, status: int, content_type: str, content: str) -> None:
        data = content.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_error(self, status: int, message: str) -> None:
        content = f"<html><body><h1>{status} {message}</h1></body></html>"
        self._send_response(status, "text/html; charset=utf-8", content)

    def log_message(self, format: str, *args: object) -> None:  # noqa: D102
        pass


def run_rankings_server(host: str = "127.0.0.1", port: int = 8001) -> None:
    """Start the standalone rankings HTTP server."""
    server = HTTPServer((host, port), _RankingsHandler)
    print(f"Rankings server: http://{host}:{port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
