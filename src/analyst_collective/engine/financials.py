"""Intrinsic equity valuation for FINANCIALS (banks, insurers, lenders)."""

from __future__ import annotations

import json
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass(frozen=True)
class FinancialInputs:
    company: str
    valuation_date: str
    book_value_equity: float
    shares_outstanding: float

    base_roe: float
    target_roe: float
    roe_convergence_year: int

    payout_ratio: float
    cost_of_equity_initial: float
    cost_of_equity_terminal: float
    coe_glide_start_year: int
    coe_glide_end_year: int

    horizon: int
    terminal_growth: float
    terminal_roe: float

    failure_probability: float = 0.0
    failure_value_per_share: float = 0.0
    price: Optional[float] = None
    _notes: tuple = field(default_factory=tuple)

    def __post_init__(self):
        if self.shares_outstanding <= 0:
            raise ValueError("shares_outstanding must be positive.")
        if self.horizon < 1:
            raise ValueError("horizon must be >= 1.")
        if self.terminal_growth < 0:
            raise ValueError("terminal_growth must be >= 0.")
        if self.cost_of_equity_terminal <= self.terminal_growth:
            raise ValueError(
                f"terminal cost of equity ({self.cost_of_equity_terminal}) must "
                f"exceed terminal growth ({self.terminal_growth}).")
        if self.terminal_roe <= self.terminal_growth:
            raise ValueError(
                f"terminal_roe ({self.terminal_roe}) must exceed terminal_growth "
                f"({self.terminal_growth}); otherwise the implied sustainable dividend "
                f"(ROE - g) * BV is non-positive and the DDM terminal value collapses.")
        if not (0.0 <= self.payout_ratio <= 1.0):
            raise ValueError("payout_ratio must be in [0, 1].")
        if self.roe_convergence_year < 1:
            raise ValueError("roe_convergence_year must be >= 1.")
        if self.coe_glide_start_year < 1:
            raise ValueError("coe_glide_start_year must be >= 1.")
        if self.coe_glide_end_year <= self.coe_glide_start_year:
            raise ValueError(
                f"coe_glide_end_year ({self.coe_glide_end_year}) must exceed "
                f"coe_glide_start_year ({self.coe_glide_start_year}); otherwise "
                f"the CoE path degenerates to a step function instead of a glide.")


def _glide(base, target, conv_year, n):
    cy = max(1, conv_year)
    return [target if t >= cy else base + (target - base) * (t / cy)
            for t in range(1, n + 1)]


def _coe_path(inp):
    ci, ct = inp.cost_of_equity_initial, inp.cost_of_equity_terminal
    s, e = inp.coe_glide_start_year, inp.coe_glide_end_year
    out = []
    for t in range(1, inp.horizon + 1):
        if t <= s:
            out.append(ci)
        elif t >= e:
            out.append(ct)
        else:
            out.append(ci + (ct - ci) * ((t - s) / (e - s)))
    return out


@dataclass(frozen=True)
class FinancialResult:
    company: str
    valuation_date: str
    rows: tuple
    book_value: float
    pv_residual_income: float
    pv_terminal_value: float
    equity_value: float
    value_per_share: float
    going_concern_value_per_share: float
    implied_price_to_book: float
    terminal_pct_of_value: float
    ddm_value_per_share: float

    def summary(self) -> str:
        lines = [
            f"Financial (excess-return) valuation: {self.company}  (as of {self.valuation_date})",
            "-" * 70,
            f"{'Yr':>3} {'BV(open)':>12} {'ROE':>7} {'Ke':>7} {'NetInc':>11} "
            f"{'ResidInc':>11} {'PV(RI)':>11}",
        ]
        for r in self.rows:
            lines.append(
                f"{r['year']:>3} {r['bv_open']:>12,.0f} {r['roe']:>7.1%} {r['coe']:>7.2%} "
                f"{r['net_income']:>11,.0f} {r['residual_income']:>11,.0f} {r['pv_ri']:>11,.0f}")
        lines += [
            "-" * 70,
            f"Opening book value of equity:      {self.book_value:>15,.0f} $M",
            f"PV of excess returns (explicit):   {self.pv_residual_income:>15,.0f} $M",
            f"PV of terminal excess return:      {self.pv_terminal_value:>15,.0f} $M "
            f"({self.terminal_pct_of_value:.0%} of value above book)",
            f"Equity value:                      {self.equity_value:>15,.0f} $M",
            f"Implied price / book:              {self.implied_price_to_book:>15.2f} x",
            "=" * 70,
            f"VALUE PER SHARE (excess-return):   {self.value_per_share:>15,.2f}",
            f"Cross-check, two-stage DDM:        {self.ddm_value_per_share:>15,.2f}",
        ]
        return "\n".join(lines)


def value(inp: FinancialInputs) -> FinancialResult:
    roes = _glide(inp.base_roe, inp.target_roe, inp.roe_convergence_year, inp.horizon)
    coes = _coe_path(inp)
    n = inp.horizon

    bv_open = inp.book_value_equity
    rows = []
    pv_ri_sum = 0.0
    pv_div_sum = 0.0
    cumulative_df = 1.0
    for t in range(1, n + 1):
        roe = roes[t - 1]
        coe = coes[t - 1]
        net_income = roe * bv_open
        residual_income = (roe - coe) * bv_open
        dividend = inp.payout_ratio * net_income
        cumulative_df *= 1.0 / (1.0 + coe)
        pv_ri_sum += residual_income * cumulative_df
        pv_div_sum += dividend * cumulative_df
        rows.append({
            "year": t, "bv_open": bv_open, "roe": roe, "coe": coe,
            "net_income": net_income, "residual_income": residual_income,
            "dividend": dividend, "pv_ri": residual_income * cumulative_df,
        })
        bv_open = bv_open + net_income * (1.0 - inp.payout_ratio)

    bv_n = bv_open
    g = inp.terminal_growth
    ct = inp.cost_of_equity_terminal

    ri_terminal = (inp.terminal_roe - ct) * bv_n
    tv_ri = ri_terminal / (ct - g)
    pv_tv_ri = tv_ri * cumulative_df

    equity = inp.book_value_equity + pv_ri_sum + pv_tv_ri
    going_concern_ps = equity / inp.shares_outstanding

    div_terminal = (inp.terminal_roe - g) * bv_n
    tv_div = div_terminal / (ct - g)
    ddm_equity = pv_div_sum + tv_div * cumulative_df
    ddm_ps = ddm_equity / inp.shares_outstanding

    p = inp.failure_probability
    vps = (1.0 - p) * going_concern_ps + p * inp.failure_value_per_share

    value_above_book = pv_ri_sum + pv_tv_ri
    return FinancialResult(
        company=inp.company,
        valuation_date=inp.valuation_date,
        rows=tuple(rows),
        book_value=inp.book_value_equity,
        pv_residual_income=pv_ri_sum,
        pv_terminal_value=pv_tv_ri,
        equity_value=equity,
        value_per_share=vps,
        going_concern_value_per_share=going_concern_ps,
        implied_price_to_book=equity / inp.book_value_equity,
        terminal_pct_of_value=(pv_tv_ri / value_above_book if value_above_book else float("nan")),
        ddm_value_per_share=ddm_ps,
    )


def result_to_dict(result: FinancialResult, *, price: float | None = None) -> dict:
    """Serialize FinancialResult to a JSON-safe dictionary."""
    rim_ddm_diff_pct = (
        abs(result.going_concern_value_per_share - result.ddm_value_per_share)
        / result.ddm_value_per_share
        if result.ddm_value_per_share
        else 0.0
    )
    term_pct = result.terminal_pct_of_value if math.isfinite(result.terminal_pct_of_value) else None
    return {
        "company": result.company,
        "valuation_date": result.valuation_date,
        "value_per_share": result.value_per_share,
        "going_concern_value_per_share": result.going_concern_value_per_share,
        "ddm_value_per_share": result.ddm_value_per_share,
        "rim_ddm_diff_pct": rim_ddm_diff_pct,
        "equity_value": result.equity_value,
        "book_value": result.book_value,
        "pv_residual_income": result.pv_residual_income,
        "pv_terminal_value": result.pv_terminal_value,
        "implied_price_to_book": result.implied_price_to_book,
        "terminal_pct_of_value": term_pct,
        "price": price,
        "rows": list(result.rows),
    }


def _tuplify(raw: dict) -> dict:
    out = {k: v for k, v in raw.items() if not k.startswith("_") or k == "_notes"}
    if "_notes" in out and out["_notes"] is not None:
        out["_notes"] = tuple(out["_notes"])
    return out


def inputs_from_dict(raw: dict) -> FinancialInputs:
    return FinancialInputs(**_tuplify(raw))


def load_inputs(path: str | Path) -> FinancialInputs:
    with open(path, "r", encoding="utf-8") as fh:
        raw = json.load(fh)
    return FinancialInputs(**_tuplify(raw))


def _main(argv) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 1
    inp = load_inputs(argv[1])
    result = value(inp)
    if "--json" in argv:
        payload = result_to_dict(result, price=inp.price)
        payload.pop("rows", None)
        print(json.dumps(payload, indent=2, allow_nan=False))
        return 0
    print(result.summary())
    if inp.price:
        gap = result.value_per_share / inp.price - 1.0
        print(f"Price:                             {inp.price:>15,.2f}  "
              f"(value implies {gap:+.0%})")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv))
