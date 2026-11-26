"""Management credibility assessment and DCF adjustment framework."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .inputs import ValuationInputs, inputs_from_dict


_W_REVENUE = 0.35
_W_MARGIN = 0.25
_W_TIMING = 0.20
_W_CAP_ALLOC = 0.20

_CAP_ALLOC_MAP: dict[str, float] = {
    "excellent": 1.00,
    "good": 0.80,
    "neutral": 0.60,
    "poor": 0.30,
    "destructive": 0.00,
}

_ACCURACY_MIN = 0.0
_ACCURACY_MAX = 1.0

_ADJUSTMENT_BANDS: list[tuple[tuple[float, float], dict]] = [
    ((0.80, 1.00), dict(failure_probability_mult=1.00, margin_convergence_delay=0,
                        growth_discount=0.00, reasoning="High credibility: no adjustment.")),
    ((0.60, 0.80), dict(failure_probability_mult=1.20, margin_convergence_delay=1,
                        growth_discount=0.02, reasoning="Mild concerns: small haircuts.")),
    ((0.40, 0.60), dict(failure_probability_mult=1.50, margin_convergence_delay=2,
                        growth_discount=0.05, reasoning="Moderate concerns: meaningful haircuts.")),
    ((0.20, 0.40), dict(failure_probability_mult=2.00, margin_convergence_delay=3,
                        growth_discount=0.10, reasoning="Significant concerns: large haircuts.")),
    ((0.00, 0.20), dict(failure_probability_mult=3.00, margin_convergence_delay=5,
                        growth_discount=0.15, reasoning="Severe concerns: punitive haircuts.")),
]


@dataclass(frozen=True)
class GuidanceRecord:
    period: str
    metric: str
    guided_value: float
    actual_value: float
    deviation_pct: float = 0.0

    def __post_init__(self):
        if self.guided_value == 0.0:
            dev = 0.0 if self.actual_value == 0.0 else -1.0
        else:
            dev = (self.actual_value - self.guided_value) / abs(self.guided_value)
        object.__setattr__(self, "deviation_pct", round(dev, 6))


@dataclass(frozen=True)
class CredibilityScore:
    company: str
    records: tuple
    revenue_accuracy: float
    margin_accuracy: float
    timing_accuracy: float
    capital_allocation_grade: str
    capital_allocation_score: float
    overall_score: float


@dataclass(frozen=True)
class AdjustmentFactors:
    failure_probability_mult: float
    margin_convergence_delay: int
    growth_discount: float
    reasoning: str


def _categorize_record(record: GuidanceRecord) -> str:
    m = record.metric.lower()
    if "revenue" in m or "sales" in m or "topline" in m or "top_line" in m:
        return "revenue"
    if "margin" in m or "ebit" in m or "ebitda" in m or "profit" in m or "eps" in m:
        return "margin"
    return "timing"


def _accuracy_from_deviations(deviations: list[float]) -> float:
    if not deviations:
        return 0.5
    mae = sum(abs(d) for d in deviations) / len(deviations)
    return max(_ACCURACY_MIN, min(_ACCURACY_MAX, 1.0 - mae))


def compute_credibility(
    records: tuple | list,
    cap_allocation: str = "neutral",
    company: str = "",
) -> CredibilityScore:
    parsed: list[GuidanceRecord] = []
    for r in records:
        if isinstance(r, GuidanceRecord):
            parsed.append(r)
        elif isinstance(r, dict):
            parsed.append(GuidanceRecord(**r))
        else:
            raise TypeError(f"Expected GuidanceRecord or dict, got {type(r).__name__}")

    cap_grade = cap_allocation.lower()
    if cap_grade not in _CAP_ALLOC_MAP:
        raise ValueError(
            f"capital_allocation must be one of {sorted(_CAP_ALLOC_MAP.keys())}, "
            f"got '{cap_allocation}'"
        )
    cap_score = _CAP_ALLOC_MAP[cap_grade]

    buckets: dict[str, list[float]] = {"revenue": [], "margin": [], "timing": []}
    for rec in parsed:
        cat = _categorize_record(rec)
        buckets[cat].append(rec.deviation_pct)

    revenue_acc = _accuracy_from_deviations(buckets["revenue"])
    margin_acc = _accuracy_from_deviations(buckets["margin"])
    timing_acc = _accuracy_from_deviations(buckets["timing"])

    overall = round(
        _W_REVENUE * revenue_acc
        + _W_MARGIN * margin_acc
        + _W_TIMING * timing_acc
        + _W_CAP_ALLOC * cap_score,
        6,
    )

    return CredibilityScore(
        company=company,
        records=tuple(parsed),
        revenue_accuracy=round(revenue_acc, 6),
        margin_accuracy=round(margin_acc, 6),
        timing_accuracy=round(timing_acc, 6),
        capital_allocation_grade=cap_grade,
        capital_allocation_score=cap_score,
        overall_score=overall,
    )


def credibility_to_adjustments(score: CredibilityScore) -> AdjustmentFactors:
    s = score.overall_score
    for (lo, hi), kwargs in _ADJUSTMENT_BANDS:
        if lo <= s <= hi or (s >= lo and hi == 1.0 and s <= hi):
            return AdjustmentFactors(**kwargs)
    return AdjustmentFactors(
        failure_probability_mult=3.0,
        margin_convergence_delay=5,
        growth_discount=0.15,
        reasoning="Fallback: score out of expected range, applying severe adjustments.",
    )


def apply_adjustments(
    inp: ValuationInputs,
    adj: AdjustmentFactors,
) -> ValuationInputs:
    new_fail = min(0.99, inp.failure_probability * adj.failure_probability_mult)
    new_margin_conv = inp.margin_convergence_year + adj.margin_convergence_delay
    new_growth = tuple(max(0.0, g - adj.growth_discount) for g in inp.revenue_growth)

    coc_premium = 0.5 * adj.growth_discount
    new_coc_init = inp.cost_of_capital_initial + coc_premium
    new_coc_term = inp.cost_of_capital_terminal + coc_premium

    return inp.with_(
        failure_probability=new_fail,
        margin_convergence_year=new_margin_conv,
        revenue_growth=new_growth,
        cost_of_capital_initial=new_coc_init,
        cost_of_capital_terminal=new_coc_term,
    )


def _score_to_dict(score: CredibilityScore) -> dict:
    return {
        "company": score.company,
        "revenue_accuracy": score.revenue_accuracy,
        "margin_accuracy": score.margin_accuracy,
        "timing_accuracy": score.timing_accuracy,
        "capital_allocation_grade": score.capital_allocation_grade,
        "capital_allocation_score": score.capital_allocation_score,
        "overall_score": score.overall_score,
        "n_records": len(score.records),
        "record_deviations": [
            {"period": r.period, "metric": r.metric, "deviation_pct": r.deviation_pct}
            for r in score.records
        ],
    }


def _adjustments_to_dict(adj: AdjustmentFactors) -> dict:
    return {
        "failure_probability_mult": adj.failure_probability_mult,
        "margin_convergence_delay": adj.margin_convergence_delay,
        "growth_discount": adj.growth_discount,
        "reasoning": adj.reasoning,
    }


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Management credibility assessment and DCF adjustments.",
    )
    p.add_argument("--records", required=True, type=Path)
    p.add_argument("--assumptions", type=Path, default=None)
    p.add_argument("--company", default="")
    p.add_argument(
        "--cap-allocation",
        default="neutral",
        choices=sorted(_CAP_ALLOC_MAP.keys()),
    )
    p.add_argument("--output", type=Path, default=None)
    return p


def _load_records(path: Path) -> list[dict]:
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, list):
        raise ValueError(f"Records file must contain a JSON array, got {type(data).__name__}")
    return data


def main(argv: Optional[list[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        raw_records = _load_records(args.records)
    except (FileNotFoundError, json.JSONDecodeError, ValueError) as exc:
        print(f"Error loading records: {exc}", file=sys.stderr)
        return 1

    try:
        score = compute_credibility(
            records=raw_records,
            cap_allocation=args.cap_allocation,
            company=args.company,
        )
    except (ValueError, TypeError) as exc:
        print(f"Error computing credibility: {exc}", file=sys.stderr)
        return 1

    adjustments = credibility_to_adjustments(score)
    score_data = _score_to_dict(score)
    adj_data = _adjustments_to_dict(adjustments)

    print(json.dumps({"credibility": score_data, "adjustments": adj_data}, indent=2))

    if args.assumptions:
        try:
            inp = inputs_from_dict(
                json.loads(args.assumptions.read_text(encoding="utf-8"))
            )
        except Exception as exc:
            print(f"Error loading assumptions: {exc}", file=sys.stderr)
            return 1

        adjusted = apply_adjustments(inp, adjustments)
        adjusted_json = {
            "original": inp.to_dict(),
            "adjusted": adjusted.to_dict(),
            "adjustment_reasoning": adj_data["reasoning"],
        }
        print("\n--- Adjusted Valuation Inputs ---")
        print(json.dumps(adjusted_json, indent=2, default=str))

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps({"credibility": score_data, "adjustments": adj_data}, indent=2),
            encoding="utf-8",
        )

    return 0


if __name__ == "__main__":
    sys.exit(main())
