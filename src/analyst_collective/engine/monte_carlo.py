"""Monte Carlo simulation over the five core value drivers."""

from __future__ import annotations

import argparse
import json
import math
import random

from . import dcf
from .inputs import build_declining_growth, load_inputs


DEFAULT_DISTRIBUTIONS = {}

MOS_DISPERSION_K = 0.5
MOS_FLOOR = 0.15
MOS_CEIL = 0.50


def _sample(rng, spec):
    kind = spec[0]
    if kind == "triangular":
        _, lo, mode, hi = spec
        return rng.triangular(lo, hi, mode)
    if kind == "lognormal":
        _, median, sigma = spec
        return rng.lognormvariate(math.log(median), sigma)
    raise ValueError(f"unknown distribution type: {kind}")


def _percentile(sorted_vals, q):
    if not sorted_vals:
        return float("nan")
    idx = q * (len(sorted_vals) - 1)
    lo = int(idx)
    frac = idx - lo
    if lo + 1 < len(sorted_vals):
        return sorted_vals[lo] * (1 - frac) + sorted_vals[lo + 1] * frac
    return sorted_vals[lo]


def mos_band(values):
    """Margin-of-safety buy-band derived from the simulated distribution."""
    median = _percentile(values, 0.50)
    p10 = _percentile(values, 0.10)
    p90 = _percentile(values, 0.90)
    dispersion = (p90 - p10) / median if median else float("nan")
    mos = max(MOS_FLOOR, min(MOS_CEIL, MOS_DISPERSION_K * dispersion))
    return {
        "median": median,
        "dispersion": dispersion,
        "mos": mos,
        "buy_below": median * (1.0 - mos),
        "rich_above": median * (1.0 + mos),
    }


def json_summary(values, price=None, metadata=None) -> dict:
    """Machine-readable summary for charts and programmatic consumers."""
    n = len(values)
    pcts = {str(int(q * 100)): _percentile(values, q)
            for q in (0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95, 0.99)}
    out = {
        "trials": n,
        "mean": sum(values) / n,
        "median": _percentile(values, 0.50),
        "min": values[0],
        "max": values[-1],
        "percentiles": pcts,
        "mos_band": mos_band(values),
        "values": values,
    }
    if price is not None:
        out["price"] = price
        out["price_percentile"] = sum(1 for v in values if v <= price) / n
        out["p_value_ge_price"] = sum(1 for v in values if v >= price) / n
    if metadata is not None:
        out["simulation"] = metadata
    return out


def simulate(base_inp, trials=20000, seed=42, distributions=None, return_metadata=False):
    """Run Monte Carlo simulation around base_inp."""
    rng = random.Random(seed)
    merge = distributions or {}
    d = {**DEFAULT_DISTRIBUTIONS, **merge}
    n = base_inp.horizon
    trial_base_revenue = (
        sum(segment.base_revenue for segment in base_inp.segments)
        if base_inp.segments else base_inp.base_revenue
    )

    if "terminal_revenue" not in merge:
        base_yN_rev = base_inp.revenue_path()[-1]
        if base_yN_rev > 0:
            d["terminal_revenue"] = ("lognormal", base_yN_rev, 0.33)
    if "cost_of_capital_initial" not in merge:
        base_coc = base_inp.cost_of_capital_initial
        lo = max(0.02, base_coc * 0.72)
        hi = min(0.50, base_coc * 1.23)
        d["cost_of_capital_initial"] = ("triangular", lo, base_coc, hi)
    if "target_operating_margin" not in merge:
        base_margin = base_inp.target_operating_margin
        spread = max(0.05, abs(base_margin) * 0.50)
        lo = max(-0.95, base_margin - spread)
        hi = min(0.95, base_margin + spread)
        d["target_operating_margin"] = ("triangular", lo, base_margin, hi)
    if "sales_to_capital" not in merge:
        base_s2c = base_inp.sales_to_capital
        if base_s2c > 0:
            lo = max(0.10, base_s2c * 0.50)
            hi = min(5.0, base_s2c * 1.67)
            d["sales_to_capital"] = ("triangular", lo, base_s2c, hi)
    if "terminal_growth" not in merge:
        base_g = base_inp.terminal_growth
        if base_g > 0:
            lo = max(0.0, base_g * 0.65)
            hi = min(0.06, base_g * 1.17)
            d["terminal_growth"] = ("triangular", lo, base_g, hi)
        else:
            d["terminal_growth"] = None

    values, skipped = [], 0
    for _ in range(trials):
        rev_y10 = _sample(rng, d["terminal_revenue"])
        margin = _sample(rng, d["target_operating_margin"])
        s2c = _sample(rng, d["sales_to_capital"])
        coc = _sample(rng, d["cost_of_capital_initial"])

        if d.get("terminal_growth") is not None:
            g_term = _sample(rng, d["terminal_growth"])
            g_term = max(0.0, min(g_term,
                                  base_inp.cost_of_capital_terminal - 0.0001,
                                  base_inp.terminal_roc - 0.0001))
        else:
            g_term = base_inp.terminal_growth

        growth = build_declining_growth(trial_base_revenue, rev_y10,
                                         g_term, n)
        coc_term = max(g_term + 0.005,
                       base_inp.cost_of_capital_terminal)
        try:
            trial = base_inp.with_(
                base_revenue=trial_base_revenue,
                revenue_growth=growth,
                segments=(),
                target_operating_margin=margin,
                sales_to_capital=s2c,
                cost_of_capital_initial=coc,
                cost_of_capital_terminal=coc_term,
                terminal_growth=g_term,
            )
            values.append(dcf.value(trial).value_per_share)
        except ValueError:
            skipped += 1
    values.sort()
    if return_metadata:
        metadata = {
            "seed": seed,
            "trials_requested": trials,
            "trials_accepted": len(values),
            "trials_skipped": skipped,
            "distributions": {
                key: (list(spec) if isinstance(spec, tuple) else spec)
                for key, spec in d.items()
            },
            "segmented_base_collapsed_to_aggregate": bool(base_inp.segments),
        }
        return values, skipped, metadata
    return values, skipped


def report(values, price=None) -> str:
    n = len(values)
    mean = sum(values) / n
    median = _percentile(values, 0.5)
    lines = [
        f"Monte Carlo: {n:,} trials",
        "-" * 48,
        f"Mean value/share:   {mean:>10.2f}",
        f"Median value/share: {median:>10.2f}",
        f"Min / Max:          {values[0]:>10.2f} / {values[-1]:.2f}",
        "",
        "Percentiles of intrinsic value/share:",
    ]
    for q in (0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95, 0.99):
        lines.append(f"  {int(q*100):>3d}th: {_percentile(values, q):>10.2f}")
    band = mos_band(values)
    lines += [
        "",
        f"Margin-of-safety buy-band  (MoS {band['mos']:.0%}, widens with dispersion):",
        f"  Accumulate below: {band['buy_below']:>10.2f}",
        f"  Fair (median):    {band['median']:>10.2f}",
        f"  Rich above:       {band['rich_above']:>10.2f}",
    ]
    if price is not None:
        above = sum(1 for v in values if v >= price) / n
        pctile = sum(1 for v in values if v <= price) / n
        lines += [
            "",
            f"Current price:                 {price:>10.2f}",
            f"P(intrinsic value >= price):   {above:>9.1%}",
            f"Price sits at the {pctile:.0%} percentile of the value distribution",
            "  -> " + ("price is in the optimistic tail (likely OVERVALUED)"
                       if pctile >= 0.80 else
                       "price is within the plausible value range"),
        ]
    return "\n".join(lines)


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Monte Carlo intrinsic-value simulation.")
    ap.add_argument("assumptions", help="path to assumptions JSON")
    ap.add_argument("--price", type=float, default=None, help="current market price")
    ap.add_argument("--trials", type=int, default=20000)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    base = load_inputs(args.assumptions)
    values, skipped, metadata = simulate(
        base,
        trials=args.trials,
        seed=args.seed,
        return_metadata=True,
    )
    if args.json:
        payload = json_summary(values, price=args.price, metadata=metadata)
        payload.update({
            "company": base.company,
            "valuation_date": base.valuation_date,
        })
        print(json.dumps(payload, indent=2))
        return 0
    print(report(values, price=args.price))
    if skipped:
        print(f"\nNote: {skipped:,} of {args.trials:,} trials were dropped as "
              f"economically invalid (terminal CoC <= terminal growth).")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
