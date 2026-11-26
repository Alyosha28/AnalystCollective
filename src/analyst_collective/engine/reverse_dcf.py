"""Reverse DCF / expectations investing (Mauboussin style)."""

from __future__ import annotations

import argparse
import json

from . import cyclical, dcf
from .inputs import ValuationInputs, build_declining_growth, load_inputs


SOLVABLE = ("terminal_revenue", "target_operating_margin",
            "sales_to_capital", "cost_of_capital_initial", "commodity_price")


def _value_given(base_inp: ValuationInputs, variable: str, x: float) -> float:
    if variable == "terminal_revenue":
        growth = build_declining_growth(base_inp.base_revenue, x,
                                        base_inp.terminal_growth, base_inp.horizon)
        inp = base_inp.with_(revenue_growth=growth)
    elif variable == "cost_of_capital_initial":
        inp = base_inp.with_(cost_of_capital_initial=x,
                             cost_of_capital_terminal=min(base_inp.cost_of_capital_terminal, x))
    else:
        inp = base_inp.with_(**{variable: x})
    return dcf.value(inp).value_per_share


def solve(base_inp: ValuationInputs, price: float, variable: str, lo: float, hi: float,
          monotonic_up: bool = True) -> float:
    """Bisection for the value of `variable` that makes intrinsic value == price."""
    v_lo = _value_given(base_inp, variable, lo)
    v_hi = _value_given(base_inp, variable, hi)
    if (v_lo - price) * (v_hi - price) > 0:
        return lo if abs(v_lo - price) < abs(v_hi - price) else hi
    for _ in range(200):
        mid = (lo + hi) / 2
        v = _value_given(base_inp, variable, mid)
        higher = (v < price) == monotonic_up
        lo, hi = (mid, hi) if higher else (lo, mid)
    return (lo + hi) / 2


def _bounds(variable: str, base_inp: ValuationInputs):
    """Return (lo, hi, monotonic_up) for each solvable variable."""
    return {
        "terminal_revenue": (base_inp.base_revenue, 3_000_000.0, True),
        "target_operating_margin": (0.01, 0.95, True),
        "sales_to_capital": (0.30, 5.0, True),
        "cost_of_capital_initial": (base_inp.cost_of_capital_terminal, 0.40, False),
    }[variable]


def solve_driver(base_inp: ValuationInputs, price: float, solve_for: str = "terminal_revenue") -> dict:
    """Solve for the implied driver value matching `price` and return a JSON-ready dict."""
    base_value = dcf.value(base_inp).value_per_share
    lo, hi, monotonic_up = _bounds(solve_for, base_inp)
    implied = solve(base_inp, price, solve_for, lo, hi, monotonic_up=monotonic_up)
    achieved = _value_given(base_inp, solve_for, implied)
    converged = abs(achieved - price) <= 0.01 * price
    return {
        "company": base_inp.company,
        "valuation_date": base_inp.valuation_date,
        "solve_for": solve_for,
        "price": price,
        "base_value": base_value,
        "implied": implied,
        "achieved": achieved,
        "converged": converged,
    }


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Reverse DCF: solve for price-implied expectations.")
    ap.add_argument("assumptions")
    ap.add_argument("--price", type=float, required=True)
    ap.add_argument("--solve-for", choices=SOLVABLE, default="terminal_revenue")
    ap.add_argument(
        "--cyclical-inputs",
        default=None,
        help="cyclical_inputs JSON; required when --solve-for commodity_price",
    )
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.solve_for == "commodity_price":
        if not args.cyclical_inputs:
            raise SystemExit("--cyclical-inputs is required when --solve-for commodity_price")
        cyc = cyclical.load_cyclical_inputs(args.cyclical_inputs)
        result = cyclical.solve_implied_normalized_price(cyc, args.price)
        if args.json:
            print(json.dumps(result, indent=2))
            return 0
        print(f"Reverse cyclical DCF for {result['company']}")
        print("-" * 56)
        print(f"Base cyclical value/share:       {result['base_value']:>10.2f}")
        print(f"Market price:                    {result['price']:>10.2f}")
        print("Solving for: normalized commodity / cycle price")
        print("-" * 56)
        if not result["converged"]:
            direction = "below" if result["achieved"] < args.price else "above"
            print("NO SOLUTION within trough/peak bounds.")
            print(
                f"  Nearest deck is {result['implied_normalized_price']:,.2f}; "
                f"value/share is {result['achieved']:.2f}, still {direction} price."
            )
            return 0
        print(f"Price-implied normalized price: {result['implied_normalized_price']:>10,.2f}")
        print(f"  vs base normalized price:     {result['base_normalized_price']:>10,.2f} ({result['implied_vs_base_pct']:>+.1%})")
        print(f"Cycle band:                      {result['trough_price']:,.2f} - {result['peak_price']:,.2f}")
        return 0

    base = load_inputs(args.assumptions)
    payload = solve_driver(base, args.price, args.solve_for)
    if args.json:
        print(json.dumps(payload, indent=2))
        return 0

    base_value = payload["base_value"]
    implied = payload["implied"]
    achieved = payload["achieved"]
    converged = payload["converged"]

    print(f"Reverse DCF for {base.company}")
    print("-" * 56)
    print(f"Base-case intrinsic value/share: {base_value:>10.2f}")
    print(f"Market price:                    {args.price:>10.2f}")
    print(f"Solving for: {args.solve_for}")
    print("-" * 56)
    if not converged:
        direction = "below" if achieved < args.price else "above"
        print(f"NO SOLUTION within plausible bounds for '{args.solve_for}'.")
        print(f"  Even at the extreme ({args.solve_for} = {implied:.4g}), intrinsic value")
        print(f"  tops out at {achieved:.2f}, still {direction} the {args.price:.0f} price.")
        return 0
    if args.solve_for == "terminal_revenue":
        cagr = (implied / base.base_revenue) ** (1 / base.horizon) - 1
        base_y10 = base.revenue_path()[-1]
        print(f"Price-implied year-{base.horizon} revenue: {implied:>12,.0f} $M ({implied/1000:,.0f}B)")
        print(f"  vs base-case year-{base.horizon} revenue: {base_y10:>9,.0f} $M ({base_y10/1000:,.0f}B)")
        print(f"Implied {base.horizon}-yr revenue CAGR:  {cagr:>10.1%}")
        print(f"Implied uplift over base case:   {implied/base_y10 - 1:>10.1%}")
    elif args.solve_for == "target_operating_margin":
        print(f"Price-implied target operating margin: {implied:>8.1%}")
        print(f"  vs base-case target margin:          {base.target_operating_margin:>8.1%}")
    elif args.solve_for == "sales_to_capital":
        print(f"Price-implied sales-to-capital: {implied:>10.2f}")
        print(f"  vs base case:                 {base.sales_to_capital:>10.2f}")
    else:
        print(f"Price-implied initial cost of capital: {implied:>8.2%}")
        print(f"  vs base case:                        {base.cost_of_capital_initial:>8.2%}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
