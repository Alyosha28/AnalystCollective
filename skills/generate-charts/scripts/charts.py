"""Research-report charts CLI -- delegates to per-chart modules and theme system."""

from __future__ import annotations
import argparse, importlib, json, os, sys, types

_scripts_dir = os.path.dirname(os.path.abspath(__file__))

# ``generate-charts`` cannot be imported as a normal Python package because its
# directory name contains a hyphen. Give direct CLI execution a small synthetic
# package so this module and every per-chart module can use their real relative
# imports consistently. This also works when tests import ``charts`` directly
# from the scripts directory.
_package_name = "_equity_generate_charts"
_package = sys.modules.get(_package_name)
if _package is None:
    _package = types.ModuleType(_package_name)
    _package.__path__ = [_scripts_dir]
    sys.modules[_package_name] = _package

import matplotlib
matplotlib.use("Agg")

_theme_module = importlib.import_module(f"{_package_name}.theme")
apply_theme = _theme_module.apply_theme
_deep_merge = _theme_module._deep_merge
configure_cjk_fonts = importlib.import_module(
    f"{_package_name}.cjk_fonts"
).configure_cjk_fonts


def _renderer(module_name):
    return importlib.import_module(
        f"{_package_name}.{module_name}"
    ).render


render_montecarlo = _renderer("chart_montecarlo")
render_breakeven = _renderer("chart_breakeven")
render_terminal = _renderer("chart_terminal")
render_football = _renderer("chart_football")
render_comps = _renderer("chart_comps")
render_tornado = _renderer("chart_tornado")
render_revenue_traj = _renderer("chart_revenue_traj")
render_roic_spread = _renderer("chart_roic_spread")
render_scenarios = _renderer("chart_scenarios")
render_price_vs_value = _renderer("chart_price_vs_value")
render_waterfall = _renderer("chart_waterfall")
render_strategic_value_bridge = _renderer("chart_strategic_value_bridge")
render_capex_cycle = _renderer("chart_capex_cycle")
render_risk_matrix = _renderer("chart_risk_matrix")

KINDS = {
    "montecarlo": render_montecarlo,
    "football": render_football,
    "comps": render_comps,
    "breakeven": render_breakeven,
    "tornado": render_tornado,
    "terminal": render_terminal,
    "revenue_traj": render_revenue_traj,
    "roic_spread": render_roic_spread,
    "scenarios": render_scenarios,
    "price_vs_value": render_price_vs_value,
    "waterfall": render_waterfall,
    "strategic_value_bridge": render_strategic_value_bridge,
    "capex_cycle": render_capex_cycle,
    "risk_matrix": render_risk_matrix,
}


def render_single(kind, in_path, out_dir, name=None, ticker=None,
                  theme_name="default", lang="en-US"):
    theme = apply_theme(theme_name, lang)
    with open(in_path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    fn = KINDS[kind]
    default_name = f"{ticker}_{kind}" if ticker else kind
    return fn(data, out_dir, name=name or default_name, theme=theme, lang=lang)


def render_manifest(manifest_path, *, theme_name=None, lang=None):
    with open(manifest_path, "r", encoding="utf-8") as fh:
        manifest = json.load(fh)
    ticker = manifest.get("ticker", "UNKNOWN")
    manifest_dir = os.path.dirname(os.path.abspath(manifest_path))
    output_dir = manifest.get("output_dir", "figs")
    if not os.path.isabs(output_dir):
        output_dir = os.path.join(manifest_dir, output_dir)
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
    elif not coverage.get("complete") or not coverage.get(
        "publication_eligible"
    ):
        missing = coverage.get("missing_required_slots", [])
        detail = f": {', '.join(missing)}" if missing else ""
        failures.append(
            f"chart coverage is {coverage.get('status', 'INCOMPLETE')}{detail}"
        )
    for chart in charts:
        kind = chart.get("kind", "")
        priority = chart.get("priority", "required")
        stem = f"{ticker}_{chart.get('name', kind)}"
        (required if priority == "required" else optional).append(stem)
        in_path = chart.get("in")
        if kind not in KINDS:
            if priority == "required":
                failures.append(f"unsupported required chart kind: {kind}")
            continue
        if not in_path:
            if priority == "required":
                failures.append(f"required chart '{kind}' has no input")
            continue
        if not os.path.isabs(in_path):
            in_path = os.path.join(manifest_dir, in_path)
        if not os.path.exists(in_path):
            if priority == "required":
                failures.append(f"required chart input not found: {in_path}")
            continue
        with open(in_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        fn = KINDS[kind]
        out_name = stem
        paths = fn(
            data, output_dir, name=out_name, theme=theme, lang=resolved_lang
        )
        svg_path = next((p for p in paths if p.endswith(".svg")), "")
        png_path = next((p for p in paths if p.endswith(".png")), "")
        files.append({
            "kind": kind, "svg": svg_path, "png": png_path,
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
    os.makedirs(output_dir, exist_ok=True)
    index_path = os.path.join(output_dir, "chart-index.json")
    with open(index_path, "w", encoding="utf-8") as fh:
        json.dump(chart_index, fh, indent=2, ensure_ascii=False)
    print(f"Chart index: {index_path}")
    if failures:
        raise ValueError("; ".join(failures))
    return index_path


def _main(argv=None):
    ap = argparse.ArgumentParser(
        description="Render research-report charts from engine JSON."
    )
    ap.add_argument("--manifest", default=None)
    ap.add_argument(
        "--theme", default=None,
        help="Override the manifest theme, or use default in single-chart mode.",
    )
    ap.add_argument(
        "--lang", default=None,
        help="Override the manifest language, or use en-US in single-chart mode.",
    )
    ap.add_argument("--kind", default=None, choices=sorted(KINDS))
    ap.add_argument("--in", dest="in_path", default=None)
    ap.add_argument("--out", default="figs")
    ap.add_argument("--ticker", default=None)
    ap.add_argument("--name", default=None)
    args = ap.parse_args(argv)

    if args.manifest:
        if not os.path.exists(args.manifest):
            print("Error: manifest not found", file=sys.stderr)
            return 1
        try:
            render_manifest(
                args.manifest, theme_name=args.theme, lang=args.lang
            )
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
        return 0

    if not args.kind or not args.in_path:
        ap.print_help()
        return 1
    if not os.path.exists(args.in_path):
        print("Error: input not found", file=sys.stderr)
        return 1

    paths = render_single(
        kind=args.kind, in_path=args.in_path, out_dir=args.out,
        name=args.name, ticker=args.ticker,
        theme_name=args.theme or "default", lang=args.lang or "en-US",
    )
    print("wrote:")
    for p in paths:
        print(f"  {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
