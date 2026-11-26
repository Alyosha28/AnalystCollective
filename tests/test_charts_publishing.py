"""Tests for analyst_collective.charts and analyst_collective.publishing."""

from __future__ import annotations

import json
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from analyst_collective.charts import (
    KINDS,
    configure_cjk_fonts,
    detect_cjk_fonts,
    load_theme,
    render_from_manifest,
    render_single,
)
from analyst_collective.charts.builders import (
    build_capex_data,
    build_css_vars,
    build_history_data,
    build_risks_data,
    build_scenarios_data,
    build_waterfall_data,
)
from analyst_collective.charts.manifest import build_output_manifest
from analyst_collective.charts.theme import load_design_tokens
from analyst_collective.publishing import (
    lint_report,
    load_css,
    md_to_html,
    render_report_pdf,
    verify_chart_coverage,
    verify_pdf,
)

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "templates"


def _minimal_png_bytes() -> bytes:
    def _chunk(tag: bytes, data: bytes) -> bytes:
        c = tag + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\x00\x00\x00\x00")
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def _all_14_payloads() -> dict[str, dict]:
    revenues = [50000, 75000, 100000, 125000, 150000]
    margins = [0.10, 0.15, 0.20, 0.25, 0.30]
    return {
        "montecarlo": {
            "company": "Example Corp",
            "ticker": "EXM",
            "valuation_date": "2026-07-21",
            "values": list(np.random.default_rng(42).normal(145, 30, 500)),
            "percentiles": {"p5": 95, "p25": 125, "p50": 145, "p75": 165, "p95": 195},
            "price": 120.0,
            "price_percentile": 0.20,
            "mos_band": {"buy_below": 101.5, "median": 145.0, "rich_above": 217.5, "mos": 0.30},
        },
        "football": {
            "company": "Example Corp",
            "ticker": "EXM",
            "valuation_date": "2026-07-21",
            "price": 95.0,
            "lenses": [
                {"label": "DCF (base)", "low": 120, "high": 170, "mid": 145},
                {"label": "Peer P/E", "low": 100, "high": 155, "mid": 128},
                {"label": "DCF (bear)", "low": 75, "high": 110, "mid": 92},
            ],
        },
        "comps": {
            "company": "Example Corp",
            "ticker": "EXM",
            "valuation_date": "2026-07-21",
            "price": 95.0,
            "multiples": {"EV/Sales": 4.0, "P/E": 20.0},
            "implied": {"EV/Sales": 110.0, "P/E": 135.0},
        },
        "breakeven": {
            "company": "Example Corp",
            "ticker": "EXM",
            "valuation_date": "2026-07-21",
            "revenues": revenues,
            "margins": margins,
            "grid": [[r * m / 1000.0 for m in margins] for r in revenues],
            "price": 95.0,
        },
        "tornado": {
            "base": 145.0,
            "drivers": [
                {"name": "Revenue growth", "low": 105, "high": 195},
                {"name": "Operating margin", "low": 118, "high": 168},
                {"name": "WACC", "low": 125, "high": 160},
            ],
        },
        "terminal": {
            "company": "Example Corp",
            "ticker": "EXM",
            "valuation_date": "2026-07-21",
            "value_per_share": 145.0,
            "operating_asset_value": 140000.0,
            "terminal_pct_of_value": 0.72,
            "explicit_pct": 0.28,
        },
        "revenue_traj": {
            "years": [2025, 2026, 2027, 2028, 2029],
            "revenue": [9350, 10285, 11314, 12445, 13690],
            "revenue_growth": [0.10, 0.10, 0.10, 0.10, 0.10],
            "op_margin": [0.23, 0.24, 0.25, 0.26, 0.27],
            "fcff_margin": [0.15, 0.16, 0.17, 0.18, 0.18],
            "historical_revenue": [5800, 6700, 7600],
            "historical_margin": [0.19, 0.20, 0.21],
            "historical_years": [2022, 2023, 2024],
        },
        "roic_spread": {
            "years": [1, 2, 3, 4, 5],
            "roic": [0.18, 0.19, 0.20, 0.19, 0.17],
            "wacc": [0.09] * 5,
            "spread": [0.09, 0.10, 0.11, 0.10, 0.08],
            "competitive_advantage_period": 4,
        },
        "scenarios": build_scenarios_data(),
        "price_vs_value": build_history_data(),
        "waterfall": build_waterfall_data(),
        "strategic_value_bridge": {
            "ticker": "EXM",
            "company": "Example Corp",
            "as_of": "2026-07-21",
            "capturable_components": [{"name": "Contract", "value_per_share": 4.0}],
            "externality_components": [{"name": "Public benefit", "value_per_share": 8.0}],
            "net_shareholder_strategic_value_per_share": 3.0,
            "chart": {
                "base_value": 50.0,
                "price": 42.0,
                "steps": [
                    {"label": "Commercial value", "value": 50.0, "delta": 0.0},
                    {"label": "Contract", "value": 54.0, "delta": 4.0},
                    {"label": "Obligation", "value": 53.0, "delta": -1.0, "is_positive": False},
                    {"label": "Shareholder value", "value": 53.0, "delta": 3.0},
                ],
            },
        },
        "capex_cycle": build_capex_data(),
        "risk_matrix": build_risks_data(),
    }


def test_no_synthetic_package_hack_and_14_kinds_registered():
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys, analyst_collective.charts as c; "
                "assert '_equity_generate_charts' not in sys.modules; "
                "assert len(c.KINDS) == 14"
            ),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert len(KINDS) == 14


@pytest.mark.parametrize("kind", sorted(_all_14_payloads().keys()))
def test_render_single_all_14_chart_kinds(tmp_path: Path, kind: str):
    payloads = _all_14_payloads()
    in_file = tmp_path / f"{kind}.json"
    in_file.write_text(json.dumps(payloads[kind]), encoding="utf-8")
    out_dir = tmp_path / "figs"

    paths = render_single(kind, in_file, out_dir, ticker="EXM", theme_name="default", lang="en-US")
    assert len(paths) == 2
    svg = next(p for p in paths if p.suffix == ".svg")
    png = next(p for p in paths if p.suffix == ".png")
    assert svg.is_file() and svg.stat().st_size > 0
    assert png.is_file() and png.stat().st_size > 0
    ET.parse(svg)


def test_themes_design_tokens_and_cjk_detection():
    tokens = load_design_tokens()
    assert tokens.get("version") == "1.0.0"
    css_vars = build_css_vars()
    assert "--ink:" in css_vars

    goldman = load_theme("goldman")
    assert goldman["palette"]["accent"] == "#003A70"
    assert goldman["palette"]["grid"] == "#D1D5DB"

    cjk_info = detect_cjk_fonts("zh-CN")
    assert set(cjk_info) >= {"sans_serif", "serif", "mono", "available", "detection_method", "all_cjk_fonts"}
    configure_cjk_fonts("zh-CN")


def test_build_output_manifest_and_render_from_manifest(tmp_path: Path):
    payloads = _all_14_payloads()
    engine_dir = tmp_path / "engine_outputs"
    engine_dir.mkdir()
    (engine_dir / "dcf.json").write_text(json.dumps(payloads["terminal"]), encoding="utf-8")
    (engine_dir / "mc.json").write_text(json.dumps(payloads["montecarlo"]), encoding="utf-8")
    (engine_dir / "breakeven.json").write_text(json.dumps(payloads["breakeven"]), encoding="utf-8")
    (engine_dir / "comps.json").write_text(json.dumps(payloads["comps"]), encoding="utf-8")

    manifest_path = tmp_path / "model" / "output-manifest.json"
    manifest = build_output_manifest(
        engine_dir, manifest_path, ticker="EXM", company="Example Corp", theme="goldman", lang="en-US"
    )
    assert manifest_path.is_file()
    assert manifest["coverage"]["status"] == "COMPLETE"
    assert manifest["coverage"]["publication_eligible"] is True
    assert manifest["theme"] == "goldman"
    assert not Path(manifest["engine_outputs"]["dcf_result"]).is_absolute()

    index = render_from_manifest(manifest_path)
    index_file = Path(index["index_path"])
    assert index_file.is_file()
    assert index["coverage"]["complete"] is True
    assert {"terminal", "montecarlo", "breakeven", "comps"} <= {f["kind"] for f in index["files"]}
    for item in index["files"]:
        assert Path(item["svg"]).is_file()
        assert Path(item["png"]).is_file()


def test_render_from_manifest_rejects_incomplete_coverage(tmp_path: Path):
    payloads = _all_14_payloads()
    engine_dir = tmp_path / "engine_outputs"
    engine_dir.mkdir()
    (engine_dir / "dcf.json").write_text(json.dumps(payloads["terminal"]), encoding="utf-8")

    manifest_path = tmp_path / "output-manifest.json"
    manifest = build_output_manifest(engine_dir, manifest_path, ticker="EXM", company="Example Corp")
    assert manifest["coverage"]["status"] == "MISSING_REQUIRED_INPUTS"

    with pytest.raises(ValueError, match="MISSING_REQUIRED_INPUTS"):
        render_from_manifest(manifest_path)


def test_lint_report_compatibility_and_bad_sample():
    freeport_res = lint_report(TEMPLATES / "freeport.report.example.md", strict=False)
    assert freeport_res["status"] == "PASS"
    assert freeport_res["fail_count"] == 0

    nvda_res = lint_report(TEMPLATES / "report.example.md", strict=False)
    assert nvda_res["status"] == "PASS"
    assert nvda_res["fail_count"] == 0

    bad_res = lint_report(ROOT / "tests" / "bad_report.sample.md", strict=True)
    assert bad_res["status"] == "FAIL"
    assert bad_res["fail_count"] >= 5
    rules = {issue["rule"] for issue in bad_res["issues"] if issue["severity"] == "FAIL"}
    assert {"second-person", "emoji", "banned-callout"} <= rules


def test_publishing_html_css_base64_and_chart_coverage(tmp_path: Path):
    css = load_css("professional", cjk=True)
    assert "--ink:" in css
    assert "@font-face" in css
    assert len(load_css("bw", cjk=False)) > 100
    assert len(load_css("internal", cjk=False)) > 100

    figs_dir = tmp_path / "figs"
    figs_dir.mkdir()
    (figs_dir / "EXM_terminal.png").write_bytes(_minimal_png_bytes())

    md = (
        "# Example Corp\n\n"
        "**Rating:** BUY | **Intrinsic value:** $145 | **Price:** $95\n\n"
        "## Valuation\n\n"
        "![Terminal](figs/EXM_terminal)\n"
    )
    html_body = md_to_html(md, figs_dir, inline_svg=False, base_dir=tmp_path)
    assert "data:image/png;base64," in html_body
    assert '<div class="rating-box">' in html_body

    cov_ok = verify_chart_coverage(
        {"required": ["EXM_terminal"], "optional": []}, html_body, scan_mode="html"
    )
    assert cov_ok["passed"] is True

    cov_fail = verify_chart_coverage(
        {"required": ["EXM_terminal", "EXM_montecarlo"], "optional": []}, html_body, scan_mode="html"
    )
    assert cov_fail["passed"] is False
    assert cov_fail["missing_required"] == ["EXM_montecarlo"]


def test_render_report_pdf_missing_engine_and_mocked_visual_previews(tmp_path: Path):
    figs_dir = tmp_path / "figs"
    figs_dir.mkdir()
    (figs_dir / "EXM_terminal.png").write_bytes(_minimal_png_bytes())

    report_md = tmp_path / "report.md"
    report_md.write_text(
        "# Example Corp\n\n**Rating:** BUY\n\n## Chart\n\n![Terminal](figs/EXM_terminal)\n",
        encoding="utf-8",
    )
    chart_index = figs_dir / "chart-index.json"
    chart_index.write_text(
        json.dumps({"ticker": "EXM", "required": ["EXM_terminal"], "optional": []}),
        encoding="utf-8",
    )

    out_pdf = tmp_path / "out" / "report.pdf"
    html_out = tmp_path / "out" / "report.html"

    # Missing binary engine returns clear status dict without raising
    with patch("analyst_collective.publishing.pdf.detect_engine", return_value=None):
        no_engine_res = render_report_pdf(
            report_md, out_pdf, chart_index=chart_index, lang="en-US", cjk=False, html_out=html_out
        )
    assert no_engine_res["status"] == "ENGINE_UNAVAILABLE"
    assert no_engine_res["ok"] is False
    assert no_engine_res["engine_available"] is False
    assert html_out.is_file()
    assert no_engine_res["chart_coverage"]["passed"] is True

    # Mocked PDF render + verify_visual emits previews/page_*.png
    def _fake_fallback(md_abs, pdf_path, html_doc, css, **kwargs):
        Path(pdf_path).write_bytes(b"%PDF-1.4\n%%EOF\n")
        return str(pdf_path), "weasyprint", None

    def _fake_previews(pdf_path, n_pages=3, dpi=110, previews_dir=None):
        pdir = previews_dir or (Path(pdf_path).parent / "previews")
        pdir.mkdir(parents=True, exist_ok=True)
        p1 = pdir / "page_1.png"
        p1.write_bytes(_minimal_png_bytes())
        return [str(p1)]

    with patch("analyst_collective.publishing.pdf._render_with_fallback", side_effect=_fake_fallback), \
         patch("analyst_collective.publishing.pdf.render_pdf_previews", side_effect=_fake_previews):
        mock_res = render_report_pdf(
            report_md, out_pdf, chart_index=chart_index, lang="en-US", cjk=False, verify_visual=True
        )
    assert mock_res["status"] == "PASS"
    assert mock_res["ok"] is True
    assert Path(mock_res["pdf_path"]).is_file()
    assert verify_pdf(mock_res["pdf_path"])["all_checks_pass"] is True
    assert mock_res["previews"] == [str(out_pdf.parent / "previews" / "page_1.png")]
    assert Path(mock_res["previews"][0]).is_file()


def test_render_report_pdf_real_weasyprint_if_available(tmp_path: Path):
    from analyst_collective.publishing.pdf import detect_engine

    engine = detect_engine()
    if engine not in {"weasyprint", "playwright", "chrome-headless"}:
        pytest.skip("No real PDF binary engine installed in environment")

    figs_dir = tmp_path / "figs"
    figs_dir.mkdir()
    (figs_dir / "EXM_terminal.png").write_bytes(_minimal_png_bytes())

    report_md = tmp_path / "report.md"
    report_md.write_text(
        "# Example Corp\n\n**Rating:** BUY | **Intrinsic value:** $145 | **Price:** $95\n\n"
        "## Summary\n\nEducational analysis, not investment advice.\n\n"
        "![Terminal](figs/EXM_terminal)\n",
        encoding="utf-8",
    )
    chart_index = figs_dir / "chart-index.json"
    chart_index.write_text(
        json.dumps({"ticker": "EXM", "required": ["EXM_terminal"], "optional": []}),
        encoding="utf-8",
    )
    out_pdf = tmp_path / "real_report.pdf"
    res = render_report_pdf(report_md, out_pdf, chart_index=chart_index, lang="en-US", cjk=False)
    assert res["status"] == "PASS", res
    assert res["ok"] is True
    assert out_pdf.is_file()
    assert out_pdf.read_bytes()[:5] == b"%PDF-"
