"""Regression tests for the executable research and release contracts."""

from __future__ import annotations

import hashlib
import importlib
import json
import re
import subprocess
import sys
from pathlib import Path

import jsonschema
import pytest

from analyst_collective.charts import manifest as build_manifest
from analyst_collective.contracts import release as release_decision
from analyst_collective.contracts import research_package as vrp
from analyst_collective.data import edgar as edgar_mod
from analyst_collective.data import provider as provider_mod
from analyst_collective.data import registry as data_registry
from analyst_collective.data import yfinance_adapter as yf_mod
from analyst_collective.engine import inputs as valuation_inputs
from analyst_collective.engine import monte_carlo
from analyst_collective.publishing import pdf as render_pdf

report_lint = importlib.import_module("analyst_collective.publishing.lint")

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "templates"


def _source(tier: str = "T0") -> dict:
    return {
        "source_id": "SRC-001",
        "source_type": "exchange_filing",
        "reliability_tier": tier,
        "title": "Annual report",
        "publisher": "Example Co",
        "locator": "https://example.test/filing",
        "as_of": "2025-12-31",
        "retrieved_at": "2026-07-20T10:00:00+08:00",
        "freshness_status": "current",
    }


def _package(underwriting: str = "preliminary", circulation: str = "internal") -> dict:
    return {
        "schema_version": "equity-research-package.v1",
        "coverage": {
            "mode": "full_initiation",
            "audience": "long_only",
            "underwriting_status": underwriting,
            "circulation_status": circulation,
            "as_of": "2026-07-20",
        },
        "issuer": {
            "company": "Example Co",
            "ticker": "EXM",
            "exchange": "NYSE",
            "security_type": "common_stock",
            "reporting_currency": "USD",
        },
        "market_snapshot": {
            "price": 10.0,
            "price_as_of": "2026-07-20T16:00:00-04:00",
            "currency": "USD",
            "diluted_shares": 100.0,
            "shares_as_of": "2026-06-30",
            "cash": 50.0,
            "debt": 20.0,
            "balance_sheet_as_of": "2026-06-30",
            "source_ids": ["SRC-001"],
        },
        "sources": [_source()],
        "assumptions": [{
            "input_path": "base_revenue",
            "value": 1000.0,
            "unit": "USD millions",
            "as_of": "2025-12-31",
            "evidence_label": "reported",
            "source_ids": ["SRC-001"],
            "basis": "audited revenue",
            "transformation": "none",
        }],
        "conflicts": [],
        "disclosure": {"mode": "internal_research", "verified_by_user": False},
    }


def _audit_state(underwriting: str = "target_ready", circulation: str = "internal") -> dict:
    return {
        "schema_version": "equity-audit-state.v1",
        "underwriting_status": underwriting,
        "circulation_status": circulation,
        "disclosure_mode": (
            "verified_external_circulation" if circulation == "external"
            else "internal_research"
        ),
        "disclosure_verified_by_user": circulation == "external",
        "type_a": {
            gate: "PASS" for gate in (
                "assumptions", "research_package", "valuation", "lint",
                "charts", "pdf", "artifacts",
            )
        },
        "type_b": {
            "review_status": "PASS",
            "reviewer_family": "human-independent-reviewer",
            "dimensions": 8,
            "critical_count": 0,
            "high_count": 0,
        },
        "blockers": [],
    }


def test_build_assumptions_documented_json_matches_engine_contract():
    example_raw = json.loads((TEMPLATES / "assumptions.example.json").read_text(encoding="utf-8"))
    assert valuation_inputs.validate_data(example_raw)["valid"]

    skill_path = ROOT / "skills" / "build-assumptions" / "SKILL.md"
    if skill_path.exists():
        text = skill_path.read_text(encoding="utf-8")
        for block in re.findall(r"```json\s*(\{.*?\})\s*```", text, re.DOTALL):
            parsed = json.loads(block)
            if "base_revenue" in parsed:
                result = valuation_inputs.validate_data(parsed)
                assert result["valid"], result["errors"]


def test_subskill_names_are_codex_hyphen_case():
    for skill_file in sorted((ROOT / "skills").glob("*/SKILL.md")):
        text = skill_file.read_text(encoding="utf-8")
        match = re.search(r"(?m)^name:\s*([^\s]+)\s*$", text)
        assert match, f"missing name in {skill_file}"
        assert re.fullmatch(r"[a-z0-9-]+", match.group(1)), f"invalid Codex skill name in {skill_file}"


def test_legacy_assumption_aliases_fail_with_replacement():
    result = valuation_inputs.validate_data({"current_revenue": 100})
    assert not result["valid"]
    assert any(issue["code"] == "LEGACY_FIELD" and "base_revenue" in issue["message"] for issue in result["errors"])


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("sales_to_capital", 0),
        ("revenue_growth", [0.1]),
        ("revenue_growth", "not-an-array"),
        ("company", 123),
        ("valuation_date", 20250101),
    ],
)
def test_assumption_validator_rejects_inputs_the_live_engine_cannot_run(field, value):
    raw = json.loads((TEMPLATES / "assumptions.example.json").read_text(encoding="utf-8"))
    raw[field] = value
    result = valuation_inputs.validate_data(raw)
    assert not result["valid"], result


def test_assumption_validator_executes_segment_length_invariant():
    raw = json.loads((TEMPLATES / "assumptions.example.json").read_text(encoding="utf-8"))
    raw["segments"] = [{"name": "Core", "base_revenue": 100, "revenue_path": [110]}]
    result = valuation_inputs.validate_data(raw)
    assert not result["valid"]
    assert any(issue["code"] == "ENGINE_REJECTED" for issue in result["errors"])


def test_dcf_json_stdout_is_parseable_and_only_json():
    proc = subprocess.run(
        [sys.executable, "-m", "analyst_collective.engine.dcf", str(TEMPLATES / "assumptions.example.json"), "--json"],
        check=True,
        capture_output=True,
        text=True,
    )
    payload = json.loads(proc.stdout)
    assert payload["company"].startswith("NVIDIA")
    assert payload["value_per_share"] > 0
    assert "Intrinsic valuation:" not in proc.stdout


def test_monte_carlo_json_records_seed_distributions_and_skips():
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "analyst_collective.engine.monte_carlo",
            str(TEMPLATES / "assumptions.example.json"),
            "--trials", "50",
            "--seed", "7",
            "--json",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    simulation = json.loads(proc.stdout)["simulation"]
    assert simulation["seed"] == 7
    assert simulation["trials_requested"] == 50
    assert simulation["trials_accepted"] + simulation["trials_skipped"] == 50
    assert set(simulation["distributions"]) >= {"terminal_revenue", "terminal_growth"}


def test_monte_carlo_zero_growth_and_margin_do_not_use_nvda_defaults():
    raw = json.loads((TEMPLATES / "assumptions.example.json").read_text(encoding="utf-8"))
    raw["terminal_growth"] = 0.0
    raw["target_operating_margin"] = 0.0
    base = valuation_inputs.inputs_from_dict(raw)
    _, _, metadata = monte_carlo.simulate(base, trials=5, seed=1, return_metadata=True)
    assert metadata["distributions"]["terminal_growth"] is None
    assert metadata["distributions"]["target_operating_margin"][2] == 0.0


def test_segmented_monte_carlo_terminal_revenue_draw_changes_value():
    raw = json.loads((TEMPLATES / "assumptions.example.json").read_text(encoding="utf-8"))
    raw["segments"] = [{
        "name": "Core",
        "base_revenue": raw["base_revenue"],
        "revenue_path": [raw["base_revenue"] * (1.1 ** year) for year in range(1, 11)],
    }]
    base = valuation_inputs.inputs_from_dict(raw)
    fixed = {
        "target_operating_margin": ("triangular", 0.4, 0.4, 0.4),
        "sales_to_capital": ("triangular", 1.15, 1.15, 1.15),
        "cost_of_capital_initial": ("triangular", 0.1221, 0.1221, 0.1221),
        "terminal_growth": None,
    }
    low, _, low_meta = monte_carlo.simulate(
        base, trials=2, seed=1,
        distributions={**fixed, "terminal_revenue": ("triangular", 80_000, 80_000, 80_000)},
        return_metadata=True,
    )
    high, _, _ = monte_carlo.simulate(
        base, trials=2, seed=1,
        distributions={**fixed, "terminal_revenue": ("triangular", 300_000, 300_000, 300_000)},
        return_metadata=True,
    )
    assert max(low) < min(high)
    assert low_meta["segmented_base_collapsed_to_aggregate"] is True


def test_dcf_json_uses_null_not_nan_for_undefined_terminal_share(tmp_path: Path):
    raw = json.loads((TEMPLATES / "assumptions.example.json").read_text(encoding="utf-8"))
    raw.update({
        "revenue_growth": [0.0] * 10,
        "base_operating_margin": 0.0,
        "target_operating_margin": 0.0,
        "terminal_growth": 0.0,
        "cash": 100.0,
        "debt": 0.0,
    })
    path = tmp_path / "zero-operating.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "analyst_collective.engine.dcf", str(path), "--json"],
        check=True, capture_output=True, text=True,
    )
    assert "NaN" not in proc.stdout
    assert json.loads(proc.stdout)["terminal_pct_of_value"] is None


def test_consensus_does_not_synthesize_revenue_or_second_year_eps():
    class EmptyTicker:
        revenue_estimates = None
        earnings_estimates = None

    info = {
        "totalRevenue": 100_000_000,
        "revenueGrowth": 0.20,
        "forwardEps": 2.0,
        "longTermGrowth": 0.15,
    }
    assert yf_mod._extract_revenue_estimates(EmptyTicker(), info) == []
    assert yf_mod._extract_eps_estimates(EmptyTicker(), info) == [2.0]


def test_consensus_filters_quarterly_rows_and_reports_extractor_failures():
    class Frame:
        def iterrows(self):
            return iter([
                ("0q", {"avg": 25_000_000}),
                ("+1q", {"avg": 30_000_000}),
                ("0y", {"avg": 100_000_000}),
                ("+1y", {"avg": 120_000_000}),
            ])

    class Ticker:
        revenue_estimates = Frame()

        @property
        def earnings_estimates(self):
            raise RuntimeError("provider changed schema")

    diagnostics: list[str] = []
    values, periods = yf_mod._extract_revenue_estimates(
        Ticker(), {}, with_periods=True, diagnostics=diagnostics,
    )
    yf_mod._extract_eps_estimates(
        Ticker(), {}, with_periods=True, diagnostics=diagnostics,
    )
    assert periods == ["0y", "+1y"]
    assert values == [100.0, 120.0]
    assert any("provider changed schema" in item for item in diagnostics)


def test_consensus_old_dict_periods_use_semantic_forecast_order():
    class Ticker:
        revenue_estimates = {"+1y": 120_000_000, "0y": 100_000_000, "-1y": 90_000_000}
        earnings_estimates = {"+1y": 2.4, "0y": 2.0, "-1y": 1.8}

    revenue, revenue_periods = yf_mod._extract_revenue_estimates(
        Ticker(), {}, with_periods=True,
    )
    eps, eps_periods = yf_mod._extract_eps_estimates(
        Ticker(), {}, with_periods=True,
    )
    assert revenue_periods == ["0y", "+1y"]
    assert revenue == [100.0, 120.0]
    assert eps_periods == ["0y", "+1y"]
    assert eps == [2.0, 2.4]


def test_financial_fetch_auto_is_filing_first_and_records_attempts(monkeypatch):
    calls: list[str] = []

    def fake_edgar(ticker, skeleton, financials_mode=False):
        calls.append("edgar")
        skeleton["company"] = "Official Example"
        return True, "edgar"

    def fake_yf(ticker, skeleton, financials_mode=False):
        calls.append("yfinance")
        return True, "yfinance"

    monkeypatch.setattr(edgar_mod, "try_edgar", fake_edgar)
    monkeypatch.setattr(yf_mod, "try_yfinance", fake_yf)
    monkeypatch.setattr(yf_mod, "fetch_consensus", lambda _t: None)
    skeleton = data_registry.fetch_company_data("EXM", provider="auto")
    assert calls == ["edgar", "yfinance"]
    assert skeleton["_fetch"]["providers_used"] == ["edgar", "yfinance"]
    assert skeleton["_fetch"]["status"] == "partial"


def test_financial_fetch_distinguishes_offline_and_unavailable(monkeypatch):
    monkeypatch.setattr(edgar_mod, "try_edgar", lambda *args, **kwargs: (False, "down"))
    monkeypatch.setattr(yf_mod, "try_yfinance", lambda *args, **kwargs: (False, "down"))
    monkeypatch.setattr(yf_mod, "fetch_consensus", lambda _t: None)
    assert data_registry.fetch_company_data("EXM", provider="auto")["_fetch"]["status"] == "unavailable"
    assert data_registry.fetch_company_data("EXM", provider="offline")["_fetch"]["status"] == "offline"


def test_financial_fetch_discards_partial_mutation_from_failed_provider(monkeypatch):
    def bad_edgar(ticker, skeleton, financials_mode=False):
        skeleton["company"] = "CONTAMINATED"
        skeleton["cash"] = 999
        return False, "edgar error: interrupted"

    def good_yfinance(ticker, skeleton, financials_mode=False):
        assert skeleton.get("company") is None
        assert skeleton.get("cash") is None
        skeleton["company"] = "Clean Example"
        return True, "yfinance"

    monkeypatch.setattr(edgar_mod, "try_edgar", bad_edgar)
    monkeypatch.setattr(yf_mod, "try_yfinance", good_yfinance)
    monkeypatch.setattr(yf_mod, "fetch_consensus", lambda _t: None)
    result = data_registry.fetch_company_data("EXM", provider="auto")
    assert result["company"] == "Clean Example"
    assert result["cash"] is None


def test_financial_source_freshness_is_age_aware_and_undated_shares_stay_stale(monkeypatch):
    skeleton: dict = {}
    provider_mod.stamp_provenance(
        skeleton,
        "base_revenue",
        source_type="regulatory_filing",
        tier="T0",
        locator="old filing",
        as_of="2000-12-31",
        period="FY",
        unit="USD millions",
    )
    assert skeleton["_provenance"]["base_revenue"]["freshness_status"] == "stale"

    class Ticker:
        info = {
            "longName": "Example Co",
            "sharesOutstanding": 100_000_000,
            "regularMarketTime": 1_786_000_000,
            "currency": "USD",
        }

    fake_yfinance = type("FakeYFinance", (), {"Ticker": staticmethod(lambda _ticker: Ticker())})
    monkeypatch.setitem(sys.modules, "yfinance", fake_yfinance)
    provider_skeleton = provider_mod.fcff_skeleton_template()
    ok, _ = yf_mod.try_yfinance("EXM", provider_skeleton, False)
    assert ok
    shares = provider_skeleton["_provenance"]["shares_outstanding"]
    assert shares["as_of"] is None
    assert shares["freshness_status"] == "stale"


def test_edgar_fact_never_relabels_non_usd_currency_as_usd():
    facts = {"Revenues": {"units": {"EUR": [{"val": 100, "end": "2025-12-31"}]}}}
    assert edgar_mod._edgar_latest_fact(facts, ("Revenues",)) == (None, None)


def test_edgar_fact_selection_preserves_latest_period_semantics():
    facts = {
        "Revenues": {"units": {"USD": [{"val": 90, "form": "10-K", "fp": "FY", "end": "2024-12-31", "filed": "2025-02-01"}]}},
        "RevenueFromContractWithCustomerExcludingAssessedTax": {
            "units": {"USD": [{"val": 100, "form": "10-K", "fp": "FY", "end": "2025-12-31", "filed": "2026-02-01"}]}
        },
    }
    value, fact = edgar_mod._edgar_latest_fact(
        facts, ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax")
    )
    assert value == 100 and fact["concept"].startswith("RevenueFromContract")

    point = {"Cash": {"units": {"USD": [
        {"val": 10, "form": "10-K", "fp": "FY", "end": "2025-12-31", "filed": "2026-02-01"},
        {"val": 12, "form": "10-Q", "fp": "Q1", "end": "2026-03-31", "filed": "2026-05-01"},
    ]}}}
    assert edgar_mod._edgar_latest_fact(point, ("Cash",), annual_preferred=False)[0] == 12


def test_manifest_requires_identity_and_uses_flat_executable_contract(tmp_path: Path):
    engine = tmp_path / "dcf_result.json"
    engine.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="valuation_date"):
        build_manifest.assemble_manifest({"dcf_result": str(engine)}, {"ticker": "EXM", "company": "Example"})

    manifest = build_manifest.assemble_manifest(
        {"dcf_result": str(engine)},
        {"ticker": "EXM", "company": "Example", "valuation_date": "2026-07-20"},
    )
    assert manifest["output_dir"] == "figs"
    assert manifest["charts"] == manifest["chart_requests"]
    terminal = next(item for item in manifest["charts"] if item["kind"] == "terminal")
    assert terminal["in"] == engine.as_posix()


def test_manifest_discovery_ignores_malformed_filename_match(tmp_path: Path):
    (tmp_path / "dcf_result.json").write_text("not-json", encoding="utf-8")
    (tmp_path / "dcf_wrong_schema.json").write_text("{}", encoding="utf-8")
    outputs, _ = build_manifest.discover_engine_outputs(str(tmp_path))
    assert "dcf_result" not in outputs


def test_explicit_missing_or_empty_chart_index_is_not_vacuous_pass(tmp_path: Path):
    missing = render_pdf.load_chart_index(str(tmp_path / "missing.json"))
    assert missing["valid"] is False
    empty_path = tmp_path / "empty-index.json"
    empty_path.write_text('{"ticker":"EXM","required":[],"optional":[]}', encoding="utf-8")
    empty = render_pdf.load_chart_index(str(empty_path))
    assert empty["valid"] is True
    assert not empty["required"] and not empty["optional"]


def test_preliminary_package_can_warn_without_inventing_snapshot():
    package = _package()
    package["market_snapshot"] = {}
    result = vrp.validate_data(package)
    assert result["valid"]
    assert result["status"] == "PRELIMINARY"
    assert any(issue["code"] == "MISSING_MARKET_SNAPSHOT" for issue in result["warnings"])


def test_formal_target_blocks_missing_snapshot_and_open_conflict():
    package = _package("target_ready")
    package["market_snapshot"].pop("diluted_shares")
    package["conflicts"] = [{
        "conflict_id": "CON-1",
        "input_path": "shares_outstanding",
        "source_ids": ["SRC-001", "SRC-002"],
        "severity": "high",
        "status": "open",
        "resolution_basis": "",
    }]
    result = vrp.validate_data(package)
    codes = {issue["code"] for issue in result["errors"]}
    assert {"MISSING_MARKET_SNAPSHOT", "OPEN_MATERIAL_CONFLICT", "DANGLING_SOURCE_ID"} <= codes


def test_research_package_rejects_invalid_market_conflict_and_issuer_types():
    package = _package()
    package["issuer"]["ticker"] = 123
    package["market_snapshot"]["diluted_shares"] = "unknown"
    package["conflicts"] = [{
        "conflict_id": "CON-1",
        "input_path": "base_revenue",
        "source_ids": ["SRC-001"],
        "severity": "CRITICAL",
        "status": "OPEN",
        "resolution_basis": "",
    }]
    result = vrp.validate_data(package)
    assert any(item["code"] == "SCHEMA_INVALID" for item in result["errors"])


def test_research_package_invalid_container_types_are_reported_without_crashing():
    package = _package()
    package["sources"][0]["source_id"] = {"bad": "id"}
    package["market_snapshot"]["source_ids"] = [{"bad": "ref"}]
    package["assumptions"][0]["input_path"] = ["base_revenue"]
    package["assumptions"][0]["source_ids"] = [{"bad": "ref"}]
    package["conflicts"] = [{
        "conflict_id": {"bad": "id"},
        "input_path": "base_revenue",
        "source_ids": [{"bad": "ref"}, "SRC-001"],
        "severity": "high",
        "status": "resolved",
        "resolution_basis": "filing controls",
    }]
    result = vrp.validate_data(package)
    assert result["status"] == "BLOCKED"
    assert any(item["code"] == "SCHEMA_INVALID" for item in result["errors"])


def test_research_package_compares_registered_values_to_model(tmp_path: Path):
    package = _package("target_ready")
    model = {
        "company": "Example Co",
        "valuation_date": "2026-07-20",
        "base_revenue": 2000.0,
        "shares_outstanding": 100.0,
        "cash": 50.0,
        "debt": 20.0,
    }
    prototype = package["assumptions"][0]
    package["assumptions"] = [
        {
            **prototype,
            "input_path": key,
            "value": (1000.0 if key == "base_revenue" else value),
        }
        for key, value in model.items()
        if key not in {"company", "valuation_date"}
    ]
    model_path = tmp_path / "model.json"
    model_path.write_text(json.dumps(model), encoding="utf-8")
    result = vrp.validate_data(package, assumptions_path=model_path)
    assert any(item["code"] == "ASSUMPTION_VALUE_MISMATCH" for item in result["errors"])


def test_formal_research_package_requires_model_crosscheck():
    result = vrp.validate_data(_package("target_ready"))
    assert any(item["code"] == "MISSING_ASSUMPTIONS_CROSSCHECK" for item in result["errors"])


def test_derived_proxy_cannot_be_labelled_consensus():
    package = _package("target_ready")
    package["sources"] = [_source("T4")]
    package["assumptions"][0]["evidence_label"] = "provider_consensus"
    result = vrp.validate_data(package)
    assert any(issue["code"] == "MISLABELED_CONSENSUS" for issue in result["errors"])


def test_external_disclosure_requires_user_verified_context():
    package = _package("target_ready", "external")
    result = vrp.validate_data(package)
    assert any(issue["code"] == "UNVERIFIED_EXTERNAL_DISCLOSURE" for issue in result["errors"])


def test_external_disclosure_boolean_strings_and_placeholders_do_not_pass(tmp_path: Path):
    package = _package("target_ready", "external")
    package["disclosure"] = {
        "mode": "verified_external_circulation",
        "verified_by_user": True,
        "analyst_name": "TBD",
        "firm_name": "Example Research",
        "conflicts_verified": "no",
        "rating_distribution_verified": "false",
    }
    model_path = tmp_path / "model.json"
    model_path.write_text(json.dumps({
        "company": "Example Co",
        "valuation_date": "2026-07-20",
        "base_revenue": 1000.0,
    }), encoding="utf-8")
    result = vrp.validate_data(package, assumptions_path=model_path)
    assert any(issue["code"] == "UNVERIFIED_EXTERNAL_DISCLOSURE" for issue in result["errors"])


def test_artifact_hash_and_unknown_report_source_are_checked(tmp_path: Path):
    report = tmp_path / "report.md"
    report.write_text("Claim [SRC-999]", encoding="utf-8")
    package = _package()
    package["artifacts"] = [{
        "role": "report",
        "path": "report.md",
        "sha256": hashlib.sha256(report.read_bytes()).hexdigest(),
    }]
    result = vrp.validate_data(package, package_path=tmp_path / "package.json")
    assert any(issue["code"] == "REPORT_UNKNOWN_SOURCE_ID" for issue in result["errors"])


def test_artifact_path_cannot_escape_package_directory(tmp_path: Path):
    package_dir = tmp_path / "package"
    package_dir.mkdir()
    outside = tmp_path / "outside.md"
    outside.write_text("private", encoding="utf-8")
    package = _package()
    package["artifacts"] = [{
        "role": "report",
        "path": "../outside.md",
        "sha256": hashlib.sha256(outside.read_bytes()).hexdigest(),
    }]
    result = vrp.validate_data(package, package_path=package_dir / "research-package.json")
    assert any(issue["code"] == "ARTIFACT_PATH_ESCAPE" for issue in result["errors"])


def test_internal_lint_does_not_require_regulatory_certification():
    report = """
underwriting_status: preliminary
disclosure_mode: internal_research
# Example Co research
Current price: USD 10. Preliminary research; no rating and no price target.
This internal research is educational and not investment advice. Data as of 2026-07-20.
## Risk Factors
- Demand may weaken.
- Costs may rise.
- Dilution may increase.
## Price Target Methodology
No formal target while evidence is incomplete; DCF and reverse DCF will be triangulated.
Sources: [SRC-001]
"""
    rules = {finding.rule for finding in report_lint.lint(report)}
    assert "disclosure-missing-certification" not in rules
    assert "disclosure-missing-rating-distribution" not in rules
    assert "disclosure-missing-conflicts" not in rules


def test_sources_heading_without_stable_ids_does_not_satisfy_ledger_gate():
    report = """
underwriting_status: preliminary
disclosure_mode: internal_research
Current price: USD 10. Preliminary; no rating and no price target.
Educational internal research, not investment advice. Data as of 2026-07-20.
Sources:
"""
    findings = report_lint.lint(report)
    ledger = [item for item in findings if item.rule == "missing-numbers-ledger"]
    assert ledger and "no stable SRC-* IDs" in ledger[0].excerpt


def test_unverified_lint_blocks_certification_claim():
    report = """
underwriting_status: target_ready
disclosure_mode: publication_style_unverified
I, Example Analyst, certify that all views reflect my personal views and no part
of my compensation was related to the recommendation.
"""
    assert any(f.rule == "unverified-certification-claim" and f.severity == "FAIL" for f in report_lint.lint(report))


def test_preliminary_lint_blocks_embedded_formal_rating_target_and_table_cells():
    report = """
underwriting_status: preliminary
disclosure_mode: internal_research
Preliminary research. No formal rating and no formal price target.
| Rating | BUY |
| Price Target | $50 |
Educational internal research, not investment advice.
Sources: [SRC-001]
"""
    rules = {finding.rule for finding in report_lint.lint(report)}
    assert {"preliminary-formal-rating", "preliminary-formal-target", "missing-current-price"} <= rules


def test_preliminary_lint_blocks_prose_rating_even_with_no_rating_disclaimer():
    report = """
underwriting_status: preliminary
disclosure_mode: internal_research
Preliminary research. No formal rating and no formal price target.
Current price: USD 10. We rate the shares BUY.
Educational internal research, not investment advice.
Sources: [SRC-001]
"""
    assert any(
        finding.rule == "preliminary-formal-rating" and finding.severity == "FAIL"
        for finding in report_lint.lint(report)
    )


def test_unverified_lint_blocks_negative_conflict_attestation():
    report = """
underwriting_status: target_ready
disclosure_mode: publication_style_unverified
Not cleared for external circulation. The analyst has no conflicts of interest.
"""
    assert any(f.rule == "unverified-certification-claim" for f in report_lint.lint(report))


def test_financials_lint_uses_financial_lenses_not_dcf_diagnostics():
    report = """
coverage_mode: full_initiation
valuation_archetype: financials
underwriting_status: target_ready
disclosure_mode: internal_research
Rating: HOLD. Current price: USD 10. Intrinsic value per share: USD 11.
Residual income / excess-return (RIM), dividend discount model (DDM), and P/B
comparable-bank valuation all support the range. Margin of safety is 20%.
Data as of 2026-07-20. Educational internal research, not investment advice.
Sources: [SRC-001]
"""
    rules = {finding.rule for finding in report_lint.lint(report)}
    assert "multi-lens-incomplete" not in rules
    assert "missing-terminal-pct" not in rules
    assert "missing-price-percentile" not in rules


def test_chart_reference_fails_when_figs_directory_is_absent(tmp_path: Path):
    report_path = tmp_path / "report.md"
    report_path.write_text("![](figs/EXM_terminal)", encoding="utf-8")
    findings = report_lint.rule_chart_coverage(report_path.read_text(), str(report_path))
    assert any(f.rule == "broken-chart-ref" and f.severity == "FAIL" for f in findings)


def test_release_decision_never_waives_type_a_failure():
    state = _audit_state()
    state["type_a"]["lint"] = "FAIL"
    result = release_decision.decide(state)
    assert result["release_decision"] == "BLOCKED"
    assert not result["eligible_for_formal_call"]


def test_release_decision_preliminary_is_draft_only():
    result = release_decision.decide(_audit_state("preliminary"))
    assert result["release_decision"] == "DRAFT_ONLY"
    assert not result["eligible_for_formal_call"]


def test_release_decision_blocks_type_b_failure_even_for_internal_work():
    state = _audit_state()
    state["type_b"]["review_status"] = "FAIL"
    result = release_decision.decide(state)
    assert result["release_decision"] == "BLOCKED"


def test_release_decision_rejects_arbitrary_or_missing_type_a_gates():
    state = _audit_state()
    state["type_a"] = {"anything": "PASS"}
    result = release_decision.decide(state)
    assert result["release_decision"] == "BLOCKED"
    assert any("missing Type-A" in reason for reason in result["reasons"])


def test_documented_audit_state_example_is_executable_and_ready():
    schema = json.loads((TEMPLATES / "schemas" / "audit-state.schema.json").read_text(encoding="utf-8"))
    state = _audit_state()
    jsonschema.validate(instance=state, schema=schema)
    assert release_decision.decide(state)["release_decision"] == "READY"
