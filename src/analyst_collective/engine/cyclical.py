"""Cyclical/commodity inputs and valuation engine."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from statistics import mean
from typing import Optional


@dataclass(frozen=True)
class CommodityInfo:
    name: str
    price_unit: str
    volume_unit: str = ""
    currency: str = ""


@dataclass(frozen=True)
class CycleState:
    current_phase: str
    current_price: float
    normalized_price: float
    trough_price: float
    peak_price: float
    price_shift_mode: str = "relative"

    @property
    def price_percentile(self) -> float:
        spread = self.peak_price - self.trough_price
        if spread <= 0:
            return 0.5
        return max(0.0, min(1.0, (self.current_price - self.trough_price) / spread))


@dataclass(frozen=True)
class RevenueModel:
    type: str = "physical"
    volume_multiplier: float = 1.0
    base_revenue_m: Optional[float] = None
    base_price: Optional[float] = None
    base_volume: Optional[float] = None


@dataclass(frozen=True)
class ForecastYear:
    year: int
    price: float
    volume: float = 0.0
    cash_cost: Optional[float] = None
    utilization: Optional[float] = None
    ebitda_margin: Optional[float] = None
    revenue_m: Optional[float] = None
    ebitda_m: Optional[float] = None
    fixed_cost_m: float = 0.0
    da_m: float = 0.0
    capex_m: float = 0.0
    working_capital_m: float = 0.0
    wacc: Optional[float] = None
    phase: str = ""


@dataclass(frozen=True)
class ValuationConfig:
    shares_outstanding: float
    net_debt_m: float = 0.0
    tax_rate: float = 0.25
    wacc: float = 0.09
    terminal_ebitda_multiple: float = 6.0
    midcycle_ev_ebitda_multiple: float = 6.0
    normalized_ebitda_m: Optional[float] = None
    normalized_ebitda_price_sensitivity_m_per_unit: Optional[float] = None
    normalized_ebitda_floor_m: float = 0.0
    asset_npv_m: Optional[float] = None
    method_weights: dict = field(default_factory=dict)


@dataclass(frozen=True)
class CyclicalInputs:
    company: str
    ticker: str
    valuation_date: str
    commodity: CommodityInfo
    cycle: CycleState
    revenue_model: RevenueModel
    forecast: tuple[ForecastYear, ...]
    valuation: ValuationConfig
    cost_curve: tuple[dict, ...] = field(default_factory=tuple)
    source_notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def horizon(self) -> int:
        return len(self.forecast)

    def with_normalized_price(self, normalized_price: float) -> "CyclicalInputs":
        if normalized_price <= 0:
            raise ValueError("normalized_price must be positive.")

        old = self.cycle.normalized_price
        if old <= 0:
            raise ValueError("existing normalized_price must be positive.")

        if self.cycle.price_shift_mode == "absolute":
            delta = normalized_price - old
            shifted = tuple(replace(row, price=max(0.0, row.price + delta)) for row in self.forecast)
        else:
            factor = normalized_price / old
            delta = normalized_price - old
            shifted = tuple(replace(row, price=max(0.0, row.price * factor)) for row in self.forecast)

        valuation = self.valuation
        sensitivity = valuation.normalized_ebitda_price_sensitivity_m_per_unit
        if valuation.normalized_ebitda_m is not None and sensitivity is not None:
            adjusted_ebitda = max(
                valuation.normalized_ebitda_floor_m,
                valuation.normalized_ebitda_m + delta * sensitivity,
            )
            valuation = replace(valuation, normalized_ebitda_m=adjusted_ebitda)

        return replace(
            self,
            cycle=replace(self.cycle, normalized_price=normalized_price),
            forecast=shifted,
            valuation=valuation,
        )

    def to_dict(self) -> dict:
        return asdict(self)


def _strip_comments(obj):
    if isinstance(obj, dict):
        return {k: _strip_comments(v) for k, v in obj.items() if not k.startswith("_")}
    if isinstance(obj, list):
        return [_strip_comments(v) for v in obj]
    return obj


def _tuple_of(cls, values) -> tuple:
    return tuple(cls(**dict(v)) for v in values)


def inputs_from_dict(raw: dict) -> CyclicalInputs:
    data = _strip_comments(raw)
    commodity = CommodityInfo(**data["commodity"])
    cycle = CycleState(**data["cycle"])
    revenue_model = RevenueModel(**data.get("revenue_model", {}))
    forecast = _tuple_of(ForecastYear, data["forecast"])
    valuation = ValuationConfig(**data["valuation"])
    cost_curve = tuple(dict(v) for v in data.get("cost_curve", ()))
    source_notes = tuple(str(v) for v in data.get("source_notes", ()))
    inp = CyclicalInputs(
        company=data["company"],
        ticker=data["ticker"],
        valuation_date=data["valuation_date"],
        commodity=commodity,
        cycle=cycle,
        revenue_model=revenue_model,
        forecast=forecast,
        valuation=valuation,
        cost_curve=cost_curve,
        source_notes=source_notes,
    )
    _validate(inp)
    return inp


def load_cyclical_inputs(path: str | Path) -> CyclicalInputs:
    with open(path, "r", encoding="utf-8") as fh:
        return inputs_from_dict(json.load(fh))


def _validate(inp: CyclicalInputs) -> None:
    if not inp.forecast:
        raise ValueError("forecast must contain at least one year.")
    if inp.valuation.shares_outstanding <= 0:
        raise ValueError("shares_outstanding must be positive.")
    if not (0 <= inp.valuation.tax_rate < 1):
        raise ValueError("tax_rate must be in [0, 1).")
    if inp.valuation.wacc <= 0:
        raise ValueError("wacc must be positive.")
    if inp.valuation.terminal_ebitda_multiple < 0:
        raise ValueError("terminal_ebitda_multiple must be non-negative.")
    if inp.valuation.midcycle_ev_ebitda_multiple < 0:
        raise ValueError("midcycle_ev_ebitda_multiple must be non-negative.")
    if inp.cycle.peak_price <= inp.cycle.trough_price:
        raise ValueError("peak_price must exceed trough_price.")
    if inp.cycle.price_shift_mode not in {"relative", "absolute"}:
        raise ValueError("price_shift_mode must be 'relative' or 'absolute'.")

    model = inp.revenue_model
    if model.type not in {"physical", "indexed", "explicit"}:
        raise ValueError("revenue_model.type must be physical, indexed, or explicit.")
    if model.type == "physical" and model.volume_multiplier <= 0:
        raise ValueError("physical revenue model needs volume_multiplier > 0.")
    if model.type == "indexed":
        missing = [
            k for k in ("base_revenue_m", "base_price", "base_volume")
            if getattr(model, k) in (None, 0)
        ]
        if missing:
            raise ValueError(f"indexed revenue model missing: {', '.join(missing)}")
    if model.type == "explicit":
        for row in inp.forecast:
            if row.revenue_m is None:
                raise ValueError("explicit revenue model requires row.revenue_m.")


METHOD_LABELS = {
    "price_deck_dcf": "价格表 DCF",
    "midcycle_ev_ebitda": "中周期 EV/EBITDA",
    "asset_npv": "资产 NPV",
}


def revenue_m(inp: CyclicalInputs, row: ForecastYear) -> float:
    if row.revenue_m is not None:
        return float(row.revenue_m)

    model = inp.revenue_model
    if model.type == "physical":
        return row.price * row.volume * model.volume_multiplier / 1_000_000.0
    if model.type == "indexed":
        assert model.base_revenue_m is not None
        assert model.base_price is not None
        assert model.base_volume is not None
        return model.base_revenue_m * (row.price / model.base_price) * (row.volume / model.base_volume)
    raise ValueError("explicit revenue model requires row.revenue_m.")


def ebitda_m(inp: CyclicalInputs, row: ForecastYear, revenue: float) -> float:
    if row.ebitda_m is not None:
        return float(row.ebitda_m)
    if row.ebitda_margin is not None:
        return revenue * row.ebitda_margin
    if inp.revenue_model.type == "physical" and row.cash_cost is not None:
        spread_m = (row.price - row.cash_cost) * row.volume * inp.revenue_model.volume_multiplier / 1_000_000.0
        return spread_m - row.fixed_cost_m
    raise ValueError(
        f"Forecast year {row.year} needs ebitda_m, ebitda_margin, or physical cash_cost."
    )


def _rows(inp: CyclicalInputs) -> tuple[dict, ...]:
    rows = []
    discount_factor = 1.0
    for row in inp.forecast:
        rev = revenue_m(inp, row)
        ebitda = ebitda_m(inp, row, rev)
        ebit = ebitda - row.da_m
        tax_rate = inp.valuation.tax_rate
        fcff = ebit * (1.0 - tax_rate) + row.da_m - row.capex_m - row.working_capital_m
        wacc = row.wacc if row.wacc is not None else inp.valuation.wacc
        discount_factor *= 1.0 / (1.0 + wacc)
        rows.append({
            "year": row.year,
            "phase": row.phase,
            "commodity_price": row.price,
            "cash_cost": row.cash_cost,
            "volume": row.volume,
            "utilization": row.utilization,
            "revenue_m": rev,
            "ebitda_m": ebitda,
            "ebitda_margin": ebitda / rev if rev else None,
            "da_m": row.da_m,
            "ebit_m": ebit,
            "capex_m": row.capex_m,
            "working_capital_m": row.working_capital_m,
            "fcff_m": fcff,
            "wacc": wacc,
            "discount_factor": discount_factor,
            "pv_fcff_m": fcff * discount_factor,
        })
    return tuple(rows)


def _normalized_ebitda(inp: CyclicalInputs, rows: tuple[dict, ...]) -> float:
    if inp.valuation.normalized_ebitda_m is not None:
        return float(inp.valuation.normalized_ebitda_m)
    if not rows:
        return 0.0
    return mean(float(r["ebitda_m"]) for r in rows)


def _method_values(inp: CyclicalInputs, rows: tuple[dict, ...]) -> tuple[dict, ...]:
    if not rows:
        return tuple()
    normalized_ebitda = _normalized_ebitda(inp, rows)
    last_df = float(rows[-1]["discount_factor"])
    pv_fcff = sum(float(r["pv_fcff_m"]) for r in rows)

    terminal_ev = normalized_ebitda * inp.valuation.terminal_ebitda_multiple
    price_deck_ev = pv_fcff + terminal_ev * last_df
    midcycle_ev = normalized_ebitda * inp.valuation.midcycle_ev_ebitda_multiple

    methods = [
        {
            "method": "price_deck_dcf",
            "label": METHOD_LABELS["price_deck_dcf"],
            "enterprise_value_m": price_deck_ev,
            "equity_value_m": price_deck_ev - inp.valuation.net_debt_m,
            "value_per_share": (price_deck_ev - inp.valuation.net_debt_m) / inp.valuation.shares_outstanding,
            "detail": {
                "pv_explicit_fcff_m": pv_fcff,
                "terminal_ev_m": terminal_ev,
                "pv_terminal_ev_m": terminal_ev * last_df,
            },
        },
        {
            "method": "midcycle_ev_ebitda",
            "label": METHOD_LABELS["midcycle_ev_ebitda"],
            "enterprise_value_m": midcycle_ev,
            "equity_value_m": midcycle_ev - inp.valuation.net_debt_m,
            "value_per_share": (midcycle_ev - inp.valuation.net_debt_m) / inp.valuation.shares_outstanding,
            "detail": {
                "normalized_ebitda_m": normalized_ebitda,
                "multiple": inp.valuation.midcycle_ev_ebitda_multiple,
            },
        },
    ]

    if inp.valuation.asset_npv_m is not None:
        asset_ev = float(inp.valuation.asset_npv_m)
        methods.append({
            "method": "asset_npv",
            "label": METHOD_LABELS["asset_npv"],
            "enterprise_value_m": asset_ev,
            "equity_value_m": asset_ev - inp.valuation.net_debt_m,
            "value_per_share": (asset_ev - inp.valuation.net_debt_m) / inp.valuation.shares_outstanding,
            "detail": {"source": "input.asset_npv_m"},
        })

    return tuple(methods)


def _weighted_value(inp: CyclicalInputs, methods: tuple[dict, ...]) -> dict:
    if not methods:
        return {
            "enterprise_value_m": 0.0,
            "equity_value_m": 0.0,
            "value_per_share": 0.0,
            "weights": {},
        }

    raw_weights = inp.valuation.method_weights or {}
    weights = {
        m["method"]: float(raw_weights.get(m["method"], 0.0))
        for m in methods
    }
    total = sum(weights.values())
    if total <= 0:
        equal = 1.0 / len(methods)
        weights = {m["method"]: equal for m in methods}
    else:
        weights = {k: v / total for k, v in weights.items()}

    ev = sum(float(m["enterprise_value_m"]) * weights[m["method"]] for m in methods)
    equity = ev - inp.valuation.net_debt_m
    return {
        "enterprise_value_m": ev,
        "equity_value_m": equity,
        "value_per_share": equity / inp.valuation.shares_outstanding,
        "weights": weights,
    }


def run_valuation(inp: CyclicalInputs, include_sensitivity: bool = True) -> dict:
    rows = _rows(inp)
    methods = _method_values(inp, rows)
    weighted = _weighted_value(inp, methods)
    normalized_ebitda = _normalized_ebitda(inp, rows)
    current_vs_normalized = inp.cycle.current_price / inp.cycle.normalized_price - 1.0

    output = {
        "company": inp.company,
        "ticker": inp.ticker,
        "valuation_date": inp.valuation_date,
        "commodity": inp.commodity.__dict__,
        "cycle": inp.cycle.__dict__ | {"price_percentile": inp.cycle.price_percentile},
        "rows": list(rows),
        "normalization": {
            "current_phase": inp.cycle.current_phase,
            "current_price": inp.cycle.current_price,
            "normalized_price": inp.cycle.normalized_price,
            "trough_price": inp.cycle.trough_price,
            "peak_price": inp.cycle.peak_price,
            "cycle_price_percentile": inp.cycle.price_percentile,
            "current_vs_normalized_price_pct": current_vs_normalized,
            "normalized_ebitda_m": normalized_ebitda,
        },
        "methods": list(methods),
        "weighted": weighted,
        "cost_curve": list(inp.cost_curve),
        "source_notes": list(inp.source_notes),
    }

    if include_sensitivity:
        output["commodity_price_sensitivity"] = _price_sensitivity(inp)
    return output


def _price_sensitivity(inp: CyclicalInputs) -> list[dict]:
    lo = inp.cycle.trough_price
    hi = inp.cycle.peak_price
    if hi <= lo:
        return []
    points = [lo + (hi - lo) * i / 8 for i in range(9)]
    out = []
    for price in points:
        shifted = inp.with_normalized_price(price)
        val = run_valuation(shifted, include_sensitivity=False)["weighted"]["value_per_share"]
        out.append({
            "normalized_price": price,
            "value_per_share": val,
        })
    return out


def solve_implied_normalized_price(
    inp: CyclicalInputs,
    target_price_per_share: float,
    lo: float | None = None,
    hi: float | None = None,
) -> dict:
    """Solve for the normalized commodity/panel price that matches the stock price."""
    lo = inp.cycle.trough_price if lo is None else lo
    hi = inp.cycle.peak_price if hi is None else hi
    if lo <= 0 or hi <= lo:
        raise ValueError("invalid price bounds for implied commodity price solve.")

    def value_at(price: float) -> float:
        shifted = inp.with_normalized_price(price)
        return run_valuation(shifted, include_sensitivity=False)["weighted"]["value_per_share"]

    v_lo = value_at(lo)
    v_hi = value_at(hi)
    if (v_lo - target_price_per_share) * (v_hi - target_price_per_share) > 0:
        implied = lo if abs(v_lo - target_price_per_share) < abs(v_hi - target_price_per_share) else hi
        achieved = value_at(implied)
        converged = False
    else:
        a, b = lo, hi
        for _ in range(120):
            mid = (a + b) / 2
            v_mid = value_at(mid)
            if v_mid < target_price_per_share:
                a = mid
            else:
                b = mid
        implied = (a + b) / 2
        achieved = value_at(implied)
        converged = abs(achieved - target_price_per_share) <= max(0.01, abs(target_price_per_share) * 0.005)

    return {
        "company": inp.company,
        "ticker": inp.ticker,
        "solve_for": "commodity_price",
        "price": target_price_per_share,
        "base_value": run_valuation(inp, include_sensitivity=False)["weighted"]["value_per_share"],
        "implied_normalized_price": implied,
        "base_normalized_price": inp.cycle.normalized_price,
        "trough_price": lo,
        "peak_price": hi,
        "achieved": achieved,
        "converged": converged,
        "implied_vs_base_pct": implied / inp.cycle.normalized_price - 1.0,
    }


def _round_for_json(obj):
    if isinstance(obj, float):
        return round(obj, 6)
    if isinstance(obj, dict):
        return {k: _round_for_json(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_round_for_json(v) for v in obj]
    return obj


def _main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run cyclical valuation from a cyclical_inputs JSON file.")
    parser.add_argument("cyclical_inputs")
    parser.add_argument("--output", default=None, help="write JSON output to this path")
    parser.add_argument("--json", action="store_true", help="print JSON to stdout")
    args = parser.parse_args(argv)

    inp = load_cyclical_inputs(args.cyclical_inputs)
    result = _round_for_json(run_valuation(inp))
    text = json.dumps(result, indent=2, ensure_ascii=False)

    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.write("\n")
    if args.json or not args.output:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
