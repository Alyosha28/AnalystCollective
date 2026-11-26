"""Chart-selection rules based on company archetype, lifecycle phase, and narrative."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

ALL_CHART_KINDS: tuple[str, ...] = (
    "montecarlo",
    "breakeven",
    "terminal",
    "price_vs_value",
    "football",
    "tornado",
    "scenarios",
    "revenue_traj",
    "roic_spread",
    "waterfall",
    "strategic_value_bridge",
    "capex_cycle",
    "risk_matrix",
    "commodity_price_deck",
    "cost_curve_position",
    "cycle_position_dashboard",
    "midcycle_multiple_bridge",
)

CHART_DATA_MAP: dict[str, tuple[str, ...]] = {
    "montecarlo": ("{ticker}_mc.json",),
    "breakeven": ("{ticker}_breakeven.json",),
    "football": ("{ticker}_football.json",),
    "tornado": ("{ticker}_tornado.json",),
    "terminal": ("{ticker}_dcf.json",),
    "revenue_traj": ("{ticker}_dcf.json",),
    "roic_spread": ("{ticker}_roic.json", "{ticker}_dcf.json"),
    "scenarios": ("{ticker}_scenarios.json",),
    "price_vs_value": ("{ticker}_mc.json",),
    "waterfall": ("{ticker}_waterfall.json",),
    "strategic_value_bridge": ("{ticker}_strategic_value.json",),
    "capex_cycle": ("{ticker}_capex.json",),
    "risk_matrix": ("{ticker}_risks.json",),
    "commodity_price_deck": ("{ticker}_cyclical_valuation.json",),
    "cost_curve_position": ("{ticker}_cyclical_valuation.json",),
    "cycle_position_dashboard": ("{ticker}_cyclical_valuation.json",),
    "midcycle_multiple_bridge": ("{ticker}_cyclical_valuation.json",),
}

BASELINE_RULES: dict[str, dict[str, tuple[str, ...]]] = {
    "young_growth": {
        "required": ("montecarlo", "breakeven", "terminal", "price_vs_value"),
        "optional": ("football", "tornado", "scenarios", "revenue_traj", "strategic_value_bridge"),
        "skip": (
            "roic_spread", "waterfall", "capex_cycle", "risk_matrix",
            "commodity_price_deck", "cost_curve_position",
            "cycle_position_dashboard", "midcycle_multiple_bridge",
        ),
    },
    "high_growth": {
        "required": ("revenue_traj", "tornado", "terminal", "price_vs_value"),
        "optional": ("montecarlo", "football", "breakeven", "scenarios", "waterfall", "strategic_value_bridge"),
        "skip": (
            "roic_spread", "capex_cycle", "risk_matrix",
            "commodity_price_deck", "cost_curve_position",
            "cycle_position_dashboard", "midcycle_multiple_bridge",
        ),
    },
    "mature": {
        "required": ("tornado", "revenue_traj", "roic_spread", "waterfall", "terminal"),
        "optional": ("montecarlo", "scenarios", "football", "price_vs_value", "strategic_value_bridge"),
        "skip": (
            "breakeven", "capex_cycle", "risk_matrix",
            "commodity_price_deck", "cost_curve_position",
            "cycle_position_dashboard", "midcycle_multiple_bridge",
        ),
    },
    "cyclical": {
        "required": (
            "montecarlo", "tornado", "breakeven", "capex_cycle",
            "commodity_price_deck", "cycle_position_dashboard", "midcycle_multiple_bridge",
        ),
        "optional": (
            "football", "scenarios", "risk_matrix", "revenue_traj",
            "price_vs_value", "cost_curve_position", "strategic_value_bridge",
        ),
        "skip": ("roic_spread", "terminal", "waterfall"),
    },
    "financial": {
        "required": ("roic_spread", "scenarios", "tornado", "risk_matrix"),
        "optional": ("montecarlo", "price_vs_value", "revenue_traj", "strategic_value_bridge"),
        "skip": (
            "breakeven", "capex_cycle", "football", "terminal", "waterfall",
            "commodity_price_deck", "cost_curve_position",
            "cycle_position_dashboard", "midcycle_multiple_bridge",
        ),
    },
    "declining": {
        "required": ("breakeven", "waterfall", "terminal"),
        "optional": ("risk_matrix", "tornado", "price_vs_value", "scenarios", "strategic_value_bridge"),
        "skip": (
            "roic_spread", "capex_cycle", "football", "montecarlo", "revenue_traj",
            "commodity_price_deck", "cost_curve_position",
            "cycle_position_dashboard", "midcycle_multiple_bridge",
        ),
    },
}

_all_kinds = frozenset(ALL_CHART_KINDS)
for _arch, _buckets in BASELINE_RULES.items():
    _covered = frozenset(_buckets["required"]) | frozenset(_buckets["optional"]) | frozenset(_buckets["skip"])
    assert not (_all_kinds - _covered), f"BASELINE_RULES[{_arch!r}] missing charts"
    assert not (_covered - _all_kinds), f"BASELINE_RULES[{_arch!r}] unknown charts"

ARCHETYPE_ALIASES: dict[str, str] = {
    "young": "young_growth",
    "young_growth": "young_growth",
    "high": "high_growth",
    "high_growth": "high_growth",
    "mature": "mature",
    "cyclical": "cyclical",
    "financial": "financial",
    "declining": "declining",
    "default": "mature",
}

NARRATIVE_OVERRIDES: tuple[tuple[tuple[str, ...], str, str, str], ...] = (
    (("cash burn", "runway", "liquidity"), "capex_cycle", "skip", "optional"),
    (("competitive", "market share"), "football", "optional", "required"),
    (("price war", "price competition", "margin compression", "margin pressure",
      "margin erosion", "ASP decline"), "breakeven", "skip", "optional"),
    (("price war", "price competition", "margin compression", "margin pressure",
      "margin erosion", "ASP decline"), "breakeven", "optional", "required"),
    (("dilution", "SBC"), "waterfall", "skip", "optional"),
    (("macro", "cyclical", "commodity", "business cycle"), "capex_cycle", "skip", "optional"),
    (("terminal value", "perpetuity"), "terminal", "optional", "required"),
    (("strategic", "national security", "critical mineral", "critical minerals",
      "supply chain security", "energy security", "maritime security",
      "infrastructure", "policy support", "国家战略", "供应链安全",
      "关键矿产", "能源安全", "航运安全"), "strategic_value_bridge", "optional", "required"),
)


@dataclass(frozen=True)
class SkippedChart:
    """One chart excluded from generation, with rationale."""

    chart: str
    reason: str
    requires_data: tuple[str, ...]

    def to_dict(self) -> dict:
        return {
            "chart": self.chart,
            "reason": self.reason,
            "requires_data": list(self.requires_data),
        }


@dataclass(frozen=True)
class SelectResult:
    """Complete chart-selection result for one ticker."""

    ticker: str
    archetype: str
    lifecycle_phase: str
    required: tuple[str, ...]
    optional: tuple[str, ...]
    skipped: tuple[SkippedChart, ...]
    data_ready: tuple[str, ...]
    data_missing: tuple[str, ...]

    def to_dict(self) -> dict:
        return {
            "ticker": self.ticker,
            "archetype": self.archetype,
            "lifecycle_phase": self.lifecycle_phase,
            "required": list(self.required),
            "optional": list(self.optional),
            "skipped": [s.to_dict() for s in self.skipped],
            "data_ready": list(self.data_ready),
            "data_missing": list(self.data_missing),
        }


def _resolve_archetype(raw: str) -> str:
    if not raw or not raw.strip():
        raise ValueError("Classification JSON is missing or has an empty 'archetype' field.")
    key = raw.strip().lower().replace("-", "_")
    if key in ARCHETYPE_ALIASES:
        return ARCHETYPE_ALIASES[key]
    if "cyclical" in key or "commodity" in key or "cycle" in key:
        return "cyclical"
    if "financial" in key or "bank" in key or "insurance" in key:
        return "financial"
    if "young" in key or "startup" in key:
        return "young_growth"
    if "high_growth" in key or "growth" in key:
        return "high_growth"
    if "declining" in key or "distress" in key:
        return "declining"
    if "mature" in key:
        return "mature"
    raise ValueError(
        f"Unknown archetype '{raw}'. Expected one of: {', '.join(sorted(set(ARCHETYPE_ALIASES.values())))}"
    )


def _requires_data_for_chart(chart: str, ticker: str) -> tuple[str, ...]:
    candidates = CHART_DATA_MAP.get(chart, ())
    return tuple(fn.format(ticker=ticker) for fn in candidates)


def _build_narrative_text(classification: dict) -> str:
    parts: list[str] = []
    emphasis = classification.get("narrative_emphasis", "")
    if emphasis:
        parts.append(str(emphasis))
    downstream = classification.get("downstream_consequences")
    if isinstance(downstream, dict):
        special_checks = downstream.get("special_checks", [])
        if isinstance(special_checks, list):
            for item in special_checks:
                parts.append(str(item))
    return " ".join(parts).lower()


def _narrative_adjustments(
    classification: dict,
    required: set[str],
    optional: set[str],
    skipped: dict[str, SkippedChart],
) -> tuple[set[str], set[str], dict[str, SkippedChart]]:
    text = _build_narrative_text(classification)
    new_required = set(required)
    new_optional = set(optional)
    new_skipped = dict(skipped)

    for keywords, chart, from_bucket, to_bucket in NARRATIVE_OVERRIDES:
        matched_keyword = next((kw for kw in keywords if kw in text), None)
        if matched_keyword is None:
            continue
        if from_bucket == "skip" and to_bucket == "optional" and chart in new_skipped:
            del new_skipped[chart]
            new_optional.add(chart)
        elif from_bucket == "skip" and to_bucket == "required" and chart in new_skipped:
            del new_skipped[chart]
            new_required.add(chart)
        elif from_bucket == "optional" and to_bucket == "required" and chart in new_optional:
            new_optional.discard(chart)
            new_required.add(chart)

    return new_required, new_optional, new_skipped


def _check_data(data_dir: str | Path, ticker: str, chart_stems: set[str]) -> tuple[set[str], set[str]]:
    ticker_dir = Path(data_dir).resolve() / ticker
    if not ticker_dir.is_dir():
        return set(), set(chart_stems)

    data_ready: set[str] = set()
    data_missing: set[str] = set()
    for chart in chart_stems:
        candidates = CHART_DATA_MAP.get(chart, ())
        filenames = [fn.format(ticker=ticker) for fn in candidates]
        if any((ticker_dir / fn).is_file() for fn in filenames):
            data_ready.add(chart)
        else:
            data_missing.add(chart)
    return data_ready, data_missing


def select(
    ticker: str,
    data_dir: str | Path,
    classification_path: Optional[str | Path] = None,
) -> SelectResult:
    """Determine which charts a ticker needs based on archetype and narrative."""
    cls_path = (
        Path(classification_path)
        if classification_path is not None
        else Path(data_dir) / ticker / f"{ticker}_classification.json"
    )
    if not cls_path.is_file():
        raise FileNotFoundError(f"Classification file not found: {cls_path}")

    classification = json.loads(cls_path.read_text(encoding="utf-8"))
    raw_archetype = (
        classification.get("archetype")
        or classification.get("primary_archetype")
        or classification.get("secondary_archetype")
        or ""
    )
    canonical = _resolve_archetype(raw_archetype)
    lifecycle_phase = classification.get("lifecycle_phase", canonical)
    baseline = BASELINE_RULES[canonical]

    required = set(baseline["required"])
    optional = set(baseline["optional"])
    skipped = {
        chart: SkippedChart(
            chart=chart,
            reason=f"Baseline rule: skipped for {canonical} archetype",
            requires_data=_requires_data_for_chart(chart, ticker),
        )
        for chart in baseline["skip"]
    }
    required, optional, skipped = _narrative_adjustments(classification, required, optional, skipped)
    data_ready, data_missing = _check_data(data_dir, ticker, required | optional)

    return SelectResult(
        ticker=ticker,
        archetype=canonical,
        lifecycle_phase=lifecycle_phase,
        required=tuple(sorted(required)),
        optional=tuple(sorted(optional)),
        skipped=tuple(skipped[chart] for chart in sorted(skipped)),
        data_ready=tuple(sorted(data_ready)),
        data_missing=tuple(sorted(data_missing)),
    )
