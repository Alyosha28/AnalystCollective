"""Tests for the migrated analyst_collective.engine package and runner."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from analyst_collective.engine import (
    breakeven,
    comps,
    credibility,
    cyclical,
    dcf,
    financials,
    industry_memory,
    inputs,
    load_inputs,
    monte_carlo,
    reverse_dcf,
    run_valuation_suite,
    sotp,
    strategic,
    stress,
    validate_assumptions,
)


ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "templates"


def _sample_cyclical_deck() -> dict:
    return {
        "company": "Sample Copper Co",
        "ticker": "SCC",
        "valuation_date": "2025-01-15",
        "commodity": {"name": "Copper", "price_unit": "USD/t", "volume_unit": "kt", "currency": "USD"},
        "cycle": {
            "current_phase": "mid_cycle",
            "current_price": 9000.0,
            "normalized_price": 8500.0,
            "trough_price": 6500.0,
            "peak_price": 11500.0,
            "price_shift_mode": "relative",
        },
        "revenue_model": {"type": "physical", "volume_multiplier": 1000.0},
        "forecast": [
            {"year": 1, "price": 8800.0, "volume": 500.0, "cash_cost": 4200.0, "fixed_cost_m": 200.0, "da_m": 400.0, "capex_m": 450.0},
            {"year": 2, "price": 8600.0, "volume": 520.0, "cash_cost": 4250.0, "fixed_cost_m": 200.0, "da_m": 410.0, "capex_m": 450.0},
            {"year": 3, "price": 8500.0, "volume": 540.0, "cash_cost": 4300.0, "fixed_cost_m": 200.0, "da_m": 420.0, "capex_m": 420.0},
        ],
        "valuation": {
            "shares_outstanding": 1000.0,
            "net_debt_m": 2000.0,
            "tax_rate": 0.25,
            "wacc": 0.09,
            "terminal_ebitda_multiple": 6.0,
            "midcycle_ev_ebitda_multiple": 6.0,
        },
    }


def _sample_strategic_payload() -> dict:
    return {
        "company": "Critical Infra Co",
        "ticker": "CIC",
        "base_value_per_share": 100.0,
        "current_price": 90.0,
        "shares_outstanding_m": 1000.0,
        "capturable_components": [
            {
                "name": "policy financing",
                "value_per_share": 8.0,
                "transmission": "WACC",
                "confidence": "T3",
                "rationale": "lower debt spread",
            }
        ],
        "obligation_components": [
            {
                "name": "supply obligation",
                "value_per_share": 3.0,
                "transmission": "FCFF",
                "confidence": "T3",
                "rationale": "low-return capex",
            }
        ],
        "externality_components": [
            {
                "name": "national resilience",
                "externality_model": {
                    "method": "replacement_cost",
                    "replacement_cost_m": 20000.0,
                    "company_contribution_share": 1.0,
                },
                "transmission": "Externality",
                "confidence": "T3",
                "rationale": "not captured by minority shareholders",
            }
        ],
    }


def test_nvda_anchor():
    res = dcf.value(load_inputs(TEMPLATES / "assumptions.example.json"))
    assert abs(res.value_per_share - 235.73) <= 0.01


def test_financials_anchor_and_rim_ddm_equivalence():
    fin_inp = financials.load_inputs(TEMPLATES / "financials.example.json")
    res = financials.value(fin_inp)
    assert abs(res.going_concern_value_per_share - 231.39) <= 0.01
    diff_pct = abs(res.going_concern_value_per_share - res.ddm_value_per_share) / res.ddm_value_per_share * 100.0
    assert diff_pct < 1e-6, f"RIM vs DDM diff {diff_pct:.6f}% != 0.000%"


def test_validate_assumptions_file_and_dict():
    file_res = validate_assumptions(TEMPLATES / "assumptions.example.json")
    assert file_res["valid"] is True
    assert file_res["errors"] == []

    bad_res = validate_assumptions({"current_revenue": 100})
    assert bad_res["valid"] is False
    assert any(e["code"] == "LEGACY_FIELD" for e in bad_res["errors"])


def test_young_mature_and_freeport_cyclical_templates():
    young_val = dcf.value(load_inputs(TEMPLATES / "young.example.json")).value_per_share
    mature_val = dcf.value(load_inputs(TEMPLATES / "mature.example.json")).value_per_share
    cyc_val = dcf.value(load_inputs(TEMPLATES / "cyclical.freeport.json")).value_per_share
    assert young_val > 0
    assert mature_val > 0
    assert cyc_val > 0


def test_cyclical_price_deck_and_reverse_solve():
    cyc_inp = cyclical.inputs_from_dict(_sample_cyclical_deck())
    out = cyclical.run_valuation(cyc_inp)
    base_val = out["weighted"]["value_per_share"]
    assert base_val > 0
    assert len(out["methods"]) == 2
    rev = cyclical.solve_implied_normalized_price(cyc_inp, base_val * 1.1)
    assert rev["converged"] is True
    assert rev["implied_normalized_price"] > cyc_inp.cycle.normalized_price


def test_sotp_tencent_and_strategic_bridge():
    sotp_res = sotp.value(sotp.load_sotp(TEMPLATES / "tencent.sotp.json"))
    assert sotp_res.per_share_report_ccy > 0
    assert sotp_res.per_share_val_ccy > 0

    strat = strategic.calculate(_sample_strategic_payload())
    assert strat["strategic_adjusted_value_per_share"] == 105.0
    assert strat["non_shareholder_externality_per_share_equivalent"] == 20.0
    assert strat["excluded_from_target"] == ["national resilience"]


def test_stress_credibility_and_industry_memory(tmp_path: Path):
    stress_out = stress.run_stress(TEMPLATES / "financials.example.json")
    assert len(stress_out["scenarios"]) == 5
    assert stress_out["implausible_filtered"] == []

    bad_spec = stress.ScenarioSpec(name="Bad", probability=0.1, nim_delta=0.02, credit_loss_delta=0.03)
    assert stress._check_implausible(bad_spec)

    score = credibility.compute_credibility(
        [
            {"period": "FY24", "metric": "revenue", "guided_value": 100.0, "actual_value": 98.0},
            {"period": "FY24", "metric": "operating_margin", "guided_value": 0.30, "actual_value": 0.29},
        ],
        cap_allocation="good",
        company="TEST",
    )
    adj = credibility.credibility_to_adjustments(score)
    nvda = load_inputs(TEMPLATES / "assumptions.example.json")
    adjusted_nvda = credibility.apply_adjustments(nvda, adj)
    assert adjusted_nvda.company == nvda.company

    cache = industry_memory.load_s2c_cache()
    assert "industries" in cache
    assert industry_memory.get_industry_s2c("semiconductor") == 1.85
    mem = industry_memory.extract_findings(
        TEMPLATES / "assumptions.example.json",
        dcf.result_to_dict(dcf.value(nvda), include_rows=False),
        "semiconductors",
    )
    mem_path = tmp_path / "memory.json"
    mem.to_json(mem_path)
    assert mem_path.is_file()


def test_run_valuation_suite_default_deterministic_and_sidecars(tmp_path: Path):
    strat_path = tmp_path / "strategic_in.json"
    strat_path.write_text(json.dumps(_sample_strategic_payload()), encoding="utf-8")

    out1 = tmp_path / "run1"
    out2 = tmp_path / "run2"

    res1 = run_valuation_suite(
        TEMPLATES / "assumptions.example.json",
        out1,
        archetype="default",
        price=409.0,
        comps_path=TEMPLATES / "comps.example.json",
        strategic_path=strat_path,
        trials=200,
        seed=42,
    )
    res2 = run_valuation_suite(
        TEMPLATES / "assumptions.example.json",
        out2,
        archetype="default",
        price=409.0,
        comps_path=TEMPLATES / "comps.example.json",
        strategic_path=strat_path,
        trials=200,
        seed=42,
    )
    assert res1["status"] == "PASS"
    assert res1["errors"] == []
    assert set(res1["outputs"]) == {"dcf", "mc", "breakeven", "reverse_dcf", "comps", "strategic"}

    for key in ("dcf", "mc", "breakeven", "reverse_dcf", "comps", "strategic"):
        p1 = Path(res1["outputs"][key])
        p2 = Path(res2["outputs"][key])
        assert p1.is_file()
        assert p1.read_text(encoding="utf-8") == p2.read_text(encoding="utf-8")

    dcf_data = json.loads((out1 / "dcf.json").read_text(encoding="utf-8"))
    assert abs(dcf_data["value_per_share"] - 235.73) <= 0.01

    rev_data = json.loads((out1 / "reverse_dcf.json").read_text(encoding="utf-8"))
    assert rev_data["converged"] is True
    assert rev_data["implied"] > 267000


def test_run_valuation_suite_all_archetypes(tmp_path: Path):
    # Financials
    fin_dir = tmp_path / "fin"
    fin_res = run_valuation_suite(
        TEMPLATES / "financials.example.json",
        fin_dir,
        archetype="financials",
    )
    assert fin_res["status"] == "PASS"
    assert set(fin_res["outputs"]) == {"financials", "stress"}
    fin_data = json.loads((fin_dir / "financials.json").read_text(encoding="utf-8"))
    assert abs(fin_data["going_concern_value_per_share"] - 231.39) <= 0.01
    assert fin_data["rim_ddm_diff_pct"] == pytest.approx(0.0, abs=1e-8)

    # Cyclical (price deck JSON)
    cyc_json = tmp_path / "cyc_deck.json"
    cyc_json.write_text(json.dumps(_sample_cyclical_deck()), encoding="utf-8")
    cyc_dir = tmp_path / "cyc"
    cyc_res = run_valuation_suite(cyc_json, cyc_dir, archetype="cyclical", price=12.0)
    assert cyc_res["status"] == "PASS"
    assert set(cyc_res["outputs"]) == {"cyclical", "reverse_dcf"}

    # Cyclical (normalized Freeport DCF template)
    fcx_dir = tmp_path / "fcx"
    fcx_res = run_valuation_suite(
        TEMPLATES / "cyclical.freeport.json",
        fcx_dir,
        archetype="cyclical",
        trials=100,
    )
    assert fcx_res["status"] == "PASS"
    assert {"dcf", "mc", "breakeven"} <= set(fcx_res["outputs"])

    # Young & Mature
    for arch, tmpl in (("young", "young.example.json"), ("mature", "mature.example.json")):
        sub_dir = tmp_path / arch
        res = run_valuation_suite(TEMPLATES / tmpl, sub_dir, archetype=arch, trials=100)
        assert res["status"] == "PASS"
        assert {"dcf", "mc", "breakeven"} <= set(res["outputs"])

    # Holding / SOTP
    hold_dir = tmp_path / "holding"
    hold_res = run_valuation_suite(
        TEMPLATES / "tencent.assumptions.json",
        hold_dir,
        archetype="holding",
        sotp_path=TEMPLATES / "tencent.sotp.json",
        trials=100,
    )
    assert hold_res["status"] == "PASS"
    assert {"sotp", "dcf", "mc", "breakeven"} <= set(hold_res["outputs"])

    sotp_dir = tmp_path / "sotp_only"
    sotp_res = run_valuation_suite(
        TEMPLATES / "tencent.sotp.json",
        sotp_dir,
        archetype="sotp",
        trials=100,
    )
    assert sotp_res["status"] == "PASS"
    assert {"sotp", "dcf", "mc", "breakeven"} <= set(sotp_res["outputs"])

    # Invalid archetype fails cleanly
    bad_res = run_valuation_suite(
        TEMPLATES / "assumptions.example.json",
        tmp_path / "bad",
        archetype="unknown_archetype",
    )
    assert bad_res["status"] == "FAIL"
    assert bad_res["errors"]
