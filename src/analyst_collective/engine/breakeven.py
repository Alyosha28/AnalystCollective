"""Breakeven / "what has to be true" two-variable sensitivity table."""

from __future__ import annotations

import argparse
import json

from . import dcf
from .inputs import ValuationInputs, build_declining_growth, load_inputs


def grid(base_inp: ValuationInputs, revenues, margins):
    """Return rows of (revenue, [value/share per margin])."""
    n = base_inp.horizon
    out = []
    for rev in revenues:
        growth = build_declining_growth(base_inp.base_revenue, rev,
                                        base_inp.terminal_growth, n)
        row = []
        for m in margins:
            trial = base_inp.with_(revenue_growth=growth, target_operating_margin=m)
            row.append(dcf.value(trial).value_per_share)
        out.append((rev, row))
    return out


def render(rows, margins, price=None) -> str:
    header = "Year10 Rev \\ Margin |" + "".join(f"{m:>9.0%}" for m in margins)
    lines = ["Breakeven table -- intrinsic value/share", "=" * len(header), header,
             "-" * len(header)]
    for rev, vals in rows:
        cells = []
        for v in vals:
            mark = "*" if (price is not None and v >= price) else " "
            cells.append(f"{v:>8.0f}{mark}")
        lines.append(f"{rev/1000:>16,.0f}B |" + "".join(cells))
    if price is not None:
        lines += ["-" * len(header),
                  f"* = intrinsic value >= price ({price:.0f}); cells WITHOUT a star are "
                  f"where the stock is overvalued."]
    return "\n".join(lines)


def _frange(lo, hi, steps):
    if steps == 1:
        return [lo]
    return [lo + (hi - lo) * i / (steps - 1) for i in range(steps)]


def run_breakeven(
    base_inp: ValuationInputs,
    *,
    price: float | None = None,
    rev_min: float | None = None,
    rev_max: float | None = None,
    rev_steps: int = 8,
    margin_min: float | None = None,
    margin_max: float | None = None,
    margin_steps: int = 6,
) -> dict:
    """Compute a JSON-ready breakeven sensitivity grid around base_inp."""
    base_yN = base_inp.revenue_path()[-1]
    r_min = rev_min if rev_min is not None else base_yN * 0.30
    r_max = rev_max if rev_max is not None else base_yN * 3.00
    m_min = margin_min if margin_min is not None else max(0.01, base_inp.target_operating_margin * 0.50)
    m_max = margin_max if margin_max is not None else min(0.95, base_inp.target_operating_margin * 1.50)

    revenues = _frange(r_min, r_max, rev_steps)
    margins = _frange(m_min, m_max, margin_steps)
    rows = grid(base_inp, revenues, margins)
    return {
        "company": base_inp.company,
        "valuation_date": base_inp.valuation_date,
        "price": price,
        "margins": list(margins),
        "revenues": [rev for rev, _ in rows],
        "grid": [vals for _, vals in rows],
    }


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Two-variable breakeven table.")
    ap.add_argument("assumptions")
    ap.add_argument("--price", type=float, default=None)
    ap.add_argument("--rev-min", type=float, default=None)
    ap.add_argument("--rev-max", type=float, default=None)
    ap.add_argument("--rev-steps", type=int, default=8)
    ap.add_argument("--margin-min", type=float, default=None)
    ap.add_argument("--margin-max", type=float, default=None)
    ap.add_argument("--margin-steps", type=int, default=6)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    base = load_inputs(args.assumptions)
    payload = run_breakeven(
        base,
        price=args.price,
        rev_min=args.rev_min,
        rev_max=args.rev_max,
        rev_steps=args.rev_steps,
        margin_min=args.margin_min,
        margin_max=args.margin_max,
        margin_steps=args.margin_steps,
    )
    if args.json:
        print(json.dumps(payload, indent=2))
        return 0
    rows = list(zip(payload["revenues"], payload["grid"]))
    print(render(rows, payload["margins"], price=args.price))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
