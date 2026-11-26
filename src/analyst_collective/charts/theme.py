"""Theme loader for chart generation.

Loads design_tokens.json (single source of truth when present) and merges
named YAML themes from charts/themes/*.yaml with 'extends' inheritance.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

THEMES_DIR = Path(__file__).resolve().parent / "themes"


def find_design_tokens(tokens_path: Path | str | None = None) -> Path | None:
    """Locate templates/design_tokens.json (or scripts/design_tokens.json fallback)."""
    candidates: list[Path] = []
    if tokens_path is not None:
        candidates.append(Path(tokens_path))
    pkg_root = Path(__file__).resolve().parents[3]
    candidates.extend([
        pkg_root / "templates" / "design_tokens.json",
        Path.cwd() / "templates" / "design_tokens.json",
        pkg_root / "scripts" / "design_tokens.json",
    ])
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def load_design_tokens(tokens_path: Path | str | None = None) -> dict[str, Any]:
    """Load design_tokens.json as a raw dict, returning {} if unavailable."""
    found = find_design_tokens(tokens_path)
    if found is None:
        return {}
    try:
        data = json.loads(found.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _tokens_to_base_theme(tokens: dict[str, Any]) -> dict[str, Any]:
    """Extract base palette/chart defaults from templates/design_tokens.json."""
    if not tokens:
        return {}
    palette: dict[str, str] = {}
    raw_colors = tokens.get("palette", {}).get("colors")
    if isinstance(raw_colors, dict):
        key_map = {
            "chart_ink": "ink",
            "chart_muted": "muted",
            "grid": "grid",
            "chart_accent": "accent",
            "chart_up": "up",
            "chart_down": "down",
            "band": "band",
            "surface": "surface",
        }
        for tok_key, theme_key in key_map.items():
            entry = raw_colors.get(tok_key)
            if isinstance(entry, dict) and isinstance(entry.get("hex"), str):
                palette[theme_key] = entry["hex"]
    elif isinstance(tokens.get("colors"), dict):
        for k in ("ink", "muted", "grid", "accent", "accent_light", "up", "down", "band", "surface"):
            if isinstance(tokens["colors"].get(k), str):
                palette[k] = tokens["colors"][k]

    base: dict[str, Any] = {}
    if palette:
        base["palette"] = palette
    charts_cfg = tokens.get("charts")
    if isinstance(charts_cfg, dict):
        figsize = charts_cfg.get("figsize_inches")
        figure: dict[str, Any] = {}
        if isinstance(figsize, list) and len(figsize) == 2:
            figure["default_width"] = figsize[0]
            figure["default_height"] = figsize[1]
        if isinstance(charts_cfg.get("dpi"), (int, float)):
            figure["dpi"] = charts_cfg["dpi"]
        if figure:
            base["figure"] = figure
    return base


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge override into base dict without mutating inputs."""
    result = dict(base)
    for k, v in override.items():
        if k in result and isinstance(result[k], dict) and isinstance(v, dict):
            result[k] = _deep_merge(result[k], v)
        else:
            result[k] = v
    return result


def load_theme(
    name: str = "default",
    themes_dir: Path | str | None = None,
    tokens_path: Path | str | None = None,
) -> dict[str, Any]:
    """Load a named theme, resolving design tokens and YAML inheritance."""
    src = Path(themes_dir) if themes_dir is not None else THEMES_DIR
    themes: dict[str, dict[str, Any]] = {}
    for f in sorted(src.glob("*.yaml")):
        with open(f, "r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
            if data and "name" in data:
                themes[data["name"]] = data

    if name not in themes:
        raise ValueError(
            f"Theme '{name}' not found. Available: {sorted(themes.keys())}"
        )

    chain: list[str] = []
    current: str | None = name
    while current:
        if current in chain:
            raise ValueError(f"Circular theme inheritance: {chain + [current]}")
        chain.append(current)
        t = themes.get(current)
        if not t:
            break
        current = t.get("extends")

    resolved: dict[str, Any] = {}
    if themes_dir is None:
        tokens = load_design_tokens(tokens_path)
        resolved = _tokens_to_base_theme(tokens)
        if tokens:
            resolved["design_tokens"] = tokens

    for theme_name in reversed(chain):
        resolved = _deep_merge(resolved, themes[theme_name])

    return resolved


def apply_theme(name: str = "default", lang: str = "zh-CN") -> dict[str, Any]:
    """Load theme and apply matplotlib rcParams + CJK fonts."""
    import matplotlib
    from .cjk_fonts import configure_cjk_fonts

    theme = load_theme(name)
    for key, value in theme.get("rcparams", {}).items():
        matplotlib.rcParams[key] = value

    configure_cjk_fonts(lang)

    try:
        import matplotlib.style
        matplotlib.style.use("seaborn-v0_8-whitegrid")
    except Exception:
        pass

    return theme
