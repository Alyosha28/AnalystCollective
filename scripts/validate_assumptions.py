"""Validate an intrinsic-DCF assumptions file against the live engine contract.

This validator intentionally uses only the Python standard library.  The JSON
Schema is the portable interface description; this script additionally executes
the engine's economic invariants so documentation and runtime cannot drift apart.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import MISSING, fields
from datetime import date
from pathlib import Path

try:
    from valuation_inputs import ValuationInputs, inputs_from_dict
    import dcf_valuation
except ImportError:
    from scripts.valuation_inputs import ValuationInputs, inputs_from_dict  # type: ignore
    from scripts import dcf_valuation  # type: ignore


LEGACY_ALIASES = {
    "_company": "company",
    "_valuation_date": "valuation_date",
    "current_revenue": "base_revenue",
    "current_rd_adj_operating_margin": "base_operating_margin",
    "target_rd_adj_operating_margin": "target_operating_margin",
    "cash_and_equivalents": "cash",
    "total_debt": "debt",
    "cross_holdings": "nonoperating_assets",
    "initial_cost_of_capital": "cost_of_capital_initial",
    "terminal_cost_of_capital": "cost_of_capital_terminal",
    "cost_of_capital_glide_start": "coc_glide_start_year",
    "cost_of_capital_glide_end": "coc_glide_end_year",
}


def _engine_contract() -> tuple[set[str], set[str]]:
    all_fields = set()
    required = set()
    for item in fields(ValuationInputs):
        all_fields.add(item.name)
        if item.default is MISSING and item.default_factory is MISSING:
            required.add(item.name)
    return all_fields, required


def validate_data(raw: object) -> dict:
    errors: list[dict] = []
    warnings: list[dict] = []
    if not isinstance(raw, dict):
        return {
            "valid": False,
            "errors": [{"code": "ROOT_NOT_OBJECT", "path": "$", "message": "root must be a JSON object"}],
            "warnings": [],
        }

    engine_fields, required_fields = _engine_contract()
    public_keys = {key for key in raw if not key.startswith("_")}

    for old, new in LEGACY_ALIASES.items():
        if old in raw:
            errors.append({
                "code": "LEGACY_FIELD",
                "path": old,
                "message": f"'{old}' is not an engine field; use '{new}'",
            })

    for key in sorted(public_keys - engine_fields):
        suggestion = LEGACY_ALIASES.get(key)
        message = f"unknown engine field '{key}'"
        if suggestion:
            message += f"; use '{suggestion}'"
        errors.append({"code": "UNKNOWN_FIELD", "path": key, "message": message})

    for key in sorted(required_fields - public_keys):
        errors.append({"code": "MISSING_REQUIRED_FIELD", "path": key, "message": f"missing required field '{key}'"})

    valuation_date = raw.get("valuation_date")
    if valuation_date is not None:
        if not isinstance(valuation_date, str) or not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}", valuation_date
        ):
            errors.append({"code": "INVALID_DATE", "path": "valuation_date", "message": "use ISO date YYYY-MM-DD"})
        else:
            try:
                date.fromisoformat(valuation_date)
            except ValueError:
                errors.append({"code": "INVALID_DATE", "path": "valuation_date", "message": "use ISO date YYYY-MM-DD"})

    growth = raw.get("revenue_growth")
    if growth is not None and not isinstance(growth, list):
        errors.append({"code": "INVALID_TYPE", "path": "revenue_growth", "message": "must be an array of numbers"})
    elif isinstance(growth, list) and len(growth) < 2:
        errors.append({"code": "SHORT_FORECAST", "path": "revenue_growth", "message": "at least two forecast years are required"})

    segments = raw.get("segments")
    if segments is not None and not isinstance(segments, list):
        errors.append({"code": "INVALID_SEGMENTS", "path": "segments", "message": "segments must be an array"})
    elif isinstance(segments, list):
        for index, segment in enumerate(segments):
            path = f"segments[{index}]"
            if not isinstance(segment, dict):
                errors.append({"code": "INVALID_SEGMENT", "path": path, "message": "segment must be an object"})
                continue
            for key in ("name", "base_revenue"):
                if key not in segment:
                    errors.append({"code": "MISSING_SEGMENT_FIELD", "path": f"{path}.{key}", "message": f"missing '{key}'"})
            has_revenue_path = segment.get("revenue_path") is not None
            has_tam_share = segment.get("tam_path") is not None and segment.get("share_path") is not None
            if not (has_revenue_path or has_tam_share):
                errors.append({
                    "code": "MISSING_SEGMENT_PATH",
                    "path": path,
                    "message": "provide revenue_path or both tam_path and share_path",
                })

    if not errors:
        try:
            model = inputs_from_dict(raw)
            model.revenue_path()
            # Execute the production valuation path so contract validation cannot
            # pass an input that will fail at the next stage.
            dcf_valuation.value(model)
        except (TypeError, ValueError, ZeroDivisionError, OverflowError) as exc:
            errors.append({"code": "ENGINE_REJECTED", "path": "$", "message": str(exc)})

    if "_provenance_file" not in raw:
        warnings.append({
            "code": "NO_PROVENANCE_SIDECAR",
            "path": "_provenance_file",
            "message": "add the research-package sidecar path for end-to-end lineage",
        })

    return {"valid": not errors, "errors": errors, "warnings": warnings}


def validate_file(path: str | Path) -> dict:
    file_path = Path(path)
    try:
        raw = json.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {
            "valid": False,
            "errors": [{"code": "INVALID_JSON", "path": str(file_path), "message": str(exc)}],
            "warnings": [],
        }
    result = validate_data(raw)
    result["file"] = str(file_path)
    result["schema"] = "templates/schemas/assumptions.schema.json"
    return result


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate assumptions against the live DCF input contract.")
    parser.add_argument("file", help="assumptions JSON")
    parser.add_argument("--json", action="store_true", help="emit machine-readable result")
    args = parser.parse_args(argv)
    result = validate_file(args.file)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        label = "PASS" if result["valid"] else "BLOCKED"
        print(f"{label}: {args.file}")
        for issue in result["errors"] + result["warnings"]:
            print(f"  {issue['code']} [{issue['path']}]: {issue['message']}")
    return 0 if result["valid"] else 2


if __name__ == "__main__":
    raise SystemExit(_main())
