"""Composed chart-input and CSS-variable builders migrated from legacy scripts."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HARDCODED_CAPEX: dict[str, Any] = {
    "industry": "DRAM + NAND Memory",
    "current_cycle_phase": "late-expansion",
    "years": [2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025, 2026, 2027, 2028],
    "demand_growth_pct": [22, -5, 15, 20, -8, -20, 10, 30, 55, 25, 10],
    "capacity_additions_pct": [10, 15, 5, 8, 20, 5, 3, 8, 25, 30, 25],
    "utilization_pct": [92, 78, 85, 95, 82, 65, 80, 95, 98, 90, 75],
    "cycle_phase": [
        {"year": 2018, "phase": "peak"},
        {"year": 2019, "phase": "downturn"},
        {"year": 2020, "phase": "trough"},
        {"year": 2021, "phase": "recovery"},
        {"year": 2022, "phase": "peak"},
        {"year": 2023, "phase": "downturn"},
        {"year": 2024, "phase": "recovery"},
        {"year": 2025, "phase": "expansion"},
        {"year": 2026, "phase": "peak"},
        {"year": 2027, "phase": "peak"},
        {"year": 2028, "phase": "downturn-forecast"},
    ],
    "producers": [
        {
            "name": "Samsung",
            "capex_bn": [15, 10, 8, 12, 18, 10, 12, 18, 28, 30, 25],
            "market_share_pct": [45, 44, 43, 42, 40, 39, 38, 38, 37, 36, 35],
        },
        {
            "name": "SK Hynix",
            "capex_bn": [10, 7, 6, 9, 14, 8, 10, 15, 25, 27, 22],
            "market_share_pct": [28, 28, 29, 29, 30, 30, 29, 29, 28, 28, 27],
        },
        {
            "name": "Micron",
            "capex_bn": [8, 5, 5, 7, 12, 7, 8, 14, 27, 28, 24],
            "market_share_pct": [20, 20, 20, 21, 22, 23, 22, 22, 23, 24, 24],
        },
        {
            "name": "CXMT",
            "capex_bn": [1, 1, 2, 3, 4, 3, 4, 6, 10, 12, 15],
            "market_share_pct": [1, 2, 2, 3, 4, 5, 6, 7, 8, 9, 11],
        },
    ],
}

HARDCODED_RISKS: dict[str, Any] = {
    "company": "MU",
    "valuation_date": "2026-06-28",
    "risks": [
        {
            "id": "R1",
            "category": "Cycle",
            "description": "Samsung/SK Hynix break supply discipline, adding capacity beyond demand",
            "probability": 0.35,
            "impact_value_per_share": -400,
            "monitorable_indicator": "Samsung quarterly DRAM bit growth guidance",
            "trigger_threshold": "DRAM bit growth >25% YoY for 2 consecutive quarters",
            "timeframe": "2027-2028",
        },
        {
            "id": "R2",
            "category": "Competition",
            "description": "CXMT achieves competitive yields on DDR5/HBM, price war in mid-range",
            "probability": 0.25,
            "impact_value_per_share": -250,
            "monitorable_indicator": "CXMT quarterly capacity announcements",
            "trigger_threshold": "CXMT DRAM share >15%",
            "timeframe": "2028-2030",
        },
        {
            "id": "R3",
            "category": "Technology",
            "description": "Near-memory compute or alternative architectures reduce HBM demand per GPU",
            "probability": 0.15,
            "impact_value_per_share": -300,
            "monitorable_indicator": "GPU HBM stack count per generation",
            "trigger_threshold": "Next-gen GPU reduces HBM stacks vs prior gen",
            "timeframe": "2028-2030",
        },
        {
            "id": "R4",
            "category": "Demand",
            "description": "AI capex cycle turns, hyperscalers cut orders",
            "probability": 0.20,
            "impact_value_per_share": -500,
            "monitorable_indicator": "Hyperscaler combined capex guidance",
            "trigger_threshold": "Aggregate hyperscaler capex growth <10% YoY",
            "timeframe": "2027-2028",
        },
        {
            "id": "R5",
            "category": "Customer Concentration",
            "description": "NVIDIA shifts HBM supplier mix away from Micron",
            "probability": 0.10,
            "impact_value_per_share": -350,
            "monitorable_indicator": "NVIDIA supplier qualification announcements",
            "trigger_threshold": "Micron loses NVIDIA HBM qualification for next-gen GPU",
            "timeframe": "2027-2028",
        },
        {
            "id": "R6",
            "category": "Geopolitical",
            "description": "China export controls expand to include advanced memory",
            "probability": 0.15,
            "impact_value_per_share": -200,
            "monitorable_indicator": "BIS entity list additions, export control rule updates",
            "trigger_threshold": "HBM added to export control list",
            "timeframe": "2026-2028",
        },
        {
            "id": "R7",
            "category": "Financial",
            "description": "Debt-funded capex at cycle peak leads to balance sheet stress in downturn",
            "probability": 0.15,
            "impact_value_per_share": -150,
            "monitorable_indicator": "Net debt / TTM EBITDA ratio",
            "trigger_threshold": "Net debt / EBITDA >2.0x",
            "timeframe": "2028-2029",
        },
    ],
}

HARDCODED_SCENARIOS: dict[str, Any] = {
    "company": "MU",
    "valuation_date": "2026-06-28",
    "scenarios": [
        {
            "name": "Bull - Structural Shift",
            "probability": 0.10,
            "revenue_y10_m": 700000,
            "target_op_margin": 0.45,
            "terminal_roc": 0.12,
            "value_per_share": 1662,
            "key_drivers": [
                "AI demand exceeds capacity through 2030",
                "HBM share expands to 35%",
                "Industry supply discipline holds",
            ],
        },
        {
            "name": "Base - Cycle Mean Reversion",
            "probability": 0.55,
            "revenue_y10_m": 147000,
            "target_op_margin": 0.28,
            "terminal_roc": 0.09,
            "value_per_share": 632,
            "key_drivers": [
                "2026-27 peak, 2028-29 capacity release",
                "Normalized margins ~28%",
                "HBM structural premium partial",
            ],
        },
        {
            "name": "Bear - Capital Cycle Repeats",
            "probability": 0.35,
            "revenue_y10_m": 80000,
            "target_op_margin": 0.15,
            "terminal_roc": 0.07,
            "value_per_share": 200,
            "key_drivers": [
                "Samsung/CXMT break supply discipline",
                "HBM oversupply + DRAM price crash",
                "Margin <15%, recession",
            ],
        },
    ],
}

HARDCODED_WATERFALL: dict[str, Any] = {
    "company": "MU",
    "base_value": 299,
    "price": 1134,
    "steps": [
        {"label": "DCF Base Value", "value": 299, "delta": 0, "is_positive": True},
        {"label": "Higher Terminal Revenue (+$400B)", "value": 520, "delta": 221, "is_positive": True},
        {"label": "Higher Operating Margin (+15pp)", "value": 750, "delta": 230, "is_positive": True},
        {"label": "Lower Cost of Capital (-2pp)", "value": 880, "delta": 130, "is_positive": True},
        {"label": "Peak Cycle Extrapolation", "value": 1134, "delta": 254, "is_positive": True},
        {"label": "Implied Speculative Premium", "value": 1134, "delta": 0, "is_positive": False},
    ],
}

HARDCODED_HISTORY: dict[str, Any] = {
    "_is_illustrative": True,
    "company": "MU",
    "ticker": "MU",
    "dates": ["2023-01", "2023-07", "2024-01", "2024-07", "2025-01", "2025-07", "2026-01", "2026-06"],
    "price": [55, 63, 85, 120, 95, 140, 350, 1134],
    "value_low": [40, 45, 55, 70, 80, 100, 250, 396],
    "value_mid": [60, 70, 90, 110, 130, 180, 400, 632],
    "value_high": [90, 100, 130, 160, 200, 280, 600, 868],
    "events": [
        {"date": "2023-09", "label": "HBM3E qualification", "impact": "positive"},
        {"date": "2024-03", "label": "AI server demand surge", "impact": "positive"},
        {"date": "2025-06", "label": "First $10B+ quarter", "impact": "positive"},
        {"date": "2025-12", "label": "16 SCAs signed, $22B+ commitments", "impact": "positive"},
        {"date": "2026-03", "label": "TurboQuant efficiency concerns", "impact": "negative"},
        {"date": "2026-06", "label": "Q3 FY2026: $41.5B revenue, 84.9% GM", "impact": "positive"},
    ],
}

_CSS_PREFIX_MAP = {
    "colors": "color",
    "fonts": "font",
    "spacing": "space",
    "radius": "radius",
    "shadow": "shadow",
    "chart": "chart",
    "page": "page",
    "typography": "text",
}


def build_capex_data() -> dict[str, Any]:
    """Return capex cycle payload."""
    return dict(HARDCODED_CAPEX)


def build_risks_data() -> dict[str, Any]:
    """Return quantified risk matrix payload."""
    return dict(HARDCODED_RISKS)


def build_scenarios_data(assumptions_path: str | Path | None = None) -> dict[str, Any]:
    """Build bull/base/bear scenarios from DCF assumptions (or illustrative defaults)."""
    if assumptions_path is None:
        return dict(HARDCODED_SCENARIOS)

    from analyst_collective.engine import dcf
    from analyst_collective.engine.inputs import build_declining_growth, load_inputs

    inp = load_inputs(str(assumptions_path))
    base = dcf.value(inp)

    bull_rev = inp.revenue_path()[-1] * 3.0
    bull_inp = inp.with_(
        target_operating_margin=min(inp.target_operating_margin + 0.15, 0.55),
        terminal_roc=inp.terminal_roc + 0.03,
        revenue_growth=build_declining_growth(inp.base_revenue, bull_rev, inp.terminal_growth, inp.horizon),
    )
    bull_vps = dcf.value(bull_inp).value_per_share

    bear_rev = inp.revenue_path()[-1] * 0.5
    bear_inp = inp.with_(
        target_operating_margin=max(inp.target_operating_margin - 0.13, 0.05),
        terminal_roc=max(inp.terminal_roc - 0.02, inp.terminal_growth + 0.01),
        revenue_growth=build_declining_growth(inp.base_revenue, bear_rev, inp.terminal_growth, inp.horizon),
    )
    bear_vps = dcf.value(bear_inp).value_per_share

    return {
        "company": inp.company,
        "valuation_date": inp.valuation_date,
        "scenarios": [
            {
                "name": "Bull - Upside Case",
                "probability": 0.15,
                "revenue_y10_m": round(bull_rev),
                "target_op_margin": round(bull_inp.target_operating_margin, 3),
                "terminal_roc": round(bull_inp.terminal_roc, 3),
                "value_per_share": round(bull_vps, 0),
                "key_drivers": [
                    "Revenue compounds well above base",
                    "Margins expand structurally",
                    "Return on capital stays elevated",
                ],
            },
            {
                "name": "Base - DCF Central Case",
                "probability": 0.55,
                "revenue_y10_m": round(inp.revenue_path()[-1]),
                "target_op_margin": inp.target_operating_margin,
                "terminal_roc": inp.terminal_roc,
                "value_per_share": round(base.value_per_share, 0),
                "key_drivers": [
                    "Revenue follows base-case path",
                    "Margins converge to target",
                    "Cost of capital normalizes",
                ],
            },
            {
                "name": "Bear - Downside Case",
                "probability": 0.30,
                "revenue_y10_m": round(bear_rev),
                "target_op_margin": round(bear_inp.target_operating_margin, 3),
                "terminal_roc": round(bear_inp.terminal_roc, 3),
                "value_per_share": round(bear_vps, 0),
                "key_drivers": [
                    "Revenue growth disappoints",
                    "Margin compression",
                    "Returns fade toward cost of capital",
                ],
            },
        ],
    }


def build_waterfall_data(
    assumptions_path: str | Path | None = None,
    *,
    price: float | None = None,
) -> dict[str, Any]:
    """Build DCF-to-price driver waterfall bridge from assumptions (or defaults)."""
    if assumptions_path is None:
        return dict(HARDCODED_WATERFALL)
    if price is None:
        raise ValueError("price is required when assumptions_path is provided")

    from analyst_collective.engine import dcf
    from analyst_collective.engine.inputs import build_declining_growth, load_inputs

    inp = load_inputs(str(assumptions_path))
    base_vps = dcf.value(inp).value_per_share

    steps = [
        {"label": "DCF Base Value", "value": round(base_vps, 0), "delta": 0, "is_positive": True},
    ]

    rev0 = inp.revenue_path()[-1]
    rev1 = rev0 * 1.5
    g1 = build_declining_growth(inp.base_revenue, rev1, inp.terminal_growth, inp.horizon)
    v1 = dcf.value(inp.with_(revenue_growth=g1)).value_per_share
    steps.append({
        "label": f"Higher Terminal Revenue (+${rev1 - rev0:,.0f}M)",
        "value": round(v1, 0),
        "delta": round(v1 - base_vps, 0),
        "is_positive": True,
    })

    m2 = min(inp.target_operating_margin + 0.10, 0.50)
    inp2 = inp.with_(revenue_growth=g1, target_operating_margin=m2)
    v2 = dcf.value(inp2).value_per_share
    steps.append({
        "label": f"Higher Operating Margin (+{m2 - inp.target_operating_margin:.0%})",
        "value": round(v2, 0),
        "delta": round(v2 - v1, 0),
        "is_positive": True,
    })

    coc3 = max(inp.cost_of_capital_initial - 0.02, inp.terminal_growth + 0.005)
    inp3 = inp2.with_(
        cost_of_capital_initial=coc3,
        cost_of_capital_terminal=min(inp.cost_of_capital_terminal, coc3),
    )
    v3 = dcf.value(inp3).value_per_share
    steps.append({
        "label": f"Lower Cost of Capital (-{inp.cost_of_capital_initial - coc3:.0%})",
        "value": round(v3, 0),
        "delta": round(v3 - v2, 0),
        "is_positive": True,
    })

    if price > v3:
        steps.append({
            "label": "Peak Cycle / Speculative Premium",
            "value": round(price, 0),
            "delta": round(price - v3, 0),
            "is_positive": True,
        })
    steps.append({
        "label": "Implied Speculative Premium",
        "value": round(price, 0),
        "delta": 0,
        "is_positive": False,
    })

    return {
        "company": inp.company,
        "base_value": round(base_vps, 0),
        "price": price,
        "steps": steps,
    }


def build_history_data(
    *,
    ticker: str | None = None,
    assumptions_path: str | Path | None = None,
) -> dict[str, Any]:
    """Build price-vs-value history via yfinance, synthetic fallback, or illustrative data."""
    if ticker:
        try:
            import yfinance as yf
            hist = yf.Ticker(ticker).history(period="5y", interval="1mo")
            if not hist.empty:
                dates_list = [d.strftime("%Y-%m-%d") for d in hist.index]
                prices_list = [round(float(p), 2) for p in hist["Close"]]
                current_price = prices_list[-1]
                result: dict[str, Any] = {
                    "_data_source": "yfinance",
                    "_fetch_timestamp": datetime.now(tz=timezone.utc).isoformat(),
                    "company": ticker,
                    "ticker": ticker,
                    "dates": dates_list,
                    "price": prices_list,
                    "events": [],
                }
                if assumptions_path and current_price > 0:
                    from analyst_collective.engine import dcf
                    from analyst_collective.engine.inputs import load_inputs

                    inp = load_inputs(str(assumptions_path))
                    dcf_value = dcf.value(inp).value_per_share
                    ratio = dcf_value / current_price
                    result["value_mid"] = [round(float(p) * ratio, 2) for p in prices_list]
                    result["value_low"] = [round(v * 0.70, 2) for v in result["value_mid"]]
                    result["value_high"] = [round(v * 1.35, 2) for v in result["value_mid"]]
                elif current_price > 0:
                    result["value_mid"] = list(prices_list)
                    result["value_low"] = [round(float(p) * 0.70, 2) for p in prices_list]
                    result["value_high"] = [round(float(p) * 1.35, 2) for p in prices_list]
                else:
                    result["value_mid"] = []
                    result["value_low"] = []
                    result["value_high"] = []
                return result
        except Exception:
            pass

    if assumptions_path is not None:
        from analyst_collective.engine import dcf
        from analyst_collective.engine.inputs import load_inputs

        inp = load_inputs(str(assumptions_path))
        mid_vps = dcf.value(inp).value_per_share
        dates, prices, v_low, v_mid, v_high = [], [], [], [], []
        for i, offset in enumerate([-7, -6, -5, -4, -3, -2, -1, 0]):
            yr = 2026 + offset // 2
            mo = "01" if offset % 2 == 0 else "07"
            dates.append(f"{yr}-{mo}")
            scale = 0.04 + (i / 7.0) * 0.96
            prices.append(round(mid_vps * scale * 1.5))
            v_low.append(round(mid_vps * scale * 0.65))
            v_mid.append(round(mid_vps * scale))
            v_high.append(round(mid_vps * scale * 1.4))
        return {
            "_is_synthetic": True,
            "company": inp.company,
            "ticker": ticker or inp.company,
            "dates": dates,
            "price": prices,
            "value_low": v_low,
            "value_mid": v_mid,
            "value_high": v_high,
            "events": [],
        }

    return dict(HARDCODED_HISTORY)


def build_css_vars(tokens_path: Path | str | None = None, *, compact: bool = False) -> str:
    """Build CSS :root custom properties block from design_tokens.json."""
    from .theme import load_design_tokens

    raw = load_design_tokens(tokens_path)
    tokens = {k: v for k, v in raw.items() if not k.startswith(("_", "$"))}
    variables: dict[str, str] = {}

    # Support templates/design_tokens.json nested palette.colors / typography
    if "palette" in tokens and isinstance(tokens["palette"], dict):
        colors = tokens["palette"].get("colors", {})
        if isinstance(colors, dict):
            for entry in colors.values():
                if isinstance(entry, dict) and entry.get("css_var") and entry.get("hex"):
                    variables[entry["css_var"]] = str(entry["hex"])
    if "typography" in tokens and isinstance(tokens["typography"], dict):
        typo = tokens["typography"]
        for fam in (typo.get("font_families") or {}).values():
            if isinstance(fam, dict) and fam.get("css_var") and fam.get("stack"):
                variables[fam["css_var"]] = ", ".join(
                    f'"{s}"' if " " in s else s for s in fam["stack"]
                )
        for sz in (typo.get("sizes") or {}).values():
            if isinstance(sz, dict) and sz.get("css_var") and sz.get("pt") is not None:
                variables[sz["css_var"]] = f"{sz['pt']}pt"
        for lh in (typo.get("line_heights") or {}).values():
            if isinstance(lh, dict) and lh.get("css_var") and lh.get("value") is not None:
                variables[lh["css_var"]] = str(lh["value"])

    # Also support flat scripts/design_tokens.json structure
    for category, prefix in _CSS_PREFIX_MAP.items():
        subtree = tokens.get(category)
        if isinstance(subtree, dict) and category not in ("palette", "typography"):
            for sub_key, value in subtree.items():
                if not isinstance(value, (dict, list)):
                    variables.setdefault(f"--{prefix}-{sub_key.replace('_', '-')}", str(value))

    if compact:
        decls = "; ".join(f"{k}: {v}" for k, v in sorted(variables.items()))
        return f":root {{ {decls}; }}"
    lines = [":root {"]
    for name in sorted(variables):
        lines.append(f"  {name}: {variables[name]};")
    lines.append("}")
    return "\n".join(lines)
