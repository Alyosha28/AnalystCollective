"""Build industry memory JSON from valuation outputs and load S2C benchmarks."""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Union

from .inputs import load_inputs


S2C_CACHE_PATH = Path(__file__).resolve().parent / "industry_s2c_cache.json"


def load_s2c_cache(path: Path | None = None) -> dict:
    """Load the bundled industry sales-to-capital fallback cache JSON."""
    target = Path(path) if path is not None else S2C_CACHE_PATH
    with open(target, "r", encoding="utf-8") as fh:
        return json.load(fh)


def get_industry_s2c(industry: str, path: Path | None = None) -> Optional[float]:
    """Look up an industry sales-to-capital ratio from the bundled cache."""
    cache = load_s2c_cache(path)
    industries = cache.get("industries", {})
    val = industries.get(industry)
    return float(val) if val is not None else None


def _memory_dir() -> Path:
    """Return the industry_insights directory (relative to cwd)."""
    return Path.cwd() / "industry_insights"


@dataclass(frozen=True)
class IndustryMemory:
    """Frozen snapshot of industry-level valuation benchmarks and context."""

    sector: str
    last_updated: str
    lifecycle_stage: str
    lifecycle_signals: tuple
    key_competitors: tuple
    margin_benchmarks: dict
    s2c_benchmarks: dict
    growth_benchmarks: dict
    valuation_snapshots: tuple

    def to_dict(self) -> dict:
        return asdict(self)

    def to_json(self, path: str | Path) -> None:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(self.to_dict(), fh, indent=2, ensure_ascii=False)
            fh.write("\n")


def _from_dict(raw: dict) -> IndustryMemory:
    return IndustryMemory(
        sector=raw["sector"],
        last_updated=raw["last_updated"],
        lifecycle_stage=raw["lifecycle_stage"],
        lifecycle_signals=tuple(raw.get("lifecycle_signals", [])),
        key_competitors=tuple(raw.get("key_competitors", [])),
        margin_benchmarks=raw.get("margin_benchmarks", {}),
        s2c_benchmarks=raw.get("s2c_benchmarks", {}),
        growth_benchmarks=raw.get("growth_benchmarks", {}),
        valuation_snapshots=tuple(raw.get("valuation_snapshots", [])),
    )


def _infer_lifecycle_stage(
    growth_rates: tuple,
    base_margin: float,
    target_margin: float,
    margin_convergence_year: int,
    horizon: int,
) -> str:
    avg_growth = sum(growth_rates) / len(growth_rates) if growth_rates else 0.0
    margin_gap = target_margin - base_margin

    if avg_growth > 0.20 and margin_gap > 0.05:
        return "hypergrowth"
    if avg_growth > 0.15:
        return "growth"
    if avg_growth > 0.05:
        return "mature_growth"
    if base_margin < 0.05 and target_margin > 0.10:
        return "turnaround"
    if avg_growth > 0.02:
        return "mature"
    if avg_growth <= 0.02 and margin_gap <= 0.02:
        return "declining"
    return "mature"


def _infer_lifecycle_signals(inp) -> tuple:
    signals: list[str] = []
    avg_growth = (
        sum(inp.revenue_growth) / len(inp.revenue_growth)
        if inp.revenue_growth
        else 0.0
    )

    if avg_growth > 0.20:
        signals.append("revenue_growth_exceeds_20pct")
    elif avg_growth > 0.10:
        signals.append("double_digit_growth")
    else:
        signals.append("single_digit_growth")

    margin_gap = inp.target_operating_margin - inp.base_operating_margin
    if margin_gap > 0.10:
        signals.append("significant_margin_expansion_expected")
    elif margin_gap > 0.03:
        signals.append("moderate_margin_improvement")

    if inp.sales_to_capital < 1.0:
        signals.append("capital_intensive")
    elif inp.sales_to_capital > 3.0:
        signals.append("asset_light")

    if inp.cost_of_capital_initial > 0.12:
        signals.append("high_risk_premium")

    if inp.terminal_growth > 0.03:
        signals.append("above_average_terminal_growth")

    return tuple(signals)


def _margin_benchmarks(inp) -> dict:
    return {
        "base_operating_margin": round(inp.base_operating_margin, 4),
        "target_operating_margin": round(inp.target_operating_margin, 4),
        "margin_convergence_years": inp.margin_convergence_year,
    }


def _s2c_benchmarks(inp) -> dict:
    s2c = inp.sales_to_capital
    return {
        "sales_to_capital": round(s2c, 4),
        "implied_reinvestment_rate": (
            round(1.0 / s2c, 4) if s2c > 0 else None
        ),
    }


def _growth_benchmarks(inp) -> dict:
    avg_growth = (
        sum(inp.revenue_growth) / len(inp.revenue_growth)
        if inp.revenue_growth
        else 0.0
    )
    return {
        "avg_revenue_growth": round(avg_growth, 4),
        "growth_rates": tuple(round(g, 4) for g in inp.revenue_growth),
        "forecast_horizon": inp.horizon,
        "terminal_growth": round(inp.terminal_growth, 4),
        "initial_cost_of_capital": round(inp.cost_of_capital_initial, 4),
        "terminal_cost_of_capital": round(inp.cost_of_capital_terminal, 4),
    }


def _build_snapshot(inp, dcf_data: dict | None) -> dict:
    if dcf_data is None:
        dcf_data = {}
    return {
        "company": inp.company,
        "valuation_date": inp.valuation_date,
        "value_per_share": round(dcf_data["value_per_share"], 2) if dcf_data.get("value_per_share") is not None else None,
        "operating_asset_value": round(dcf_data["operating_asset_value"], 2) if dcf_data.get("operating_asset_value") is not None else None,
        "equity_value": round(dcf_data["equity_value"], 2) if dcf_data.get("equity_value") is not None else None,
        "terminal_revenue": round(dcf_data["terminal_revenue"], 2) if dcf_data.get("terminal_revenue") is not None else None,
        "terminal_pct_of_value": round(dcf_data["terminal_pct_of_value"], 4) if dcf_data.get("terminal_pct_of_value") is not None else None,
    }


def extract_findings(
    assumptions_path: Union[str, Path],
    dcf_result: Union[str, Path, dict, None],
    sector: str,
) -> IndustryMemory:
    """Load valuation inputs and a DCF result, then extract industry findings."""
    inp = load_inputs(assumptions_path)

    if isinstance(dcf_result, (str, Path)):
        with open(dcf_result, "r", encoding="utf-8") as fh:
            dcf_data: dict | None = json.load(fh)
    else:
        dcf_data = dcf_result

    lifecycle_stage = _infer_lifecycle_stage(
        inp.revenue_growth,
        inp.base_operating_margin,
        inp.target_operating_margin,
        inp.margin_convergence_year,
        inp.horizon,
    )
    lifecycle_signals = _infer_lifecycle_signals(inp)

    return IndustryMemory(
        sector=sector,
        last_updated=datetime.now(tz=timezone.utc).isoformat(),
        lifecycle_stage=lifecycle_stage,
        lifecycle_signals=lifecycle_signals,
        key_competitors=tuple(),
        margin_benchmarks=_margin_benchmarks(inp),
        s2c_benchmarks=_s2c_benchmarks(inp),
        growth_benchmarks=_growth_benchmarks(inp),
        valuation_snapshots=(_build_snapshot(inp, dcf_data),),
    )


def load_memory(sector: str, memory_dir: Path | None = None) -> Optional[IndustryMemory]:
    base_dir = memory_dir if memory_dir is not None else _memory_dir()
    memory_path = base_dir / sector / "memory.json"
    if not memory_path.is_file():
        return None
    try:
        with open(memory_path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        return _from_dict(raw)
    except (json.JSONDecodeError, KeyError, TypeError):
        return None


def merge_memories(
    existing: IndustryMemory,
    new: IndustryMemory,
    new_weight: float = 0.7,
) -> IndustryMemory:
    old_weight = 1.0 - new_weight
    merged_stage = new.lifecycle_stage
    merged_signals = tuple(dict.fromkeys(existing.lifecycle_signals + new.lifecycle_signals))
    merged_competitors = tuple(dict.fromkeys(existing.key_competitors + new.key_competitors))

    merged_margin = _weighted_merge_dict(
        existing.margin_benchmarks, new.margin_benchmarks, new_weight, old_weight,
    )
    merged_s2c = _weighted_merge_dict(
        existing.s2c_benchmarks, new.s2c_benchmarks, new_weight, old_weight,
    )
    merged_growth = _weighted_merge_dict(
        existing.growth_benchmarks, new.growth_benchmarks, new_weight, old_weight,
    )
    merged_snapshots = existing.valuation_snapshots + new.valuation_snapshots
    merged_updated = max(existing.last_updated, new.last_updated)

    return IndustryMemory(
        sector=new.sector,
        last_updated=merged_updated,
        lifecycle_stage=merged_stage,
        lifecycle_signals=merged_signals,
        key_competitors=merged_competitors,
        margin_benchmarks=merged_margin,
        s2c_benchmarks=merged_s2c,
        growth_benchmarks=merged_growth,
        valuation_snapshots=merged_snapshots,
    )


def _weighted_merge_dict(
    old: dict,
    new: dict,
    new_weight: float,
    old_weight: float,
) -> dict:
    merged: dict = {}
    all_keys = set(old) | set(new)
    for key in all_keys:
        old_val = old.get(key)
        new_val = new.get(key)
        if old_val is not None and new_val is not None:
            if isinstance(old_val, (int, float)) and isinstance(new_val, (int, float)):
                merged[key] = round(old_val * old_weight + new_val * new_weight, 6)
            elif isinstance(old_val, tuple) and isinstance(new_val, tuple):
                merged[key] = new_val
            else:
                merged[key] = new_val
        elif new_val is not None:
            merged[key] = new_val
        else:
            merged[key] = old_val
    return merged


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Build or update industry memory from a DCF valuation run.",
    )
    ap.add_argument("--assumptions", required=True)
    ap.add_argument("--dcf-result", required=True)
    ap.add_argument("--sector", required=True)
    ap.add_argument("--output", default=None)
    ap.add_argument("--no-merge", action="store_true")
    args = ap.parse_args(argv)

    try:
        new_memory = extract_findings(args.assumptions, args.dcf_result, args.sector)
    except FileNotFoundError as exc:
        print(f"ERROR: File not found — {exc}", file=sys.stderr)
        return 1
    except (json.JSONDecodeError, ValueError, KeyError) as exc:
        print(f"ERROR: Could not parse input data — {exc}", file=sys.stderr)
        return 1

    if not args.no_merge:
        existing = load_memory(args.sector)
        result = merge_memories(existing, new_memory) if existing is not None else new_memory
    else:
        result = new_memory

    out_path = args.output if args.output else str(_memory_dir() / args.sector / "memory.json")
    result.to_json(out_path)
    print(f"Industry memory written to: {out_path}")
    print(f"  Sector:              {result.sector}")
    print(f"  Lifecycle stage:     {result.lifecycle_stage}")
    print(f"  Lifecycle signals:   {len(result.lifecycle_signals)}")
    print(f"  Key competitors:     {len(result.key_competitors)}")
    print(f"  Valuation snapshots: {len(result.valuation_snapshots)}")
    print(f"  Last updated:        {result.last_updated}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
