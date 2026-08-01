"""Agent definitions loaded from ``agents.toml`` (stdlib ``tomllib``)."""

from __future__ import annotations

import shutil
import tomllib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class AgentDef:
    name: str
    role: str
    cost: str
    exec: str
    args: list[str]
    use_for: list[str] = field(default_factory=list)
    limits: str = ""

    def build_command(
        self,
        *,
        prompt: str,
        worktree: str,
        max_turns: int,
        job_id: str,
    ) -> list[str]:
        interpolated = [
            arg.format(
                prompt=prompt,
                worktree=worktree,
                max_turns=str(max_turns),
                job_id=job_id,
            )
            for arg in self.args
        ]
        return [self.exec, *interpolated]

    def is_available(self) -> bool:
        """True if the agent's executable is on PATH."""
        return shutil.which(self.exec) is not None


def load_agents(toml_path: str | Path) -> dict[str, AgentDef]:
    with open(toml_path, "rb") as f:
        data = tomllib.load(f)
    raw = data.get("agents", {})
    agents: dict[str, AgentDef] = {}
    for name, cfg in raw.items():
        agents[name] = AgentDef(
            name=name,
            role=cfg.get("role", ""),
            cost=cfg.get("cost", ""),
            exec=cfg["exec"],
            args=list(cfg.get("args", [])),
            use_for=list(cfg.get("use_for", [])),
            limits=cfg.get("limits", ""),
        )
    return agents


def default_agents_path(root: Path) -> Path:
    return root / "agents.toml"
