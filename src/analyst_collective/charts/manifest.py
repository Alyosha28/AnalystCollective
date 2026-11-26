"""Auto-discover engine JSON outputs and assemble output-manifest.json."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import date as dt_date
from pathlib import Path
from typing import Optional

from .builders import (
    build_capex_data,
    build_css_vars,
    build_history_data,
    build_risks_data,
    build_scenarios_data,
    build_waterfall_data,
)
from .select import SelectResult, select as select_charts


@dataclass(frozen=True)
class OutputSlot:
    """One slot in the engine_outputs mapping."""

    key: str
    label: str
    filename_patterns: tuple[str, ...]
    json_fields: tuple[str, ...]
    sourced: bool = True
    chart_kind: Optional[str] = None
    chart_title: Optional[str] = None
    produced_by: Optional[str] = None


OUTPUT_SLOTS = (
    OutputSlot(
        key="dcf_result",
        label="DCF intrinsic valuation",
        filename_patterns=("dcf", "dcf_result", "dcf_valuation"),
        json_fields=("value_per_share", "operating_asset_value", "terminal_pct_of_value"),
        sourced=True,
        chart_kind="terminal",
        chart_title="Terminal Value Dependency -- {ticker}",
    ),
    OutputSlot(
        key="monte_carlo",
        label="Monte Carlo simulation",
        filename_patterns=("mc", "monte_carlo", "montecarlo"),
        json_fields=("values", "percentiles", "mos_band"),
        sourced=True,
        chart_kind="montecarlo",
        chart_title="Intrinsic Value Distribution -- Monte Carlo -- {ticker}",
    ),
    OutputSlot(
        key="breakeven",
        label="Breakeven / what-has-to-be-true analysis",
        filename_patterns=("be", "breakeven", "breakeven_grid"),
        json_fields=("grid", "revenues", "margins"),
        sourced=True,
        chart_kind="breakeven",
        chart_title="Breakeven: What Must Be True -- {ticker}",
    ),
    OutputSlot(
        key="football",
        label="Football field (valuation range comparison)",
        filename_patterns=("ff", "football", "football_field"),
        json_fields=("lenses",),
        sourced=True,
        chart_kind="football",
        chart_title="Valuation Football Field -- {ticker}",
    ),
    OutputSlot(
        key="comps",
        label="Comparable companies / relative valuation",
        filename_patterns=("comp", "comps", "peer"),
        json_fields=("multiples", "implied"),
        sourced=True,
        chart_kind="comps",
        chart_title="Comparable-Company Implied Values -- {ticker}",
    ),
    OutputSlot(
        key="durability",
        label="Durability / ROIC-WACC spread analysis",
        filename_patterns=("durability", "roic", "roic_spread", "moat"),
        json_fields=("roic", "wacc", "spread", "competitive_advantage_period"),
        sourced=True,
        chart_kind="roic_spread",
        chart_title="ROIC-WACC Spread -- Durability Assessment -- {ticker}",
    ),
    OutputSlot(
        key="strategic_value",
        label="Shareholder-capturable strategic-value bridge",
        filename_patterns=("strategic_value", "strategic-value", "strategic"),
        json_fields=(
            "capturable_components",
            "externality_components",
            "net_shareholder_strategic_value_per_share",
        ),
        sourced=True,
        chart_kind="strategic_value_bridge",
        chart_title="Strategic-Value Capture Bridge -- {ticker}",
    ),
    OutputSlot(
        key="scenarios",
        label="Scenario comparison (bull / base / bear)",
        filename_patterns=("scenario", "scenarios"),
        json_fields=("scenarios",),
        sourced=False,
        chart_kind="scenarios",
        chart_title="Scenario Analysis -- {ticker} Value Ranges",
        produced_by="/build-assumptions",
    ),
    OutputSlot(
        key="history",
        label="Price vs intrinsic value history",
        filename_patterns=("history", "price_history", "price_vs_value"),
        json_fields=("dates", "price", "value_low", "value_mid", "value_high"),
        sourced=False,
        chart_kind="price_vs_value",
        chart_title="Price vs. Intrinsic Value -- {ticker}",
        produced_by="/analyze-company",
    ),
    OutputSlot(
        key="waterfall",
        label="Driver waterfall bridge",
        filename_patterns=("waterfall", "value_bridge", "driver_waterfall"),
        json_fields=("steps", "intrinsic_value"),
        sourced=False,
        chart_kind="waterfall",
        chart_title="Value Bridge: Driver Contributions -- {ticker}",
        produced_by="/triangulate",
    ),
    OutputSlot(
        key="capex",
        label="CAPEX cycle chart",
        filename_patterns=("capex", "capex_cycle", "capacity"),
        json_fields=("demand_growth", "capacity_additions", "utilization_rate"),
        sourced=False,
        chart_kind="capex_cycle",
        chart_title="Industry Capacity Cycle -- {ticker}",
        produced_by="/analyze-industry",
    ),
    OutputSlot(
        key="risks",
        label="Risk matrix",
        filename_patterns=("risk", "risks", "risk_matrix"),
        json_fields=("risks",),
        sourced=False,
        chart_kind="risk_matrix",
        chart_title="Risk Matrix -- Probability vs. Value Impact -- {ticker}",
        produced_by="/durability-check",
    ),
)

CHART_COVERAGE_PROFILES = {
    "full_initiation": ("dcf_result", "monte_carlo", "breakeven"),
    "focused_valuation": ("dcf_result", "monte_carlo", "breakeven"),
    "refresh": ("dcf_result",),
    "draft": (),
}

METADATA_PATHS = ("company", "company_name", "name")
DATE_PATHS = ("valuation_date", "date", "as_of", "as_of_date")
TICKER_PATHS = ("ticker", "symbol")


def _get_nested(d: dict, *keys: str, default=None):
    for k in keys:
        if k in d and d[k] is not None:
            return d[k]
    return default


def _extract_metadata(json_data: dict) -> dict[str, str]:
    meta: dict[str, str] = {}
    for meta_key, paths in (
        ("company", METADATA_PATHS),
        ("valuation_date", DATE_PATHS),
        ("ticker", TICKER_PATHS),
        ("lang", ("lang", "_lang")),
        ("theme", ("theme",)),
    ):
        val = _get_nested(json_data, *paths)
        if isinstance(val, str) and val.strip():
            meta[meta_key] = val.strip()
    return meta


def _normalise_identity_value(field: str, value: str) -> str:
    text = str(value).strip()
    if field == "ticker":
        return text.upper()
    if field == "valuation_date":
        return text[:10]
    return "".join(ch for ch in text.casefold() if ch.isalnum())


def _inspect_input_identity(path_value: str) -> tuple[dict[str, str], Optional[str]]:
    path = Path(path_value)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {}, str(exc)
    if not isinstance(data, dict):
        return {}, "JSON root is not an object"
    return _extract_metadata(data), None


def _match_filename(fname_stem_lower: str, slot: OutputSlot) -> bool:
    return any(pat in fname_stem_lower for pat in slot.filename_patterns)


def _match_content(json_data: dict, slot: OutputSlot) -> bool:
    if not slot.json_fields:
        return False
    hits = sum(1 for f in slot.json_fields if f in json_data)
    threshold = max(1, len(slot.json_fields) // 2 + 1)
    return hits >= threshold


def discover_engine_outputs(scan_dir: str | Path) -> tuple[dict[str, str], dict[str, str]]:
    """Scan *scan_dir* for engine JSON files and assign them to output slots."""
    scan = Path(scan_dir).resolve()
    if not scan.is_dir():
        raise FileNotFoundError(f"Directory not found: {scan_dir}")

    candidates = sorted(p for p in scan.iterdir() if p.is_file() and p.suffix.lower() == ".json")
    parsed: dict[Path, dict] = {}
    for path in candidates:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if isinstance(data, dict):
            parsed[path] = data
    json_files = list(parsed)

    assignments: dict[str, str] = {}
    best_meta: dict[str, str] = {}
    seen_paths: set[str] = set()

    for slot in OUTPUT_SLOTS:
        for jp in json_files:
            if str(jp) in seen_paths:
                continue
            if _match_filename(jp.stem.lower(), slot) and _match_content(parsed[jp], slot):
                assignments[slot.key] = str(jp)
                seen_paths.add(str(jp))
                break

    for jp in json_files:
        if str(jp) in seen_paths:
            continue
        data = parsed[jp]
        for slot in OUTPUT_SLOTS:
            if slot.key in assignments:
                continue
            if _match_content(data, slot):
                assignments[slot.key] = str(jp)
                seen_paths.add(str(jp))
                break
        for k, v in _extract_metadata(data).items():
            if v and not best_meta.get(k):
                best_meta[k] = v

    for slot in OUTPUT_SLOTS:
        if slot.key in assignments:
            data = parsed[Path(assignments[slot.key])]
            for k, v in _extract_metadata(data).items():
                if v and not best_meta.get(k):
                    best_meta[k] = v

    if not best_meta.get("ticker"):
        for jp in json_files:
            ticker_val = _get_nested(parsed[jp], *TICKER_PATHS)
            if ticker_val:
                best_meta["ticker"] = str(ticker_val).strip()
                break

    return assignments, best_meta


def _format_title(template: str, ticker: str, company: str) -> str:
    return template.format(ticker=ticker, company=company)


def assemble_manifest(
    engine_outputs: dict[str, str],
    meta: dict[str, str],
    ticker: Optional[str] = None,
    company: Optional[str] = None,
    valuation_date: Optional[str] = None,
    theme: Optional[str] = None,
    lang: Optional[str] = None,
    coverage_profile: str = "full_initiation",
    required_slots: Optional[tuple[str, ...]] = None,
) -> dict:
    """Build the full output-manifest.json dict."""
    resolved_ticker = ticker or meta.get("ticker")
    resolved_company = company or meta.get("company")
    resolved_date = valuation_date or meta.get("valuation_date")
    missing_identity = [
        label for label, value in (
            ("ticker", resolved_ticker),
            ("company", resolved_company),
            ("valuation_date", resolved_date),
        ) if not value
    ]
    if missing_identity:
        raise ValueError(
            "manifest identity is incomplete; provide " + ", ".join(missing_identity)
        )
    assert resolved_ticker and resolved_company and resolved_date
    resolved_theme = theme or meta.get("theme", "default")
    resolved_lang = lang or meta.get("lang", "en-US")

    known_slots = {slot.key for slot in OUTPUT_SLOTS}
    if required_slots is None:
        if coverage_profile not in CHART_COVERAGE_PROFILES:
            raise ValueError(f"unknown chart coverage profile: {coverage_profile}")
        resolved_required_slots = list(CHART_COVERAGE_PROFILES[coverage_profile])
        resolved_profile = coverage_profile
    else:
        resolved_required_slots = list(dict.fromkeys(required_slots))
        resolved_profile = "custom"
    unknown_required = sorted(set(resolved_required_slots) - known_slots)
    if unknown_required:
        raise ValueError("unknown required chart slots: " + ", ".join(unknown_required))

    engine_paths = {
        slot.key: Path(engine_outputs[slot.key]).as_posix()
        for slot in OUTPUT_SLOTS
        if slot.key in engine_outputs
    }

    resolved_identity = {
        "ticker": resolved_ticker,
        "company": resolved_company,
        "valuation_date": resolved_date,
    }
    input_identities: dict[str, dict[str, str]] = {}
    invalid_inputs: dict[str, str] = {}
    for slot_key in list(engine_paths):
        identity, error = _inspect_input_identity(engine_outputs[slot_key])
        if error:
            invalid_inputs[slot_key] = error
            del engine_paths[slot_key]
            continue
        input_identities[slot_key] = identity
        for field, actual in identity.items():
            expected = resolved_identity.get(field)
            if expected and _normalise_identity_value(field, actual) != _normalise_identity_value(field, expected):
                raise ValueError(
                    f"input identity conflict for {slot_key}.{field}: {actual!r} != {expected!r}"
                )

    formal_identity_profile = resolved_profile != "draft"
    identity_missing_by_slot: dict[str, list[str]] = {}
    if formal_identity_profile:
        for slot_key in resolved_required_slots:
            if slot_key not in engine_paths:
                continue
            identity = input_identities.get(slot_key, {})
            missing_fields = [
                field for field in ("company", "valuation_date") if not identity.get(field)
            ]
            if missing_fields:
                identity_missing_by_slot[slot_key] = missing_fields

    chart_requests = []
    missing_inputs = []
    for slot in OUTPUT_SLOTS:
        if slot.chart_kind is None:
            continue
        intended_priority = "required" if slot.key in resolved_required_slots else "optional"
        if slot.key not in engine_paths:
            missing_inputs.append({
                "input_slot": slot.key,
                "kind": slot.chart_kind,
                "label": slot.label,
                "intended_priority": intended_priority,
                "produced_by": slot.produced_by,
            })
            continue
        entry: dict[str, object] = {
            "kind": slot.chart_kind,
            "title": _format_title(slot.chart_title or "", resolved_ticker, resolved_company),
            "priority": intended_priority,
            "input_slot": slot.key,
            "in": engine_paths[slot.key],
        }
        if not slot.sourced and slot.produced_by:
            entry["produced_by"] = slot.produced_by
        chart_requests.append(entry)

    missing_required_slots = [slot for slot in resolved_required_slots if slot not in engine_paths]
    coverage_complete = not missing_required_slots and not identity_missing_by_slot
    publication_eligible = resolved_profile != "draft" and coverage_complete
    if resolved_profile == "draft":
        coverage_status = "DRAFT_ONLY"
    elif identity_missing_by_slot and not missing_required_slots:
        coverage_status = "IDENTITY_INCOMPLETE"
    elif coverage_complete:
        coverage_status = "COMPLETE"
    else:
        coverage_status = "MISSING_REQUIRED_INPUTS"

    charts = [dict(request) for request in chart_requests]
    manifest: dict[str, object] = {
        "$schema": "equity-research output-manifest v2",
        "generated_at": dt_date.today().isoformat(),
        "ticker": resolved_ticker,
        "company": resolved_company,
        "valuation_date": resolved_date,
        "theme": resolved_theme,
        "lang": resolved_lang,
        "output_dir": "figs",
        "engine_outputs": engine_paths,
        "input_identities": input_identities,
        "chart_requests": chart_requests,
        "charts": charts,
        "coverage": {
            "profile": resolved_profile,
            "required_slots": resolved_required_slots,
            "missing_required_slots": missing_required_slots,
            "identity_missing_by_slot": identity_missing_by_slot,
            "complete": coverage_complete,
            "publication_eligible": publication_eligible,
            "status": coverage_status,
        },
    }

    if missing_inputs:
        manifest["missing_inputs"] = missing_inputs
        manifest["missing_core_inputs"] = [
            item for item in missing_inputs if item["intended_priority"] == "required"
        ]
        manifest["missing_optional_inputs"] = [
            item for item in missing_inputs if item["intended_priority"] == "optional"
        ]
    if invalid_inputs:
        manifest["invalid_inputs"] = invalid_inputs

    return manifest


def build_output_manifest(
    engine_dir: Path,
    out_path: Path,
    *,
    ticker: str,
    company: str = "",
    theme: str = "default",
    lang: str = "en-US",
    valuation_date: str | None = None,
    coverage_profile: str = "full_initiation",
    required_slots: tuple[str, ...] | None = None,
) -> dict:
    """Discover engine JSON outputs in *engine_dir*, assemble manifest, and write *out_path*."""
    engine_dir_path = Path(engine_dir)
    out_file = Path(out_path)
    engine_outputs, meta = discover_engine_outputs(engine_dir_path)

    resolved_company = company or meta.get("company") or ticker
    resolved_date = valuation_date or meta.get("valuation_date") or dt_date.today().isoformat()

    manifest = assemble_manifest(
        engine_outputs,
        meta,
        ticker=ticker,
        company=resolved_company,
        valuation_date=resolved_date,
        theme=theme,
        lang=lang,
        coverage_profile=coverage_profile,
        required_slots=required_slots,
    )

    out_file.parent.mkdir(parents=True, exist_ok=True)
    base = out_file.resolve().parent
    for slot_key, path_value in list(manifest["engine_outputs"].items()):
        rel_path = Path(os.path.relpath(Path(path_value).resolve(), base)).as_posix()
        manifest["engine_outputs"][slot_key] = rel_path
        for request in manifest["charts"]:
            if request.get("input_slot") == slot_key:
                request["in"] = rel_path
        for request in manifest["chart_requests"]:
            if request.get("input_slot") == slot_key:
                request["in"] = rel_path

    out_file.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


__all__ = [
    "OutputSlot",
    "OUTPUT_SLOTS",
    "CHART_COVERAGE_PROFILES",
    "discover_engine_outputs",
    "assemble_manifest",
    "build_output_manifest",
    "select_charts",
    "SelectResult",
    "build_capex_data",
    "build_css_vars",
    "build_history_data",
    "build_risks_data",
    "build_scenarios_data",
    "build_waterfall_data",
]
