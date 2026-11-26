"""Single-track chart generation and manifest orchestration."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")

from .cjk_fonts import configure_cjk_fonts, detect_cjk_fonts
from .manifest import build_output_manifest
from .renderers import KINDS
from .theme import _deep_merge, apply_theme, load_theme


def render_single(
    kind: str,
    in_path: Path,
    out_dir: Path,
    *,
    ticker: str | None = None,
    theme_name: str = "default",
    lang: str = "en-US",
    name: str | None = None,
) -> list[Path]:
    """Render a single chart from an input JSON file into *out_dir*."""
    if kind not in KINDS:
        raise ValueError(f"Unsupported chart kind: {kind!r}. Available: {sorted(KINDS)}")
    theme = apply_theme(theme_name, lang)
    data = json.loads(Path(in_path).read_text(encoding="utf-8"))
    default_name = f"{ticker}_{kind}" if ticker else kind
    paths = KINDS[kind](
        data, Path(out_dir), name=name or default_name, theme=theme, lang=lang
    )
    return [Path(p) for p in paths]


def render_from_manifest(
    manifest_path: Path,
    *,
    theme_name: str | None = None,
    lang: str | None = None,
) -> dict:
    """Render all charts declared in *manifest_path* and write chart-index.json."""
    mpath = Path(manifest_path).resolve()
    manifest = json.loads(mpath.read_text(encoding="utf-8"))
    ticker = manifest.get("ticker", "UNKNOWN")
    manifest_dir = mpath.parent

    output_dir_raw = manifest.get("output_dir", "figs")
    output_dir = Path(output_dir_raw)
    if not output_dir.is_absolute():
        output_dir = manifest_dir / output_dir

    resolved_lang = lang or manifest.get("lang", "en-US")
    resolved_theme_name = theme_name or manifest.get("theme", "default")
    theme_overrides = manifest.get("theme_overrides", {})
    charts = manifest.get("charts", [])
    coverage = manifest.get("coverage")

    theme = apply_theme(resolved_theme_name, resolved_lang)
    if theme_overrides:
        theme = _deep_merge(theme, theme_overrides)
    cjk_font = configure_cjk_fonts(resolved_lang)

    files = []
    required = []
    optional = []
    failures = []

    if not isinstance(coverage, dict):
        failures.append("manifest is missing an explicit chart coverage profile")
        coverage = {
            "profile": "unconfigured",
            "complete": False,
            "publication_eligible": False,
            "status": "UNCONFIGURED",
            "missing_required_slots": [],
        }
    elif not coverage.get("complete") or not coverage.get("publication_eligible"):
        missing = coverage.get("missing_required_slots", [])
        detail = f": {', '.join(missing)}" if missing else ""
        failures.append(f"chart coverage is {coverage.get('status', 'INCOMPLETE')}{detail}")

    for chart in charts:
        kind = chart.get("kind", "")
        priority = chart.get("priority", "required")
        stem = f"{ticker}_{chart.get('name', kind)}"
        (required if priority == "required" else optional).append(stem)

        in_path_raw = chart.get("in")
        if kind not in KINDS:
            if priority == "required":
                failures.append(f"unsupported required chart kind: {kind}")
            continue
        if not in_path_raw:
            if priority == "required":
                failures.append(f"required chart '{kind}' has no input")
            continue
        in_path = Path(in_path_raw)
        if not in_path.is_absolute():
            in_path = manifest_dir / in_path
        if not in_path.exists():
            if priority == "required":
                failures.append(f"required chart input not found: {in_path}")
            continue

        data = json.loads(in_path.read_text(encoding="utf-8"))
        paths = KINDS[kind](data, output_dir, name=stem, theme=theme, lang=resolved_lang)
        svg_path = next((p for p in paths if p.endswith(".svg")), "")
        png_path = next((p for p in paths if p.endswith(".png")), "")
        files.append({
            "kind": kind,
            "svg": svg_path,
            "png": png_path,
            "title": chart.get("title_override", chart.get("title", kind)),
            "priority": priority,
            "width": theme.get("figure", {}).get("default_width", 7.0),
            "height": theme.get("figure", {}).get("default_height", 4.2),
        })

    chart_index = {
        "$schema": "equity-research chart-index v2",
        "ticker": ticker,
        "generated_at": manifest.get("generated_at", ""),
        "theme": resolved_theme_name,
        "lang": resolved_lang,
        "cjk_font": cjk_font,
        "cjk_font_available": cjk_font is not None,
        "files": files,
        "required": required,
        "optional": optional,
        "coverage": coverage,
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    index_path = output_dir / "chart-index.json"
    index_path.write_text(
        json.dumps(chart_index, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    if failures:
        raise ValueError("; ".join(failures))

    return {**chart_index, "index_path": str(index_path)}


__all__ = [
    "KINDS",
    "render_from_manifest",
    "render_single",
    "build_output_manifest",
    "load_theme",
    "apply_theme",
    "detect_cjk_fonts",
    "configure_cjk_fonts",
]
