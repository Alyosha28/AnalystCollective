"""Executable contracts for manifest -> charts -> PDF publication flow."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from analyst_collective import charts
from analyst_collective.charts import manifest as build_manifest
from analyst_collective.publishing import pdf as render_pdf


def _comps_payload() -> dict:
    return {
        "target": "Example",
        "company": "Example",
        "ticker": "EXM",
        "valuation_date": "2026-07-21",
        "price": 42.0,
        "multiples": {"EV/Sales": 4.0, "P/E": 20.0},
        "implied": {"EV/Sales": 50.0, "P/E": 62.0},
        "range": {"min": 50.0, "max": 62.0, "median": 56.0},
    }


def _strategic_payload() -> dict:
    return {
        "ticker": "EXM",
        "company": "Example",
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
    }


def test_direct_charts_render_single_handles_comps(tmp_path: Path):
    comps = tmp_path / "comps.json"
    comps.write_text(json.dumps(_comps_payload()), encoding="utf-8")
    out_dir = tmp_path / "figs"

    paths = charts.render_single("comps", comps, out_dir, ticker="EXM")
    assert len(paths) == 2
    assert (out_dir / "EXM_comps.svg").is_file()
    assert (out_dir / "EXM_comps.png").is_file()


def test_manifest_includes_only_inputs_and_records_missing_stages(tmp_path: Path):
    comps = tmp_path / "comps.json"
    comps.write_text(json.dumps(_comps_payload()), encoding="utf-8")
    manifest = build_manifest.assemble_manifest(
        {"comps": str(comps)},
        {
            "ticker": "EXM",
            "company": "Example",
            "valuation_date": "2026-07-21",
            "theme": "ms",
            "lang": "de-DE",
        },
    )

    assert manifest["theme"] == "ms"
    assert manifest["lang"] == "de-DE"
    assert [item["kind"] for item in manifest["charts"]] == ["comps"]
    assert manifest["charts"] == manifest["chart_requests"]
    assert manifest["charts"][0]["priority"] == "optional"
    missing_slots = {item["input_slot"] for item in manifest["missing_inputs"]}
    assert {"dcf_result", "football", "durability", "strategic_value"} <= missing_slots
    assert all("in" in item for item in manifest["charts"])
    assert manifest["coverage"]["profile"] == "full_initiation"
    assert manifest["coverage"]["complete"] is False
    assert {"dcf_result", "monte_carlo", "breakeven"} == set(
        manifest["coverage"]["missing_required_slots"]
    )


def test_default_full_initiation_missing_core_inputs_cannot_pass(tmp_path: Path):
    dcf = tmp_path / "dcf.json"
    dcf.write_text(json.dumps({"terminal_pct_of_value": 0.45}), encoding="utf-8")
    manifest = build_manifest.assemble_manifest(
        {"dcf_result": str(dcf)},
        {"ticker": "EXM", "company": "Example", "valuation_date": "2026-07-21"},
    )
    assert manifest["coverage"]["status"] == "MISSING_REQUIRED_INPUTS"
    assert manifest["coverage"]["missing_required_slots"] == ["monte_carlo", "breakeven"]
    assert [item["kind"] for item in manifest["charts"]] == ["terminal"]

    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="MISSING_REQUIRED_INPUTS"):
        charts.render_from_manifest(manifest_path)

    index_path = tmp_path / "figs" / "chart-index.json"
    raw_index = json.loads(index_path.read_text(encoding="utf-8"))
    assert raw_index["required"] == ["EXM_terminal"]
    assert render_pdf.load_chart_index(str(index_path))["valid"] is False


def test_manifest_theme_and_language_overrides_are_applied(tmp_path: Path):
    terminal = tmp_path / "dcf.json"
    terminal.write_text(json.dumps({"terminal_pct_of_value": 0.45}), encoding="utf-8")
    manifest = {
        "ticker": "EXM",
        "generated_at": "2026-07-21",
        "theme": "default",
        "lang": "en-US",
        "output_dir": "figs",
        "coverage": {
            "profile": "custom",
            "required_slots": ["dcf_result"],
            "missing_required_slots": [],
            "complete": True,
            "publication_eligible": True,
            "status": "COMPLETE",
        },
        "charts": [{
            "kind": "terminal",
            "priority": "required",
            "in": str(terminal),
        }],
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    index = charts.render_from_manifest(manifest_path, theme_name="goldman", lang="fr-FR")
    assert index["theme"] == "goldman"
    assert index["lang"] == "fr-FR"
    assert index["required"] == ["EXM_terminal"]
    saved_index = json.loads((tmp_path / "figs" / "chart-index.json").read_text("utf-8"))
    assert saved_index["theme"] == "goldman"
    assert saved_index["lang"] == "fr-FR"


def test_build_output_manifest_applies_metadata_and_required_slot_overrides(tmp_path: Path):
    payload = _comps_payload()
    payload.update({
        "ticker": "EXM",
        "company": "Example",
        "valuation_date": "2026-07-21",
        "theme": "default",
        "lang": "en-US",
    })
    (tmp_path / "comps.json").write_text(json.dumps(payload), encoding="utf-8")
    output = tmp_path / "manifest.json"

    manifest = build_manifest.build_output_manifest(
        tmp_path,
        output,
        ticker="EXM",
        company="Example",
        theme="ms",
        lang="it-IT",
        required_slots=("comps",),
    )

    assert output.is_file()
    assert manifest["theme"] == "ms"
    assert manifest["lang"] == "it-IT"
    assert not Path(manifest["engine_outputs"]["comps"]).is_absolute()
    assert manifest["coverage"] == {
        "profile": "custom",
        "required_slots": ["comps"],
        "missing_required_slots": [],
        "identity_missing_by_slot": {},
        "complete": True,
        "publication_eligible": True,
        "status": "COMPLETE",
    }


def test_custom_profile_can_require_a_composed_optional_slot(tmp_path: Path):
    scenarios = tmp_path / "scenarios.json"
    scenarios.write_text(
        json.dumps({
            "company": "Example",
            "ticker": "EXM",
            "valuation_date": "2026-07-21",
            "scenarios": [{"name": "Base", "value": 50.0}],
        }),
        encoding="utf-8",
    )
    manifest = build_manifest.assemble_manifest(
        {"scenarios": str(scenarios)},
        {"ticker": "EXM", "company": "Example", "valuation_date": "2026-07-21"},
        required_slots=("scenarios",),
    )
    assert manifest["coverage"]["complete"] is True
    assert manifest["charts"][0]["kind"] == "scenarios"
    assert manifest["charts"][0]["priority"] == "required"

    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    index = render_pdf.load_chart_index(str(manifest_path))
    assert index["valid"] is True
    assert index["required"] == ["EXM_scenarios"]
    coverage = render_pdf.verify_chart_coverage(index, "<p>No chart</p>")
    assert coverage["passed"] is False
    assert coverage["missing_required"] == ["EXM_scenarios"]


def test_manifest_rejects_cross_issuer_engine_mix(tmp_path: Path):
    dcf = tmp_path / "dcf.json"
    dcf.write_text(json.dumps({
        "ticker": "EXM",
        "company": "Example",
        "valuation_date": "2026-07-21",
        "terminal_pct_of_value": 0.45,
    }), encoding="utf-8")
    monte_carlo = tmp_path / "monte_carlo.json"
    monte_carlo.write_text(json.dumps({
        "ticker": "OTHER",
        "company": "Other Corp",
        "valuation_date": "2026-07-21",
        "values": [40.0, 50.0],
        "percentiles": {"50": 45.0},
    }), encoding="utf-8")

    with pytest.raises(ValueError, match="identity conflict"):
        build_manifest.assemble_manifest(
            {"dcf_result": str(dcf), "monte_carlo": str(monte_carlo)},
            {"ticker": "EXM", "company": "Example", "valuation_date": "2026-07-21"},
            required_slots=("dcf_result", "monte_carlo"),
        )


def test_formal_complete_slot_set_without_input_identity_is_incomplete(tmp_path: Path):
    payloads = {
        "dcf_result": {"terminal_pct_of_value": 0.45},
        "monte_carlo": {"values": [40.0, 50.0]},
        "breakeven": {"grid": [[40.0]], "revenues": [1.0], "margins": [0.1]},
    }
    paths = {}
    for slot, payload in payloads.items():
        path = tmp_path / f"{slot}.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        paths[slot] = str(path)

    manifest = build_manifest.assemble_manifest(
        paths,
        {"ticker": "EXM", "company": "Example", "valuation_date": "2026-07-21"},
    )
    assert manifest["coverage"]["status"] == "IDENTITY_INCOMPLETE"
    assert manifest["coverage"]["complete"] is False
    assert set(manifest["coverage"]["identity_missing_by_slot"]) == set(payloads)


def test_chart_missing_placeholder_never_counts_as_embedded():
    index = {"required": ["EXM_terminal"], "optional": []}
    html = (
        '<!-- chart: EXM_terminal.svg -->'
        '<div class="chart-missing" data-chart="EXM_terminal">missing</div>'
    )
    result = render_pdf.verify_chart_coverage(index, html, scan_mode="html")
    assert result["passed"] is False
    assert result["embedded"] == []
    assert result["missing_required"] == ["EXM_terminal"]
    assert result["placeholders"] == ["EXM_terminal"]


def test_failed_svg_embed_leaves_no_success_marker(tmp_path: Path):
    (tmp_path / "EXM_terminal.svg").write_text("not an svg", encoding="utf-8")
    html = render_pdf._resolve_charts(
        "![Terminal](figs/EXM_terminal)", str(tmp_path), inline_svg=True
    )
    assert "chart-missing" in html
    assert "<!-- chart:" not in html


def test_explicit_empty_chart_index_fails_before_renderer(tmp_path: Path):
    report = tmp_path / "report.md"
    report.write_text("# Example\n\nNo charts.\n", encoding="utf-8")
    empty_index = tmp_path / "chart-index.json"
    empty_index.write_text(
        json.dumps({"ticker": "EXM", "required": [], "optional": []}),
        encoding="utf-8",
    )

    with patch.object(render_pdf, "_render_with_fallback") as renderer:
        result = render_pdf.render_report_pdf(
            report,
            tmp_path / "report.pdf",
            engine="weasyprint",
            cjk=False,
            chart_index=empty_index,
        )
    assert result["ok"] is False
    assert result["status"] == "FAIL"
    renderer.assert_not_called()


def test_pdf_verifier_rejects_empty_html_and_oversize(tmp_path: Path):
    empty = tmp_path / "empty.pdf"
    empty.write_bytes(b"")
    html = tmp_path / "not-a-pdf.pdf"
    html.write_bytes(b"<html>diagnostic only</html>")
    valid = tmp_path / "valid.pdf"
    valid.write_bytes(b"%PDF-1.4\n%%EOF\n")

    assert not render_pdf.verify_pdf(str(empty))["all_checks_pass"]
    assert not render_pdf.verify_pdf(str(html))["all_checks_pass"]
    assert render_pdf.verify_pdf(str(valid))["all_checks_pass"]
    assert not render_pdf.verify_pdf(str(valid), max_size_mb=0)["all_checks_pass"]


def test_pandoc_only_html_is_not_pdf_success(tmp_path: Path):
    md = tmp_path / "report.md"
    md.write_text("# Example\n", encoding="utf-8")
    with patch.object(render_pdf.subprocess, "run") as run:
        result, used_engine, fallback_html = render_pdf._render_with_fallback(
            md,
            str(tmp_path / "report.pdf"),
            "<html></html>",
            "",
            start_from="pandoc-only",
        )
    run.assert_called_once()
    assert result is None
    assert used_engine is None
    assert fallback_html == str(tmp_path / "report.html")


def test_render_rejects_renderer_result_without_pdf_signature(tmp_path: Path):
    report = tmp_path / "report.md"
    report.write_text("# Example\n\nText.\n", encoding="utf-8")
    output = tmp_path / "report.pdf"

    def fake_renderer(*args, **kwargs):
        del args, kwargs
        output.write_text("<html>not pdf</html>", encoding="utf-8")
        return str(output), "weasyprint", None

    with patch.object(render_pdf, "detect_engine", return_value="weasyprint"), \
         patch.object(render_pdf, "_render_with_fallback", side_effect=fake_renderer):
        result = render_pdf.render_report_pdf(
            report, output, engine="weasyprint", cjk=False
        )
    assert result["ok"] is False
    assert result["status"] == "FAIL"


def test_manifest_to_charts_to_pdf_contract(tmp_path: Path):
    comps = tmp_path / "comps.json"
    comps.write_text(json.dumps(_comps_payload()), encoding="utf-8")
    strategic = tmp_path / "strategic_value.json"
    strategic.write_text(json.dumps(_strategic_payload()), encoding="utf-8")

    manifest = build_manifest.assemble_manifest(
        {"comps": str(comps), "strategic_value": str(strategic)},
        {"ticker": "EXM", "company": "Example", "valuation_date": "2026-07-21"},
        required_slots=("comps", "strategic_value"),
    )
    manifest_path = tmp_path / "output-manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    index = charts.render_from_manifest(manifest_path)
    index_path = Path(index["index_path"])
    assert index["required"] == ["EXM_comps", "EXM_strategic_value_bridge"]
    assert {item["kind"] for item in index["files"]} == {"comps", "strategic_value_bridge"}

    report = tmp_path / "report.md"
    report.write_text(
        "# Example\n\n"
        "![Comparable values](figs/EXM_comps)\n\n"
        "![Strategic value](figs/EXM_strategic_value_bridge)\n",
        encoding="utf-8",
    )
    output = tmp_path / "report.pdf"

    def fake_pdf_renderer(*args, **kwargs):
        del args, kwargs
        output.write_bytes(b"%PDF-1.4\n%%EOF\n")
        return str(output), "weasyprint", None

    with patch.object(render_pdf, "detect_engine", return_value="weasyprint"), \
         patch.object(render_pdf, "_render_with_fallback", side_effect=fake_pdf_renderer):
        result = render_pdf.render_report_pdf(
            report,
            output,
            engine="weasyprint",
            cjk=False,
            chart_index=index_path,
        )

    assert result["ok"] is True
    assert result["status"] == "PASS"
    assert result["pdf_path"] == str(output)
    assert render_pdf.verify_pdf(str(output))["all_checks_pass"]
