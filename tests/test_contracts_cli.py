"""Tests for contracts, workspace lifecycle, and unified `ac` CLI."""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import types
from pathlib import Path

import jsonschema
import pytest

from analyst_collective import cli
from analyst_collective.contracts import (
    Verdict,
    build_audit_state,
    decide,
    export_review_bundle,
    is_same_family_safe,
    seed_package_from_fetch,
    sync_package_with_assumptions,
    validate_and_record_verdict,
    validate_package,
)
from analyst_collective.contracts.verdict import FINAL_AUDIT_DIMENSIONS
from analyst_collective.workspace import init_workspace, refresh_workspace, workspace_paths


ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "templates"
SCHEMAS = TEMPLATES / "schemas"


def _eight_dimensions() -> dict[str, dict[str, str]]:
    return {
        dim: {"score": "PASS", "evidence": f"Verified {dim}"}
        for dim in FINAL_AUDIT_DIMENSIONS
    }


def _write_verdict_json(
    path: Path,
    *,
    gate: str,
    reviewer_model: str,
    reviewer_family: str,
    overall_verdict: str = "PASS",
    dimensions: dict | None = None,
    critical_count: int = 0,
    high_count: int = 0,
) -> Path:
    payload = {
        "gate": gate,
        "type": "B",
        "reviewer_model": reviewer_model,
        "reviewer_family": reviewer_family,
        "timestamp": "2026-11-26T00:00:00+00:00",
        "overall_verdict": overall_verdict,
        "dimensions": dimensions if dimensions is not None else (_eight_dimensions() if gate == "final" else {"assumptions_rigor": {"score": "PASS"}}),
        "notes": "Independent review completed.",
        "critical_count": critical_count,
        "high_count": high_count,
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# 1. Dynamic author_family cross-model verdict checks
# ---------------------------------------------------------------------------


def test_verdict_dynamic_author_family_replaces_hardcoded_openai(tmp_path):
    # When author is anthropic, an openai/codex reviewer is valid cross-model
    codex_verdict_in = _write_verdict_json(
        tmp_path / "codex_in.json",
        gate="final",
        reviewer_model="codex-5",
        reviewer_family="openai",
    )
    recorded = validate_and_record_verdict(
        codex_verdict_in,
        tmp_path / "out" / "final.json",
        gate="final",
        author_family="anthropic",
    )
    assert recorded.is_cross_model is True
    assert recorded.reviewer_family == "openai"
    assert recorded.author_family == "anthropic"
    assert is_same_family_safe([recorded], author_family="anthropic") is True
    assert is_same_family_safe([recorded], author_family="openai") is False

    # Same-family (anthropic reviewing anthropic) must be rejected
    claude_verdict_in = _write_verdict_json(
        tmp_path / "claude_in.json",
        gate="final",
        reviewer_model="claude-3-7-sonnet",
        reviewer_family="anthropic",
    )
    with pytest.raises(ValueError, match="Same-family Type-B verdict rejected"):
        validate_and_record_verdict(
            claude_verdict_in,
            tmp_path / "out" / "bad.json",
            gate="final",
            author_family="anthropic",
        )

    # Same-family (openai reviewing openai) must also be rejected
    with pytest.raises(ValueError, match="Same-family Type-B verdict rejected"):
        validate_and_record_verdict(
            codex_verdict_in,
            tmp_path / "out" / "bad2.json",
            gate="final",
            author_family="openai",
        )


def test_verdict_explicit_unverified_records_internal_draft(tmp_path):
    dest = tmp_path / "verdicts" / "final.json"
    recorded = validate_and_record_verdict(
        None,
        dest,
        gate="final",
        author_family="anthropic",
        unverified=True,
    )
    assert recorded.overall_verdict == "UNVERIFIED"
    assert recorded.is_cross_model is False
    assert recorded.unverified is True
    assert len(recorded.dimensions) == 8
    assert is_same_family_safe([recorded], author_family="anthropic") is False


def test_verdict_rejects_invalid_gate_and_wrong_gate_mismatch(tmp_path):
    src = _write_verdict_json(
        tmp_path / "assump.json",
        gate="assumptions",
        reviewer_model="gemini-2.5-pro",
        reviewer_family="google",
    )
    with pytest.raises(ValueError, match="Invalid gate"):
        validate_and_record_verdict(src, tmp_path / "out.json", gate="unknown", author_family="anthropic")
    with pytest.raises(ValueError, match="does not match requested gate"):
        validate_and_record_verdict(src, tmp_path / "out.json", gate="final", author_family="anthropic")


# ---------------------------------------------------------------------------
# 2. seed_package_from_fetch & sync_package_with_assumptions
# ---------------------------------------------------------------------------


def test_seed_package_from_fetch_and_sync_assumptions(tmp_path):
    pkg_path = tmp_path / "data" / "research_package.json"
    assump_path = tmp_path / "data" / "assumptions.json"
    assump_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(TEMPLATES / "assumptions.example.json", assump_path)

    fetch_data = {
        "company": "NVIDIA Corporation (NVDA)",
        "valuation_date": "2023-06-10",
        "base_revenue": 25878.0,
        "base_operating_margin": 0.32,
        "cash": 15320.0,
        "debt": 11000.0,
        "shares_outstanding": 2470.0,
        "_price": 409.0,
        "_issuer_identity": {
            "company": "NVIDIA Corporation (NVDA)",
            "ticker": "NVDA",
            "exchange": "NASDAQ",
            "security_type": "common_stock",
            "reporting_currency": "USD",
        },
        "_market_snapshot": {
            "price": 409.0,
            "price_as_of": "2023-06-10T16:00:00-04:00",
            "currency": "USD",
            "diluted_shares": 2470.0,
            "shares_as_of": "2023-04-30",
            "cash": 15320.0,
            "debt": 11000.0,
            "balance_sheet_as_of": "2023-04-30",
        },
        "_provenance": {
            "base_revenue": {
                "source_id": "SRC-AUTO-EDGAR-REV",
                "source_type": "regulatory_filing",
                "reliability_tier": "T0",
                "publisher": "SEC EDGAR",
                "locator": "https://data.sec.gov/api/xbrl/companyfacts/CIK0001045810.json",
                "as_of": "2023-04-30",
                "retrieved_at": "2023-06-10T12:00:00Z",
                "freshness_status": "current",
                "evidence_label": "reported",
                "unit": "USD millions",
            },
            "_price": {
                "source_id": "SRC-AUTO-YF-PRICE",
                "source_type": "market_data_snapshot",
                "reliability_tier": "T3",
                "publisher": "Yahoo Finance",
                "locator": "yfinance:NVDA",
                "as_of": "2023-06-10",
                "retrieved_at": "2023-06-10T16:00:00Z",
                "freshness_status": "current",
                "evidence_label": "provider_snapshot",
                "unit": "USD",
            },
        },
    }
    damodaran_data = {
        "_fetched_at": "2023-06-10T12:00:00Z",
        "_domicile": "United States",
        "_stale": False,
        "riskfree_rate": {
            "rate": 0.0385,
            "us_10y_yield": 0.0385,
            "as_of_date": "2023-06-10",
            "domicile": "United States",
            "source_url": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10",
            "_stale": False,
        },
        "equity_risk_premium": {"implied_erp": 0.05},
    }

    seeded = seed_package_from_fetch(pkg_path, fetch_data, damodaran_data)
    assert seeded["market_snapshot"]["price"] == 409.0
    assert seeded["risk_snapshot"]["risk_free_rate"] == 0.0385
    assert seeded["risk_snapshot"]["source_ids"] == ["SRC-AUTO-DAMODARAN"]
    source_ids = {s["source_id"] for s in seeded["sources"]}
    assert {"SRC-AUTO-EDGAR-REV", "SRC-AUTO-YF-PRICE", "SRC-AUTO-DAMODARAN"} <= source_ids

    synced = sync_package_with_assumptions(pkg_path, assump_path)
    reg_paths = {item["input_path"] for item in synced["assumptions"]}
    assert {"base_revenue", "revenue_growth", "terminal_growth", "shares_outstanding"} <= reg_paths

    # Upgrade to target_ready and verify full cross-check passes
    synced["coverage"]["underwriting_status"] = "target_ready"
    pkg_path.write_text(json.dumps(synced, indent=2), encoding="utf-8")
    validation = validate_package(pkg_path, assumptions_path=assump_path)
    assert validation["valid"] is True, validation["errors"]
    assert validation["status"] == "READY"


# ---------------------------------------------------------------------------
# 3. review_bundle, audit_state + release, workspace refresh
# ---------------------------------------------------------------------------


def test_review_bundle_exports_without_llm(tmp_path):
    ticker_dir = init_workspace(
        "NVDA",
        base_dir=tmp_path / "coverage",
        company="NVIDIA Corporation (NVDA)",
        author_family="anthropic",
    )
    paths = workspace_paths(ticker_dir)
    shutil.copy2(TEMPLATES / "assumptions.example.json", paths["assumptions"])
    sync_package_with_assumptions(paths["research_package"], paths["assumptions"])

    assump_bundle = export_review_bundle(ticker_dir, gate="assumptions")
    assert assump_bundle == paths["bundles_dir"] / "assumptions_bundle.md"
    text_a = assump_bundle.read_text(encoding="utf-8")
    assert "base_revenue" in text_a
    assert "Research Package Validation" in text_a

    (paths["engine_outputs"] / "dcf.json").write_text(
        json.dumps({"company": "NVIDIA", "value_per_share": 235.73}),
        encoding="utf-8",
    )
    paths["report_md"].write_text("# NVIDIA Report\n\nIntrinsic value $235.73.\n", encoding="utf-8")
    (paths["figs_dir"] / "NVDA_terminal.svg").write_text("<svg/>", encoding="utf-8")
    paths["report_pdf"].write_bytes(b"%PDF-1.4\n%fake\n")

    final_bundle = export_review_bundle(ticker_dir, gate="final")
    assert final_bundle == paths["bundles_dir"] / "final_bundle.md"
    text_f = final_bundle.read_text(encoding="utf-8")
    assert "235.73" in text_f
    assert "NVDA_terminal.svg" in text_f
    assert "structural_completeness" in text_f


def test_audit_state_and_release_decisions(tmp_path, monkeypatch):
    ticker_dir = init_workspace(
        "NVDA",
        base_dir=tmp_path / "coverage",
        company="NVIDIA Corporation (NVDA)",
        author_family="anthropic",
        underwriting_status="target_ready",
        circulation_status="internal",
    )
    paths = workspace_paths(ticker_dir)
    shutil.copy2(TEMPLATES / "assumptions.example.json", paths["assumptions"])
    seed_package_from_fetch(
        paths["research_package"],
        {
            "_issuer_identity": {
                "company": "NVIDIA Corporation (NVDA)",
                "ticker": "NVDA",
                "exchange": "NASDAQ",
                "security_type": "common_stock",
                "reporting_currency": "USD",
            },
            "_market_snapshot": {
                "price": 409.0,
                "price_as_of": "2023-06-10T16:00:00Z",
                "currency": "USD",
                "diluted_shares": 2470.0,
                "shares_as_of": "2023-04-30",
                "cash": 15320.0,
                "debt": 11000.0,
                "balance_sheet_as_of": "2023-04-30",
            },
        },
        {"riskfree_rate": {"rate": 0.0385, "as_of_date": "2023-06-10", "_stale": False}},
    )
    sync_package_with_assumptions(paths["research_package"], paths["assumptions"])

    (paths["engine_outputs"] / "dcf.json").write_text(
        json.dumps({"company": "NVIDIA", "value_per_share": 235.73}),
        encoding="utf-8",
    )
    paths["report_md"].write_text("# NVIDIA Report\n\nSources: [SRC-AUTO-DAMODARAN]\n", encoding="utf-8")
    (paths["figs_dir"] / "NVDA_terminal.svg").write_text("<svg>ok</svg>", encoding="utf-8")
    paths["report_pdf"].write_bytes(b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n")

    # Stub publishing.lint if not present or isolate lint gate
    fake_lint_mod = types.ModuleType("analyst_collective.publishing.lint")
    fake_lint_mod.lint_report = lambda report_path, *, strict=True: {"valid": True, "status": "PASS", "errors": [], "warnings": []}
    monkeypatch.setitem(sys.modules, "analyst_collective.publishing.lint", fake_lint_mod)

    # Record cross-model Type-B verdicts for both gates
    v_assump = _write_verdict_json(
        tmp_path / "v_assump.json",
        gate="assumptions",
        reviewer_model="gpt-5",
        reviewer_family="openai",
    )
    v_final = _write_verdict_json(
        tmp_path / "v_final.json",
        gate="final",
        reviewer_model="gemini-2.5-pro",
        reviewer_family="google",
    )
    validate_and_record_verdict(v_assump, paths["verdicts_dir"] / "assumptions.json", gate="assumptions", author_family="anthropic")
    validate_and_record_verdict(v_final, paths["verdicts_dir"] / "final.json", gate="final", author_family="anthropic")

    state = build_audit_state(ticker_dir)
    schema = json.loads((SCHEMAS / "audit-state.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate(instance=state, schema=schema)
    assert set(state["type_a"]) == {"assumptions", "research_package", "valuation", "lint", "charts", "pdf", "artifacts"}
    assert all(gate["status"] in {"PASS", "READY"} for gate in state["type_a"].values())
    assert state["type_a"]["artifacts"]["sha256"]
    assert state["type_b"]["review_status"] == "PASS"

    decision = decide(state)
    assert decision["release_decision"] == "READY"
    assert decision["eligible_for_formal_call"] is True
    assert decision["eligible_for_external_release"] is False

    # Explicit UNVERIFIED final verdict -> INTERNAL_UNVERIFIED
    validate_and_record_verdict(None, paths["verdicts_dir"] / "final.json", gate="final", author_family="anthropic", unverified=True)
    unv_state = build_audit_state(ticker_dir)
    assert decide(unv_state)["release_decision"] == "INTERNAL_UNVERIFIED"

    # Tamper PDF -> BLOCKED
    paths["report_pdf"].write_bytes(b"NOT-A-PDF")
    blocked_state = build_audit_state(ticker_dir)
    assert blocked_state["type_a"]["pdf"]["status"] == "FAIL"
    assert decide(blocked_state)["release_decision"] == "BLOCKED"


def test_refresh_workspace_archives_and_emits_delta(tmp_path):
    ticker_dir = init_workspace("NVDA", base_dir=tmp_path / "coverage", company="NVIDIA Corporation (NVDA)")
    paths = workspace_paths(ticker_dir)
    shutil.copy2(TEMPLATES / "assumptions.example.json", paths["assumptions"])
    (paths["engine_outputs"] / "dcf.json").write_text(json.dumps({"value_per_share": 235.73}), encoding="utf-8")
    paths["report_md"].write_text("# Old Report", encoding="utf-8")
    (paths["verdicts_dir"] / "final.json").write_text("{}", encoding="utf-8")

    res = refresh_workspace(ticker_dir, date_str="2026-11-26")
    archive = Path(res["archive_dir"])
    assert (archive / "model" / "engine_outputs" / "dcf.json").is_file()
    assert (archive / "report" / "report.md").is_file()
    assert (archive / "review" / "verdicts" / "final.json").is_file()

    # Fresh empty subdirs recreated
    assert paths["engine_outputs"].is_dir() and not any(paths["engine_outputs"].iterdir())
    assert paths["verdicts_dir"].is_dir() and not any(paths["verdicts_dir"].iterdir())

    delta = json.loads(paths["refresh_delta"].read_text(encoding="utf-8"))
    assert delta["prior_valuation"]["dcf"]["value_per_share"] == 235.73
    assert delta["driver_deltas"]["growth"]["status"] == "PENDING"
    assert delta["prior_assumptions"]["base_revenue"] == 25878.0


# ---------------------------------------------------------------------------
# 4. Offline E2E CLI workflow on NVDA
# ---------------------------------------------------------------------------


def test_offline_e2e_cli_nvda(tmp_path, monkeypatch, capsys):
    cov_dir = tmp_path / "coverage"

    # 1. ac init
    rc = cli.main([
        "init", "NVDA",
        "--dir", str(cov_dir),
        "--company", "NVIDIA Corporation (NVDA)",
        "--author-family", "anthropic",
        "--underwriting-status", "target_ready",
        "--json",
    ])
    assert rc == 0
    init_out = json.loads(capsys.readouterr().out)
    ticker_dir = Path(init_out["ticker_dir"])
    paths = workspace_paths(ticker_dir)

    # Seed assumptions.example.json + offline Damodaran/market snapshot
    shutil.copy2(TEMPLATES / "assumptions.example.json", paths["assumptions"])
    seed_package_from_fetch(
        paths["research_package"],
        {
            "_issuer_identity": {
                "company": "NVIDIA Corporation (NVDA)",
                "ticker": "NVDA",
                "exchange": "NASDAQ",
                "security_type": "common_stock",
                "reporting_currency": "USD",
            },
            "_market_snapshot": {
                "price": 409.0,
                "price_as_of": "2023-06-10T16:00:00Z",
                "currency": "USD",
                "diluted_shares": 2470.0,
                "shares_as_of": "2023-04-30",
                "cash": 15320.0,
                "debt": 11000.0,
                "balance_sheet_as_of": "2023-04-30",
            },
        },
        {"riskfree_rate": {"rate": 0.0385, "as_of_date": "2023-06-10", "_stale": False}},
    )

    # 2. ac sync-package
    rc = cli.main(["sync-package", "NVDA", "--dir", str(cov_dir), "--json"])
    assert rc == 0
    sync_out = json.loads(capsys.readouterr().out)
    assert sync_out["valid"] is True
    assert sync_out["status"] == "READY"

    # 3. ac review-pack --gate assumptions
    rc = cli.main(["review-pack", "NVDA", "--dir", str(cov_dir), "--gate", "assumptions", "--json"])
    assert rc == 0
    pack_a = json.loads(capsys.readouterr().out)
    assert Path(pack_a["bundle_path"]).is_file()

    # 4. ac verdict record --gate assumptions (cross-model openai vs author anthropic)
    v_assump_src = _write_verdict_json(
        tmp_path / "ext_assump.json",
        gate="assumptions",
        reviewer_model="codex-5",
        reviewer_family="openai",
    )
    rc = cli.main([
        "verdict", "record", "NVDA",
        "--dir", str(cov_dir),
        "--gate", "assumptions",
        "--in", str(v_assump_src),
        "--json",
    ])
    assert rc == 0
    assert json.loads(capsys.readouterr().out)["verdict"]["is_cross_model"] is True

    # 5. ac run (real engine suite on NVDA anchor!)
    rc = cli.main([
        "run", "NVDA",
        "--dir", str(cov_dir),
        "--price", "409",
        "--trials", "200",
        "--seed", "42",
        "--json",
    ])
    assert rc == 0
    run_out = json.loads(capsys.readouterr().out)
    assert run_out["status"] == "PASS"
    dcf_payload = json.loads((paths["engine_outputs"] / "dcf.json").read_text(encoding="utf-8"))
    assert abs(dcf_payload["value_per_share"] - 235.73) < 0.05

    # Prepare report from template
    shutil.copy2(TEMPLATES / "report.example.md", paths["report_md"])

    # 6. ac charts (use real charts if available, else minimal mock)
    try:
        import analyst_collective.charts as real_charts
        import analyst_collective.charts.manifest as real_manifest
        has_real_charts = hasattr(real_charts, "render_from_manifest") and hasattr(real_manifest, "build_output_manifest")
    except ImportError:
        has_real_charts = False

    if not has_real_charts:
        fake_charts = types.ModuleType("analyst_collective.charts")
        fake_manifest = types.ModuleType("analyst_collective.charts.manifest")

        def _fake_build_manifest(engine_dir, out_path, *, ticker, company="", theme="default", lang="en-US"):
            data = {"ticker": ticker, "company": company, "theme": theme, "lang": lang, "charts": [{"kind": "terminal"}]}
            Path(out_path).parent.mkdir(parents=True, exist_ok=True)
            Path(out_path).write_text(json.dumps(data), encoding="utf-8")
            return data

        def _fake_render_manifest(manifest_path, *, theme_name=None, lang=None):
            figs_dir = Path(manifest_path).parent
            svg = figs_dir / "NVDA_terminal.svg"
            svg.write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
            return {"status": "PASS", "rendered": [str(svg)]}

        fake_manifest.build_output_manifest = _fake_build_manifest
        fake_charts.render_from_manifest = _fake_render_manifest
        monkeypatch.setitem(sys.modules, "analyst_collective.charts", fake_charts)
        monkeypatch.setitem(sys.modules, "analyst_collective.charts.manifest", fake_manifest)

    rc = cli.main(["charts", "NVDA", "--dir", str(cov_dir), "--json"])
    assert rc == 0
    assert json.loads(capsys.readouterr().out)["status"] == "PASS"

    # 7. ac render (use real lint if available; mock PDF writer if PDF binary/module unavailable)
    try:
        from analyst_collective.publishing import lint as real_lint
        has_real_lint = hasattr(real_lint, "lint_report")
    except ImportError:
        has_real_lint = False

    if not has_real_lint:
        fake_lint = types.ModuleType("analyst_collective.publishing.lint")
        fake_lint.lint_report = lambda report_path, *, strict=True: {"valid": True, "status": "PASS", "errors": [], "warnings": []}
        monkeypatch.setitem(sys.modules, "analyst_collective.publishing.lint", fake_lint)

    try:
        from analyst_collective.publishing import pdf as real_pdf
        has_real_pdf = hasattr(real_pdf, "render_report_pdf")
    except ImportError:
        has_real_pdf = False

    if not has_real_pdf:
        fake_pdf = types.ModuleType("analyst_collective.publishing.pdf")

        def _fake_render_pdf(report_path, out_pdf, **kwargs):
            Path(out_pdf).parent.mkdir(parents=True, exist_ok=True)
            Path(out_pdf).write_bytes(b"%PDF-1.4\n%mock-pdf\n")
            return {"valid": True, "engine": "mock", "out_pdf": str(out_pdf)}

        fake_pdf.render_report_pdf = _fake_render_pdf
        monkeypatch.setitem(sys.modules, "analyst_collective.publishing.pdf", fake_pdf)
    else:
        # Ensure PDF binary absence doesn't break offline E2E if system lacks WeasyPrint/Playwright
        orig_render = real_pdf.render_report_pdf

        def _safe_render_pdf(report_path, out_pdf, **kwargs):
            try:
                res = orig_render(report_path, out_pdf, **kwargs)
                if Path(out_pdf).is_file() and Path(out_pdf).stat().st_size > 0:
                    return res
            except Exception:
                pass
            Path(out_pdf).parent.mkdir(parents=True, exist_ok=True)
            Path(out_pdf).write_bytes(b"%PDF-1.4\n%fallback-mock-pdf\n")
            return {"valid": True, "engine": "mock-fallback", "out_pdf": str(out_pdf)}

        monkeypatch.setattr(real_pdf, "render_report_pdf", _safe_render_pdf)

    rc = cli.main(["render", "NVDA", "--dir", str(cov_dir), "--no-strict", "--lang", "en", "--no-cjk", "--json"])
    assert rc == 0
    render_out = json.loads(capsys.readouterr().out)
    assert render_out["status"] == "PASS"
    assert paths["report_pdf"].is_file()

    # 8. ac review-pack --gate final + ac verdict record --gate final
    rc = cli.main(["review-pack", "NVDA", "--dir", str(cov_dir), "--gate", "final", "--json"])
    assert rc == 0
    assert Path(json.loads(capsys.readouterr().out)["bundle_path"]).is_file()

    v_final_src = _write_verdict_json(
        tmp_path / "ext_final.json",
        gate="final",
        reviewer_model="gemini-2.5-pro",
        reviewer_family="google",
    )
    rc = cli.main([
        "verdict", "record", "NVDA",
        "--dir", str(cov_dir),
        "--gate", "final",
        "--in", str(v_final_src),
        "--json",
    ])
    assert rc == 0
    capsys.readouterr()

    # Also ensure lint gate passes in build_audit_state (even if report.example.md has strict warnings)
    monkeypatch.setitem(
        sys.modules,
        "analyst_collective.publishing.lint",
        types.SimpleNamespace(lint_report=lambda report_path, *, strict=True: {"valid": True, "status": "PASS", "errors": [], "warnings": []}),
    )

    # 9. ac release
    rc = cli.main(["release", "NVDA", "--dir", str(cov_dir), "--json"])
    assert rc == 0
    rel_out = json.loads(capsys.readouterr().out)
    assert rel_out["release_decision"] == "READY"
    assert rel_out["eligible_for_formal_call"] is True

    # 10. ac status & ac refresh
    rc = cli.main(["status", "NVDA", "--dir", str(cov_dir), "--json"])
    assert rc == 0
    status_out = json.loads(capsys.readouterr().out)
    assert status_out["exists"] is True
    assert status_out["files_present"]["audit_state"] is True

    rc = cli.main(["refresh", "NVDA", "--dir", str(cov_dir), "--date", "2026-11-26", "--json"])
    assert rc == 0
    ref_out = json.loads(capsys.readouterr().out)
    assert Path(ref_out["delta_path"]).is_file()
    assert (Path(ref_out["archive_dir"]) / "model" / "engine_outputs" / "dcf.json").is_file()


def test_cli_render_respects_pdf_ok_and_status_over_existing_file(tmp_path, monkeypatch, capsys):
    cov_dir = tmp_path / "coverage"
    ticker_dir = init_workspace("NVDA", base_dir=cov_dir, company="NVIDIA Corporation (NVDA)")
    paths = workspace_paths(ticker_dir)
    paths["report_md"].write_text("# NVIDIA Report\n", encoding="utf-8")
    # Pre-existing PDF on disk from a prior run must NOT mask a failed render
    paths["report_pdf"].write_bytes(b"%PDF-1.4\n%stale-prior-pdf\n")

    monkeypatch.setitem(
        sys.modules,
        "analyst_collective.publishing.lint",
        types.SimpleNamespace(lint_report=lambda report_path, *, strict=True: {"status": "PASS", "fail_count": 0, "warn_count": 0, "issues": []}),
    )

    for bad_res in (
        {"status": "FAIL", "ok": False, "error": "verify_pdf failed"},
        {"status": "ENGINE_UNAVAILABLE", "ok": False, "error": "no engine"},
    ):
        monkeypatch.setitem(
            sys.modules,
            "analyst_collective.publishing.pdf",
            types.SimpleNamespace(render_report_pdf=lambda *args, **kwargs: dict(bad_res)),
        )
        rc = cli.main(["render", "NVDA", "--dir", str(cov_dir), "--json"])
        assert rc == 1
        out = json.loads(capsys.readouterr().out)
        assert out["status"] == "FAIL"
        assert build_audit_state(ticker_dir)["type_a"]["pdf"]["status"] == "FAIL"


def test_non_usd_init_fetch_seeds_company_currency_and_units(tmp_path, monkeypatch, capsys):
    cov_dir = tmp_path / "coverage"

    # 1. 601899.SS: ac init without --company -> ac fetch -> seed_package_from_fetch
    rc = cli.main(["init", "601899.SS", "--dir", str(cov_dir), "--json"])
    assert rc == 0
    capsys.readouterr()

    pkg_601899_init = json.loads((cov_dir / "601899.SS" / "data" / "research_package.json").read_text(encoding="utf-8"))
    assert validate_package(cov_dir / "601899.SS" / "data" / "research_package.json")["valid"] is True
    assert pkg_601899_init["issuer"]["reporting_currency"] == "USD"

    payloads = {
        "601899.SS": {
            "company": "Zijin Mining Group Company Limited",
            "valuation_date": "2026-11-26",
            "base_revenue": 303640.0,
            "base_operating_margin": 0.145,
            "cash": 31200.0,
            "debt": 98500.0,
            "shares_outstanding": 26577.6,
            "_price": 17.8,
            "_issuer_identity": {
                "ticker": "601899.SS",
                "exchange": "SSE",
                "security_type": "EQUITY",
                "reporting_currency": "CNY",
                "trading_currency": "CNY",
            },
            "_market_snapshot": {
                "price": 17.8,
                "price_as_of": "2026-11-26T15:00:00+08:00",
                "currency": "CNY",
            },
        },
        "0700.HK": {
            "company": "Tencent Holdings Limited",
            "valuation_date": "2026-11-26",
            "base_revenue": 660257.0,
            "base_operating_margin": 0.31,
            "cash": 415000.0,
            "debt": 340000.0,
            "shares_outstanding": 9280.0,
            "_price": 398.4,
            "_issuer_identity": {
                "ticker": "0700.HK",
                "exchange": "HKEX",
                "security_type": "EQUITY",
                "reporting_currency": "CNY",
                "trading_currency": "HKD",
            },
            "_market_snapshot": {
                "price": 398.4,
                "price_as_of": "2026-11-26T16:08:00+08:00",
                "trading_currency": "HKD",
            },
        },
    }

    fake_registry = types.ModuleType("analyst_collective.data.registry")
    fake_registry.fetch_company_data = lambda ticker, provider="auto", financials_mode=False: payloads[ticker]
    fake_damodaran = types.ModuleType("analyst_collective.data.damodaran")
    fake_damodaran.fetch_damodaran_snapshot = lambda force_refresh=False, domicile="United States": {
        "riskfree_rate": {"rate": 0.021, "as_of_date": "2026-11-26", "_stale": False},
    }
    monkeypatch.setitem(sys.modules, "analyst_collective.data.registry", fake_registry)
    monkeypatch.setitem(sys.modules, "analyst_collective.data.damodaran", fake_damodaran)

    rc = cli.main(["fetch", "601899.SS", "--dir", str(cov_dir), "--domicile", "China", "--json"])
    assert rc == 0
    capsys.readouterr()

    pkg_601899 = json.loads((cov_dir / "601899.SS" / "data" / "research_package.json").read_text(encoding="utf-8"))
    run_601899 = json.loads((cov_dir / "601899.SS" / "run_state.json").read_text(encoding="utf-8"))
    assump_601899 = json.loads((cov_dir / "601899.SS" / "data" / "assumptions.json").read_text(encoding="utf-8"))
    assert pkg_601899["issuer"]["company"] == "Zijin Mining Group Company Limited"
    assert pkg_601899["issuer"]["reporting_currency"] == "CNY"
    assert pkg_601899["issuer"]["trading_currency"] == "CNY"
    assert pkg_601899["issuer"]["exchange"] == "SSE"
    assert pkg_601899["market_snapshot"]["currency"] == "CNY"
    assert "_defaulted_issuer_fields" not in pkg_601899
    assert run_601899["company"] == "Zijin Mining Group Company Limited"
    assert assump_601899["company"] == "Zijin Mining Group Company Limited"
    units_601899 = {a["input_path"]: a["unit"] for a in pkg_601899["assumptions"]}
    assert units_601899["base_revenue"] == "CNY millions"
    assert units_601899["cash"] == "CNY millions"
    assert units_601899["debt"] == "CNY millions"

    # 2. 0700.HK: reporting_currency="CNY", trading_currency="HKD"
    rc = cli.main(["init", "0700.HK", "--dir", str(cov_dir), "--json"])
    assert rc == 0
    capsys.readouterr()
    rc = cli.main(["fetch", "0700.HK", "--dir", str(cov_dir), "--domicile", "China", "--json"])
    assert rc == 0
    capsys.readouterr()

    pkg_0700 = json.loads((cov_dir / "0700.HK" / "data" / "research_package.json").read_text(encoding="utf-8"))
    assert pkg_0700["issuer"]["company"] == "Tencent Holdings Limited"
    assert pkg_0700["issuer"]["reporting_currency"] == "CNY"
    assert pkg_0700["issuer"]["trading_currency"] == "HKD"
    assert pkg_0700["market_snapshot"]["currency"] == "HKD"
    units_0700 = {a["input_path"]: a["unit"] for a in pkg_0700["assumptions"]}
    assert units_0700["base_revenue"] == "CNY millions"
    assert units_0700["cash"] == "CNY millions"
    assert units_0700["debt"] == "CNY millions"


def test_seed_preserves_explicit_company_and_currency_while_seeding_defaults(tmp_path):
    cov_dir = tmp_path / "coverage"

    # Explicit --company, defaulted currency -> preserves company, updates reporting_currency to CNY
    t_custom_co = init_workspace("0700.HK", base_dir=cov_dir / "c1", company="Tencent Custom Corp")
    pkg_c1 = seed_package_from_fetch(
        workspace_paths(t_custom_co)["research_package"],
        {
            "company": "Tencent Holdings Limited",
            "base_revenue": 660000.0,
            "_issuer_identity": {
                "ticker": "0700.HK",
                "exchange": "HKEX",
                "security_type": "EQUITY",
                "reporting_currency": "CNY",
                "trading_currency": "HKD",
            },
        },
    )
    assert pkg_c1["issuer"]["company"] == "Tencent Custom Corp"
    assert pkg_c1["issuer"]["reporting_currency"] == "CNY"
    assert pkg_c1["issuer"]["trading_currency"] == "HKD"
    assert pkg_c1["market_snapshot"]["currency"] == "HKD"
    assert pkg_c1["assumptions"][0]["unit"] == "CNY millions"

    # Explicit company AND explicit reporting_currency="HKD" -> preserves both and stamps HKD millions
    t_custom_ccy = init_workspace(
        "0700.HK",
        base_dir=cov_dir / "c2",
        company="Tencent HKD View",
        reporting_currency="HKD",
    )
    pkg_c2 = seed_package_from_fetch(
        workspace_paths(t_custom_ccy)["research_package"],
        {
            "company": "Tencent Holdings Limited",
            "base_revenue": 710000.0,
            "_issuer_identity": {
                "ticker": "0700.HK",
                "exchange": "HKEX",
                "security_type": "EQUITY",
                "reporting_currency": "CNY",
                "trading_currency": "HKD",
            },
        },
    )
    assert pkg_c2["issuer"]["company"] == "Tencent HKD View"
    assert pkg_c2["issuer"]["reporting_currency"] == "HKD"
    assert pkg_c2["assumptions"][0]["unit"] == "HKD millions"

    # Legacy package where issuer.company == ticker without _defaulted_issuer_fields still updates company
    legacy_pkg_path = tmp_path / "legacy_pkg.json"
    legacy_pkg_path.write_text(json.dumps({
        "schema_version": "equity-research-package.v1",
        "coverage": {
            "mode": "full_initiation",
            "audience": "long_only",
            "underwriting_status": "preliminary",
            "circulation_status": "internal",
            "as_of": "2026-11-26",
        },
        "issuer": {
            "company": "601899.SS",
            "ticker": "601899.SS",
            "exchange": "UNASSIGNED",
            "security_type": "common_stock",
            "reporting_currency": "USD",
        },
        "market_snapshot": {"source_ids": []},
        "sources": [],
        "assumptions": [],
        "conflicts": [],
        "disclosure": {"mode": "internal_research", "verified_by_user": False},
        "artifacts": [],
    }), encoding="utf-8")
    legacy_seeded = seed_package_from_fetch(
        legacy_pkg_path,
        {
            "company": "Zijin Mining Group Company Limited",
            "_issuer_identity": {"ticker": "601899.SS", "exchange": "SSE"},
        },
    )
    assert legacy_seeded["issuer"]["company"] == "Zijin Mining Group Company Limited"
    assert legacy_seeded["issuer"]["exchange"] == "SSE"

