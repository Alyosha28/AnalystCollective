"""Phase 0 unit tests: MoS band, JSON schema, report linter, chart rendering,
and the NVDA reproducibility guard (so the new code does not regress the engine).

    python -m pytest tests/test_phase0.py -q
"""

import os
import sys

import pytest

HERE = os.path.dirname(__file__)
SCRIPTS = os.path.abspath(os.path.join(HERE, "..", "scripts"))
TEMPLATES = os.path.abspath(os.path.join(HERE, "..", "templates"))
sys.path.insert(0, SCRIPTS)

import monte_carlo as mc            # noqa: E402
import dcf_valuation as dcf         # noqa: E402
import financial_valuation as fv    # noqa: E402
import report_lint as rl            # noqa: E402
import charts                       # noqa: E402
import strategic_value              # noqa: E402
from valuation_inputs import load_inputs  # noqa: E402

ASSUMP = os.path.join(TEMPLATES, "assumptions.example.json")


def _read(path):
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def test_mos_band_ordering_and_bounds():
    band = mc.mos_band([float(x) for x in range(50, 451)])
    assert 0.15 <= band["mos"] <= 0.50
    assert band["buy_below"] < band["median"] < band["rich_above"]


def test_json_summary_schema():
    base = load_inputs(ASSUMP)
    values, _ = mc.simulate(base, trials=500, seed=1)
    js = mc.json_summary(values, price=409)
    for k in ("trials", "mean", "median", "percentiles", "mos_band",
              "values", "price", "price_percentile", "p_value_ge_price"):
        assert k in js
    assert len(js["values"]) == js["trials"]
    assert 0.0 <= js["price_percentile"] <= 1.0


def test_report_lint_example_passes():
    fails = [f for f in rl.lint(_read(os.path.join(TEMPLATES, "report.example.md")))
             if f.severity == "FAIL"]
    assert fails == [], f"gold-standard should have no FAILs, got {fails}"


def test_report_lint_bad_blocks():
    findings = rl.lint(_read(os.path.join(HERE, "bad_report.sample.md")))
    fails = [f for f in findings if f.severity == "FAIL"]
    rules = {f.rule for f in fails}
    assert {"second-person", "emoji", "banned-callout"} <= rules
    assert len(fails) >= 5


def test_chinese_report_blocks_english_template_labels():
    report = """
# 云铝股份研究报告

**Rating:** REDUCE

THESIS

本报告以机构投资者为读者，围绕铝价周期、氧化铝成本、电力成本、权益产能、资产负债表韧性和安全边际展开。
报告语言应保持中文，评级、内在价值、当前价格、下行空间、核心结论和图表标题均应使用中文表达。
如果正文采用中文，英文券商模板标签会破坏发布一致性，也会让 PDF 首页评级框和图表编号出现混杂。

Figure 1: Monte Carlo value distribution

本分析仅供研究参考，不构成个性化投资建议。数据截至二零二六年七月一日。
"""
    findings = rl.lint(report)
    rules = {f.rule for f in findings if f.severity == "FAIL"}
    assert "english-rating-in-chinese-report" in rules
    assert "english-template-label-in-chinese-report" in rules


def test_charts_render(tmp_path):
    base = load_inputs(ASSUMP)
    values, _ = mc.simulate(base, trials=300, seed=2)
    paths = charts.monte_carlo_hist(mc.json_summary(values, price=409), str(tmp_path))
    assert paths and all(os.path.getsize(p) > 0 for p in paths)


def test_strategic_value_bridge_separates_externalities():
    result = strategic_value.calculate({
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
    })
    assert result["strategic_adjusted_value_per_share"] == 105.0
    assert result["non_shareholder_externality_per_share_equivalent"] == 20.0
    assert result["national_strategic_value_per_share_equivalent"] == 28.0
    assert result["shareholder_capture_ratio_of_quantified_strategic_value"] == 0.285714
    assert result["excluded_from_target"] == ["national resilience"]


def test_strategic_value_rejects_quantified_externality_without_basis():
    with pytest.raises(ValueError, match="quantification_basis"):
        strategic_value.calculate({
            "company": "Critical Infra Co",
            "ticker": "CIC",
            "base_value_per_share": 100.0,
            "capturable_components": [],
            "obligation_components": [],
            "externality_components": [
                {
                    "name": "national resilience",
                    "value_per_share": 20.0,
                    "transmission": "Externality",
                    "confidence": "T3",
                    "rationale": "not captured by minority shareholders",
                }
            ],
        })


def test_strategic_externality_composite_model():
    result = strategic_value.calculate({
        "company": "Strategic Infra Co",
        "ticker": "SIC",
        "base_value_per_share": 50.0,
        "shares_outstanding_m": 1000.0,
        "capturable_components": [
            {"name": "asset access", "value_per_share": 2.0, "transmission": "Option", "confidence": "T3", "rationale": "x"}
        ],
        "obligation_components": [],
        "externality_components": [
            {
                "name": "national resilience",
                "externality_model": {
                    "method": "composite",
                    "crisis_probability_reduction": 0.05,
                    "loss_if_crisis_m": 100000.0,
                    "duration_years": 1.0,
                    "replacement_cost_m": 10000.0,
                    "tail_event_probability": 0.10,
                    "protected_value_m": 50000.0,
                    "resilience_probability_lift": 0.20,
                    "company_contribution_share": 0.50,
                    "public_cost_m": 1000.0,
                },
                "transmission": "Externality",
                "confidence": "T3",
                "rationale": "not captured by minority shareholders",
            }
        ],
    })
    assert result["national_externality_shadow_value_per_share"] == 7.0
    assert result["national_strategic_value_per_share_equivalent"] == 9.0
    assert result["capture_ratio_of_total_strategic_value"] == 0.222222


def test_strategic_value_chart_renders(tmp_path):
    data = strategic_value.calculate({
        "company": "Critical Infra Co",
        "ticker": "CIC",
        "base_value_per_share": 100.0,
        "capturable_components": [
            {"name": "financing", "value_per_share": 5.0, "transmission": "WACC", "confidence": "T3", "rationale": "x"}
        ],
        "obligation_components": [
            {"name": "obligation", "value_per_share": 2.0, "transmission": "FCFF", "confidence": "T3", "rationale": "x"}
        ],
        "externality_components": [
            {
                "name": "externality",
                "value_per_share": 9.0,
                "quantification_basis": "shadow_price",
                "transmission": "Externality",
                "confidence": "T3",
                "rationale": "x",
            }
        ],
    })
    paths = charts.strategic_value_bridge_chart(data, str(tmp_path))
    assert paths and all(os.path.getsize(p) > 0 for p in paths)


def test_lint_requires_strategic_value_capture_bridge():
    report = """
# Critical Mineral Co 权益研究报告

**评级：增持**
**当前价格：** RMB 10 | **每股内在价值：** RMB 12

## 投资结论
公司具有国家战略价值和关键矿产属性，因此估值应当给溢价。
本分析仅供研究参考，不构成个性化投资建议。valid-as-of 2026-07-08。
"""
    rules = {f.rule for f in rl.lint(report) if f.severity == "WARN"}
    assert "strategic-value-not-captured" in rules


def test_lint_flags_quantified_externality_without_basis():
    report = """
# Strategic Infra Co 权益研究报告

国家外部性不进入目标价，但另有每股约 RMB 3.00 的产业链外部性。
"""
    rules = {f.rule for f in rl.lint(report) if f.severity == "WARN"}
    assert "externality-quantification-without-basis" in rules


def test_lint_flags_externality_added_to_target_price():
    report = """
# Strategic Infra Co Equity Research

The strategic value bridge separates shareholder-capturable value, strategic
obligations, and national externalities. The national externality is added to
target price even though only FCFF, WACC, option value, or distribution channels
should enter shareholder value.
"""
    rules = {f.rule for f in rl.lint(report) if f.severity == "WARN"}
    assert "externality-in-target-price" in rules


def test_lint_requires_transmission_channel_for_strategic_value():
    report = """
# Strategic Infra Co Equity Research

The company has strategic value. The strategic value bridge separates
shareholder-capturable value, strategic obligations, and national externalities
excluded from the target price, but the report never maps the included value to
a valuation transmission channel.
"""
    rules = {f.rule for f in rl.lint(report) if f.severity == "WARN"}
    assert "strategic-value-not-captured" in rules


def test_nvda_reproducibility_unbroken():
    v = dcf.value(load_inputs(ASSUMP)).value_per_share
    assert 225.0 <= v <= 250.0, f"NVDA intrinsic drifted to {v:.2f} (expected ~236)"


def test_financial_rim_ddm_consistency():
    r = fv.value(fv.load_inputs(os.path.join(TEMPLATES, "financials.example.json")))
    gap = abs(r.going_concern_value_per_share - r.ddm_value_per_share) / r.ddm_value_per_share
    assert gap < 0.01, f"RIM and DDM diverge {gap:.1%} (should be ~0 under clean surplus)"
    assert 200 <= r.going_concern_value_per_share <= 260, "financials anchor drifted"


def test_fcff_archetype_templates_run():
    for name in ("cyclical.freeport", "young.example", "mature.example"):
        v = dcf.value(load_inputs(os.path.join(TEMPLATES, name + ".json"))).value_per_share
        assert v > 0, f"{name} produced non-positive value {v}"


def test_freeport_report_passes_lint():
    findings = rl.lint(_read(os.path.join(TEMPLATES, "freeport.report.example.md")))
    assert [f for f in findings if f.severity == "FAIL"] == []
