"""Auto-discovery of installed agents, their models, pricing and benchmarks.

Run with ``uv run nuttyum discover``. Produces ``agents.discovered.toml`` (cached
per day) that ``load_agents`` merges with the human-authored ``agents.toml``
at startup.

Sources (verified 2026-08-01):
- devin:  ``devin models list`` (subprocess, needs auth) — 37 families, ~170
  models with pricing and context. No benchmarks.
- codex:  ``~/.codex/models_cache.json`` (6 models with slug, ctx, description)
  + ``~/.codex/config.toml`` (default model). No pricing/benchmarks.
- vibe:   no listing — only what the user defines in ``allowed_models`` in
  agents.toml, or ``["DEFAULT/unknown"]``.
- OpenRouter: ``GET /api/v1/models`` (public, no auth) — pricing + benchmarks
  (artificial_analysis: intelligence_index, coding_index, agentic_index).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

# -- constants ----------------------------------------------------------------

_DEFAULT_UNKNOWN = "DEFAULT/unknown"

# -- data types ---------------------------------------------------------------


@dataclass
class ModelInfo:
    """Discovered info for a single model."""

    slug: str
    context_window: int | None = None
    pricing: dict[str, float] = field(default_factory=dict)  # prompt_per_mt, completion_per_mt
    pricing_source: str = ""  # "devin", "openrouter_estimate", ""
    capabilities: dict[str, float] = field(default_factory=dict)  # reasoning, code_quality, tool_use
    cost_benefit: float | None = None
    description: str = ""
    source: str = ""  # "devin", "codex", "openrouter"
    cached_at: str = ""  # ISO timestamp of when this model's data was last refreshed


@dataclass
class AgentDiscovery:
    """Discovered info for a single agent."""

    available: bool = False
    model_default: str = ""
    models: dict[str, ModelInfo] = field(default_factory=dict)
    extra: dict[str, str] = field(default_factory=dict)  # auth_status, account_tier, etc.


# -- per-agent discovery ------------------------------------------------------


def _devin_env() -> dict[str, str]:
    """Build environment for Devin subprocess calls, ensuring DEVIN_CONFIG_DIR is set."""
    env = os.environ.copy()
    appdata = os.environ.get("APPDATA")
    if appdata and "DEVIN_CONFIG_DIR" not in env:
        devin_config = os.path.join(appdata, "devin")
        if os.path.isdir(devin_config):
            env["DEVIN_CONFIG_DIR"] = devin_config
    return env


def _check_devin_auth(env: dict[str, str]) -> dict[str, str]:
    """Run `devin auth status` and return extra fields (auth_status, account_tier)."""
    extra: dict[str, str] = {}
    try:
        result = subprocess.run(
            ["devin", "auth", "status"],
            capture_output=True, text=True, timeout=15, env=env,
        )
        extra["auth_status"] = "logged_in" if result.returncode == 0 else "not_logged_in"
        if result.returncode == 0:
            for line in result.stdout.splitlines():
                if "Tier:" in line:
                    extra["account_tier"] = line.split(":", 1)[1].strip()
                    break
    except (subprocess.TimeoutExpired, FileNotFoundError):
        extra["auth_status"] = "unknown"
    return extra


def _read_devin_default_model() -> str:
    """Read default model from %APPDATA%/devin/config.json if present."""
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return ""
    config_json = Path(appdata) / "devin" / "config.json"
    if not config_json.exists():
        return ""
    try:
        cfg = json.loads(config_json.read_text(encoding="utf-8"))
        return cfg.get("agent", {}).get("model", "")
    except (json.JSONDecodeError, OSError):
        return ""


def _list_devin_models(env: dict[str, str]) -> tuple[dict[str, ModelInfo], dict[str, str]]:
    """Run `devin models list`. Returns (models, extra_fields)."""
    try:
        result = subprocess.run(
            ["devin", "models", "list"],
            capture_output=True, text=True, timeout=30, env=env,
        )
        if result.returncode == 0:
            models = _parse_devin_models(result.stdout)
            extra = {"models_count": str(len(models))} if models else {}
            return models, extra
        return {}, {
            "models_error": result.stderr.strip()[:200],
            "models_hint": (
                "Devin CLI needs interactive context. Run: "
                "uv run nuttyum delegate devin 'Run devin models list and save to MODELS.txt', "
                "then copy the output to agents.toml allowed_models."
            ),
        }
    except (subprocess.TimeoutExpired, FileNotFoundError) as exc:
        return {}, {"models_error": str(exc)}


def discover_devin() -> AgentDiscovery:
    """Discover Devin models via ``devin models list``.

    The Devin CLI may require interactive auth that doesn't work in a
    subprocess. If ``devin models list`` fails, we still report the agent
    as available (``devin auth status`` succeeds) but with no models.
    The user can run ``devin models list`` manually and the bridge will
    use ``allowed_models`` from agents.toml as fallback.
    """
    d = AgentDiscovery(available=shutil.which("devin") is not None)
    if not d.available:
        return d

    env = _devin_env()
    d.extra.update(_check_devin_auth(env))
    if d.extra.get("auth_status") != "logged_in":
        return d

    d.model_default = _read_devin_default_model()
    models, extra = _list_devin_models(env)
    d.models = models
    d.extra.update(extra)
    return d


# Lines look like:
#   claude-opus-5-medium    Claude Opus 5 Medium  [1M context, $5 / MTok In · $25 / MTok Out]
#   gpt-5-6-luna-none       GPT-5.6 Luna No Thinking  [1M context, $0.2 / MTok In · $1.2 / MTok Out]
#   glm-5-2                 GLM-5.2 High  [200K context, Free]
#   swe-1-7-lightning       SWE-1.7 Lightning  [202752 context, $2.5 / MTok In · $12.5 / MTok Out, beta]
_DEVIN_MODEL_RE = re.compile(
    r"^\s{2,}(\S+)\s+([^\[\s]+(?:\s[^\[\s]+)*)\s+\[([^\]]+)\]"
)


def _parse_devin_models(text: str) -> dict[str, ModelInfo]:
    models: dict[str, ModelInfo] = {}
    for line in text.splitlines():
        m = _DEVIN_MODEL_RE.match(line)
        if not m:
            continue
        slug, display_name, bracket = m.group(1), m.group(2).strip(), m.group(3)
        info = ModelInfo(slug=slug, description=display_name, source="devin")
        # Parse bracket: "1M context, $5 / MTok In · $25 / MTok Out" or "Free"
        parts = [p.strip() for p in bracket.split(",")]
        for part in parts:
            part_lower = part.lower()
            if "context" in part_lower:
                info.context_window = _parse_context(part)
            elif "free" in part_lower:
                info.pricing = {"prompt_per_mt": 0.0, "completion_per_mt": 0.0}
                info.pricing_source = "devin"
            elif "$" in part and "mtok" in part_lower:
                pricing = _parse_pricing(part)
                if pricing:
                    info.pricing = pricing
                    info.pricing_source = "devin"
        models[slug] = info
    return models


def _parse_context(part: str) -> int | None:
    """Parse '1M context' or '200K context' or '1048576 context'."""
    m = re.match(r"(\d+(?:\.\d+)?)([KM]?)\s*context", part, re.IGNORECASE)
    if not m:
        return None
    num = float(m.group(1))
    suffix = m.group(2).upper()
    if suffix == "K":
        return int(num * 1_000)
    if suffix == "M":
        return int(num * 1_000_000)
    return int(num)


def _parse_pricing(part: str) -> dict[str, float] | None:
    """Parse '$5 / MTok In · $25 / MTok Out'."""
    m = re.search(r"\$([\d.]+)\s*/\s*MTok\s*In\s*[·•]\s*\$([\d.]+)\s*/\s*MTok\s*Out", part)
    if not m:
        return None
    return {"prompt_per_mt": float(m.group(1)), "completion_per_mt": float(m.group(2))}


def discover_codex() -> AgentDiscovery:
    """Discover Codex models via ``~/.codex/models_cache.json`` and config."""
    d = AgentDiscovery(available=shutil.which("codex") is not None)
    if not d.available:
        return d

    codex_home = Path(os.environ.get("CODEX_HOME", os.path.expanduser("~/.codex")))

    # Default model from config.toml
    config_path = codex_home / "config.toml"
    if config_path.exists():
        try:
            with open(config_path, "rb") as f:
                config = tomllib.load(f)
            d.model_default = config.get("model", "")
        except (tomllib.TOMLDecodeError, OSError):
            pass

    # Models from cache
    cache_path = codex_home / "models_cache.json"
    if cache_path.exists():
        try:
            data = json.loads(cache_path.read_text(encoding="utf-8"))
            for m in data.get("models", []):
                slug = m.get("slug", "")
                if not slug:
                    continue
                d.models[slug] = ModelInfo(
                    slug=slug,
                    context_window=m.get("context_window"),
                    description=m.get("display_name", ""),
                    source="codex",
                )
        except (json.JSONDecodeError, OSError):
            pass

    return d


def discover_vibe(
    allowed_models: list[str] | None = None,
    pricing_override: dict[str, float] | None = None,
) -> AgentDiscovery:
    """Discover Vibe — no listing; use allowed_models from toml or DEFAULT/unknown.

    ``pricing_override`` (from agents.toml [agents.vibe].pricing) is applied
    to all Vibe models, since Vibe has no native pricing API.
    """
    d = AgentDiscovery(available=shutil.which("vibe") is not None)
    if not d.available:
        return d

    if allowed_models:
        for slug in allowed_models:
            d.models[slug] = ModelInfo(slug=slug, source="vibe")
        d.model_default = allowed_models[0]
    else:
        d.model_default = _DEFAULT_UNKNOWN
        d.models[_DEFAULT_UNKNOWN] = ModelInfo(slug=_DEFAULT_UNKNOWN, source="vibe")

    # Apply pricing override (e.g. Vibe is free → pricing = 0)
    if pricing_override:
        for model in d.models.values():
            model.pricing = dict(pricing_override)
            model.pricing_source = "agents_toml_override"

    return d


# -- OpenRouter enrichment ----------------------------------------------------


def fetch_openrouter() -> dict[str, dict]:
    """Fetch OpenRouter models API. Returns {normalized_family: {pricing, benchmarks}}."""
    try:
        req = urllib.request.Request(
            "https://openrouter.ai/api/v1/models",
            headers={"Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read())
    except Exception as exc:
        print(f"  OpenRouter: fetch failed: {exc}", file=sys.stderr)
        return {}

    result: dict[str, dict] = {}
    for m in data.get("data", []):
        model_id = m.get("id", "")  # e.g. "anthropic/claude-opus-5"
        # Normalize: "anthropic/claude-opus-5" → "claudeopus5"
        family = model_id.split("/")[-1] if "/" in model_id else model_id
        # Remove version suffixes like "-20260723"
        family = re.sub(r"-\d{8}$", "", family)
        norm = _normalize_family(family)

        pricing = m.get("pricing", {})
        benchmarks = m.get("benchmarks", {}).get("artificial_analysis", {})

        result[norm] = {
            "openrouter_id": model_id,
            "pricing": {
                "prompt_per_mt": round(float(pricing.get("prompt", 0)) * 1_000_000, 4),
                "completion_per_mt": round(float(pricing.get("completion", 0)) * 1_000_000, 4),
            },
            "capabilities": {
                "reasoning": _scale_benchmark(benchmarks.get("intelligence_index")),
                "code_quality": _scale_benchmark(benchmarks.get("coding_index")),
                "tool_use": _scale_benchmark(benchmarks.get("agentic_index")),
            },
            "context_window": m.get("context_length"),
        }
    return result


def _normalize_family(name: str) -> str:
    """Normalize model family name for matching: lowercase, remove separators."""
    # "claude-opus-5" → "claudeopus5", "gpt-5.6-luna" → "gpt56luna"
    return re.sub(r"[-_.\s]", "", name.lower())


def _scale_benchmark(value) -> float | None:
    """Scale OpenRouter benchmark (0-100) to capability score (1-5)."""
    if value is None:
        return None
    # 0 → 1.0, 100 → 5.0
    return round(1.0 + (float(value) / 100.0) * 4.0, 1)


# Reasoning suffixes to strip when matching families.
_REASONING_SUFFIXES = re.compile(
    r"(none|low|medium|high|xhigh|max|fast|priority|thinking|minimal|ultra|beta|new)$"
)


def _family_key(slug: str) -> str:
    """Extract normalized family from a model slug, stripping reasoning suffixes."""
    # "claude-opus-5-medium" → "claude-opus-5" → "claudeopus5"
    # "gpt-5-6-luna-high" → "gpt-5-6-luna" → "gpt56luna"
    parts = slug.split("-")
    # Strip trailing reasoning suffixes
    while len(parts) > 1 and _REASONING_SUFFIXES.match(parts[-1]):
        parts.pop()
    return _normalize_family("-".join(parts))


def enrich_with_openrouter(
    agents_data: dict[str, AgentDiscovery],
    openrouter: dict[str, dict],
) -> None:
    """Enrich discovered models with OpenRouter pricing and benchmarks (in-place).

    Pricing precedence:
    - Devin models: pricing from Devin is authoritative (Devin is the provider).
      OpenRouter pricing is NOT used for Devin models that already have pricing.
    - Codex/Vibe models: no native pricing. OpenRouter is used as an estimate,
      marked with pricing_source = "openrouter_estimate".
    - Benchmarks (capabilities): always from OpenRouter when available, for all
      agents (no one else provides them).
    """
    for agent_name, agent_d in agents_data.items():
        for slug, model in agent_d.models.items():
            _refresh_single_model(model, openrouter)


# -- TOML serialization -------------------------------------------------------


def _toml_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def _fmt_float(v) -> str:
    if v is None:
        return "null"
    return f"{v}"


def _fmt_model_toml(agent_name: str, slug: str, model: ModelInfo) -> list[str]:
    """Serialize a single ModelInfo to TOML lines."""
    # Quote the slug to preserve dots/slashes in TOML section names.
    safe_slug = slug.replace('"', '\\"')
    lines = [f'[agents.{agent_name}.models."{safe_slug}"]']
    if model.context_window is not None:
        lines.append(f"context_window = {model.context_window}")
    if model.description:
        lines.append(f'description = "{_toml_escape(model.description)}"')
    lines.append(f'source = "{_toml_escape(model.source)}"')
    if model.pricing:
        lines.append(
            f'pricing = {{ prompt_per_mt = {_fmt_float(model.pricing.get("prompt_per_mt"))}, '
            f'completion_per_mt = {_fmt_float(model.pricing.get("completion_per_mt"))} }}'
        )
    if model.pricing_source:
        lines.append(f'pricing_source = "{_toml_escape(model.pricing_source)}"')
    if model.capabilities:
        caps = ", ".join(
            f'{k} = {_fmt_float(v)}' for k, v in model.capabilities.items() if v is not None
        )
        lines.append(f"capabilities = {{ {caps} }}")
    if model.cost_benefit is not None:
        lines.append(f"cost_benefit = {_fmt_float(model.cost_benefit)}")
    if model.cached_at:
        lines.append(f'cached_at = "{_toml_escape(model.cached_at)}"')
    lines.append("")
    return lines


def _fmt_agent_toml(agent_name: str, d: AgentDiscovery) -> list[str]:
    """Serialize a single AgentDiscovery to TOML lines (header + models)."""
    lines = [f"[agents.{agent_name}]"]
    lines.append(f"available = {'true' if d.available else 'false'}")
    if d.model_default:
        lines.append(f'model_default = "{_toml_escape(d.model_default)}"')
    for k, v in d.extra.items():
        lines.append(f'{k} = "{_toml_escape(v)}"')
    lines.append("")
    for slug, model in sorted(d.models.items()):
        lines.extend(_fmt_model_toml(agent_name, slug, model))
    return lines


def write_discovered_toml(
    path: Path,
    agents_data: dict[str, AgentDiscovery],
) -> None:
    """Write agents.discovered.toml."""
    lines: list[str] = [
        "# AUTO-GERADO por `uv run nuttyum discover` — NAO EDITAR",
        f"# Cache valido para: {date.today().isoformat()}",
        f'discovered_at = "{datetime.now(timezone.utc).isoformat()}"',
        "",
    ]
    for agent_name, d in sorted(agents_data.items()):
        lines.extend(_fmt_agent_toml(agent_name, d))
    path.write_text("\n".join(lines), encoding="utf-8")


# -- cache management ---------------------------------------------------------


def is_cache_valid(path: Path) -> bool:
    """True if cache exists (any age). Cache is incremental, not daily."""
    return path.exists()


def _model_cache_age_days(model: ModelInfo) -> float:
    """Return age of a model's cache entry in days. inf if no timestamp."""
    if not model.cached_at:
        return float("inf")
    try:
        dt = datetime.fromisoformat(model.cached_at)
        return (datetime.now(timezone.utc) - dt).total_seconds() / 86400.0
    except ValueError:
        return float("inf")


def load_discovered(path: Path) -> dict[str, AgentDiscovery]:
    """Load agents.discovered.toml into AgentDiscovery objects."""
    if not path.exists():
        return {}
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except (tomllib.TOMLDecodeError, OSError):
        return {}

    result: dict[str, AgentDiscovery] = {}
    for agent_name, agent_cfg in data.get("agents", {}).items():
        d = AgentDiscovery(
            available=agent_cfg.get("available", False),
            model_default=agent_cfg.get("model_default", ""),
        )
        # Extra fields (auth_status, account_tier, etc.)
        for k, v in agent_cfg.items():
            if k in ("available", "model_default", "models"):
                continue
            if isinstance(v, str):
                d.extra[k] = v

        for slug, model_cfg in agent_cfg.get("models", {}).items():
            d.models[slug] = ModelInfo(
                slug=slug,
                context_window=model_cfg.get("context_window"),
                pricing=model_cfg.get("pricing", {}),
                pricing_source=model_cfg.get("pricing_source", ""),
                capabilities=model_cfg.get("capabilities", {}),
                cost_benefit=model_cfg.get("cost_benefit"),
                description=model_cfg.get("description", ""),
                source=model_cfg.get("source", ""),
                cached_at=model_cfg.get("cached_at", ""),
            )
        result[agent_name] = d
    return result


def _refresh_single_model(model: ModelInfo, openrouter: dict[str, dict]) -> bool:
    """Refresh a single model from OpenRouter data (in-place). Returns True if updated."""
    key = _family_key(model.slug)
    or_data = openrouter.get(key)
    if or_data is None:
        or_data = openrouter.get(_normalize_family(model.slug))
    if or_data is None:
        return False

    # Only update pricing if no native pricing (Devin pricing is authoritative)
    if not model.pricing and or_data.get("pricing"):
        model.pricing = or_data["pricing"]
        model.pricing_source = "openrouter_estimate"

    # Always refresh capabilities from OpenRouter
    if or_data.get("capabilities"):
        caps = {k: v for k, v in or_data["capabilities"].items() if v is not None}
        if caps:
            model.capabilities = caps

    if model.context_window is None and or_data.get("context_window"):
        model.context_window = or_data["context_window"]

    # Recompute cost/benefit
    coding = model.capabilities.get("code_quality")
    comp_price = model.pricing.get("completion_per_mt", 0)
    if coding and comp_price is not None:
        if comp_price > 0:
            model.cost_benefit = round(coding / comp_price, 3)
        else:
            # Free model — best possible cost/benefit
            model.cost_benefit = 999.0

    model.cached_at = datetime.now(timezone.utc).isoformat()
    return True


def refresh_stale_models(
    agents_data: dict[str, AgentDiscovery],
    openrouter: dict[str, dict] | None = None,
    max_age_days: float = 1.0,
) -> int:
    """Refresh all stale models from a single OpenRouter fetch.

    The OpenRouter API returns all models in one GET, so we fetch once and
    update every stale model that has a match. Returns the count of refreshed models.
    """
    if openrouter is None:
        openrouter = fetch_openrouter()
    if not openrouter:
        return 0

    refreshed = 0
    for agent_d in agents_data.values():
        for model in agent_d.models.values():
            if _model_cache_age_days(model) <= max_age_days:
                continue  # fresh enough
            if _refresh_single_model(model, openrouter):
                refreshed += 1
    return refreshed


def save_discovered(
    path: Path,
    agents_data: dict[str, AgentDiscovery],
) -> None:
    """Write agents.discovered.toml (alias for write_discovered_toml)."""
    write_discovered_toml(path, agents_data)


# -- main entry points --------------------------------------------------------


def _compute_cost_benefit(coding: float | None, pricing: dict[str, float]) -> float | None:
    """Compute cost/benefit from code_quality score and completion pricing."""
    if not coding:
        return None
    comp_price = pricing.get("completion_per_mt", 0) if pricing else 0
    if comp_price is None:
        return None
    if comp_price == 0:
        return 999.0
    return round(coding / comp_price, 3)


def _apply_manual_benchmarks(
    agents_data: dict[str, AgentDiscovery],
    manual_benchmarks: dict,
) -> int:
    """Apply [benchmarks.<slug>] capabilities to models that have none yet.

    Only fills capabilities if the model has no existing capabilities (i.e.
    OpenRouter didn't match). This ensures manual benchmarks are a fallback,
    not an override.
    """
    applied = 0
    for agent_d in agents_data.values():
        for slug, model in agent_d.models.items():
            if model.capabilities:
                continue  # Already has capabilities from OpenRouter
            bench = manual_benchmarks.get(slug)
            if not bench:
                continue
            caps = {k: v for k, v in bench.get("capabilities", {}).items() if v is not None}
            if not caps:
                continue
            model.capabilities = caps
            model.cost_benefit = _compute_cost_benefit(caps.get("code_quality"), model.pricing)
            applied += 1
    return applied


_AGENT_DISCOVERERS = {
    "devin": lambda cfg: discover_devin(),
    "codex": lambda cfg: discover_codex(),
    "vibe": lambda cfg: discover_vibe(
        cfg.get("allowed_models") or None,
        pricing_override=cfg.get("pricing"),
    ),
}


def _detect_single_agent(name: str, cfg: dict) -> AgentDiscovery:
    """Detect a single agent by dispatching to the right discoverer."""
    exec_name = cfg.get("exec", name)
    discoverer = _AGENT_DISCOVERERS.get(exec_name)
    if discoverer is not None:
        return discoverer(cfg)
    # Unknown agent type — generic detection.
    allowed = cfg.get("allowed_models", [])
    d = AgentDiscovery(available=shutil.which(exec_name) is not None)
    if allowed:
        for slug in allowed:
            d.models[slug] = ModelInfo(slug=slug, source=name)
        d.model_default = allowed[0]
    return d


def _detect_agents(agents_cfg: dict) -> dict[str, AgentDiscovery]:
    """Detect installed agents and their model lists (no pricing/benchmarks)."""
    agents_data: dict[str, AgentDiscovery] = {}
    for name, cfg in agents_cfg.items():
        exec_name = cfg.get("exec", name)
        print(f"  {name}: exec={exec_name}", file=sys.stderr)
        d = _detect_single_agent(name, cfg)
        agents_data[name] = d
        status = "available" if d.available else "not found"
        print(f"    -> {status}, {len(d.models)} models", file=sys.stderr)
    return agents_data


def run_discover(
    agents_toml_path: Path,
    output_path: Path,
    *,
    force: bool = False,
) -> dict[str, AgentDiscovery]:
    """Full discovery: detect agents, list models, enrich with OpenRouter.

    Overwrites the cache entirely. Use --force to bypass the "cache exists" check.
    """
    if output_path.exists() and not force:
        print(f"Cache exists: {output_path}", file=sys.stderr)
        print("Use --force for full refresh, or --verify to check model lists only.",
              file=sys.stderr)
        return load_discovered(output_path)

    with open(agents_toml_path, "rb") as f:
        base_toml = tomllib.load(f)
    agents_cfg = base_toml.get("agents", {})

    print("Full discovery...", file=sys.stderr)
    agents_data = _detect_agents(agents_cfg)

    # Enrich with OpenRouter
    print("  OpenRouter: fetching pricing + benchmarks...", file=sys.stderr)
    openrouter = fetch_openrouter()
    if openrouter:
        print(f"    → {len(openrouter)} model families", file=sys.stderr)
        enrich_with_openrouter(agents_data, openrouter)
    else:
        print("    → skipped (fetch failed)", file=sys.stderr)

    # Apply manual benchmarks from [benchmarks.<slug>] in agents.toml.
    # These fill capabilities for models without OpenRouter matches (e.g. SWE).
    manual_benchmarks = base_toml.get("benchmarks", {})
    if manual_benchmarks:
        applied = _apply_manual_benchmarks(agents_data, manual_benchmarks)
        if applied:
            print(f"  Manual benchmarks: applied to {applied} models", file=sys.stderr)

    # Stamp all models with cached_at
    now = datetime.now(timezone.utc).isoformat()
    for d in agents_data.values():
        for m in d.models.values():
            m.cached_at = now

    _validate_allowed_models(agents_cfg, agents_data)
    write_discovered_toml(output_path, agents_data)
    print(f"  Written: {output_path}", file=sys.stderr)
    return agents_data


def _sync_agent_cache(
    name: str, fresh_d: AgentDiscovery, cached_d: AgentDiscovery, now: str
) -> None:
    """Sync a single agent's cached discovery with fresh detection (in-place)."""
    # Update availability and default
    cached_d.available = fresh_d.available
    if fresh_d.model_default:
        cached_d.model_default = fresh_d.model_default
    # Preserve cached extra fields that fresh detection may not have
    for k, v in fresh_d.extra.items():
        cached_d.extra[k] = v

    # If detection returned 0 models but the agent is available and we
    # have cached models, the CLI listing likely failed. Preserve cached.
    if not fresh_d.models and cached_d.models and fresh_d.available:
        print(f"    {name}: detection returned 0 models, "
              f"preserving {len(cached_d.models)} cached models",
              file=sys.stderr)
        return

    # Remove models that no longer exist
    removed = [slug for slug in cached_d.models if slug not in fresh_d.models]
    for slug in removed:
        del cached_d.models[slug]
    if removed:
        print(f"    {name}: removed {len(removed)} stale models", file=sys.stderr)

    # Add new models that appeared (without pricing/benchmarks)
    added = [slug for slug in fresh_d.models if slug not in cached_d.models]
    for slug in added:
        m = fresh_d.models[slug]
        m.cached_at = now
        cached_d.models[slug] = m
    if added:
        print(f"    {name}: added {len(added)} new models (no pricing yet)",
              file=sys.stderr)


def run_verify(
    agents_toml_path: Path,
    output_path: Path,
) -> dict[str, AgentDiscovery]:
    """Verify mode: check which models still exist, remove stale ones.

    Does NOT re-fetch pricing/benchmarks — only checks model lists from CLIs.
    Preserves cached pricing/benchmarks for models that still exist.
    Adds new models that appeared since last discovery (without pricing/benchmarks
    until they are used or a full --force refresh is run).
    """
    with open(agents_toml_path, "rb") as f:
        base_toml = tomllib.load(f)
    agents_cfg = base_toml.get("agents", {})

    cached = load_discovered(output_path)
    if not cached:
        print("No cache found. Run `nuttyum discover --force` first.", file=sys.stderr)
        return {}

    print("Verify: checking model lists (no pricing/benchmark refresh)...",
          file=sys.stderr)
    fresh = _detect_agents(agents_cfg)

    now = datetime.now(timezone.utc).isoformat()
    for name, fresh_d in fresh.items():
        cached_d = cached.get(name)
        if cached_d is None:
            for m in fresh_d.models.values():
                m.cached_at = now
            cached[name] = fresh_d
            print(f"    {name}: new agent, {len(fresh_d.models)} models", file=sys.stderr)
            continue
        _sync_agent_cache(name, fresh_d, cached_d, now)

    _validate_allowed_models(agents_cfg, cached)
    write_discovered_toml(output_path, cached)
    print(f"  Updated: {output_path}", file=sys.stderr)
    return cached


def lazy_refresh_model(
    output_path: Path,
    agent_name: str,
    model_slug: str,
    max_age_days: float = 1.0,
) -> ModelInfo | None:
    """Refresh a model's cache if stale. Used before nuttyum_delegate.

    The OpenRouter API returns all models in a single GET, so when we fetch
    to refresh one model, we update ALL stale models in the cache at once.
    This avoids repeated fetches when multiple models are used in sequence.

    Returns the requested ModelInfo (refreshed or not), or None if not found.
    """
    cached = load_discovered(output_path)
    agent_d = cached.get(agent_name)
    if agent_d is None:
        return None
    model = agent_d.models.get(model_slug)
    if model is None:
        return None

    age = _model_cache_age_days(model)
    if age <= max_age_days:
        return model  # fresh enough, no fetch needed

    # The requested model is stale — fetch OpenRouter once and update all stale.
    print(
        f"  Lazy refresh: {agent_name}/{model_slug} (cache age: {age:.1f} days) "
        f"— updating all stale models from single OpenRouter fetch",
        file=sys.stderr,
    )
    count = refresh_stale_models(cached, max_age_days=max_age_days)
    if count:
        print(f"    → refreshed {count} stale models", file=sys.stderr)
        write_discovered_toml(output_path, cached)
    return model


def _validate_allowed_models(
    agents_cfg: dict,
    agents_data: dict[str, AgentDiscovery],
) -> None:
    """Warn about allowed_models entries that weren't discovered."""
    for name, cfg in agents_cfg.items():
        allowed = cfg.get("allowed_models", [])
        if not allowed:
            continue
        d = agents_data.get(name)
        if d is None:
            continue
        for slug in allowed:
            if slug not in d.models:
                print(
                    f"  WARNING: {name}.allowed_models contains '{slug}' "
                    f"but it was not discovered. It will still be allowed but "
                    f"won't have pricing/benchmarks.",
                    file=sys.stderr,
                )
