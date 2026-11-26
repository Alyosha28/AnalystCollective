"""Combine audit gate results into a non-waivable release decision."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


PASS_VALUES = {"PASS", "READY"}
SCHEMA_VERSION = "equity-audit-state.v1"
REQUIRED_TYPE_A_GATES = {
    "assumptions",
    "research_package",
    "valuation",
    "lint",
    "charts",
    "pdf",
    "artifacts",
}
DISCLOSURE_MODES = {
    "internal_research",
    "publication_style_unverified",
    "verified_external_circulation",
}


def _nonnegative_int(value: Any, label: str, reasons: list[str]) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        reasons.append(f"{label} must be a non-negative integer")
        return 0
    return value


def _type_a_passes(gate: str, result: Any, underwriting: str) -> tuple[bool, str]:
    if isinstance(result, dict):
        if result.get("valid") is False:
            return False, "valid=false"
        value = result.get("status")
        normalized = str(value).upper()
        if gate == "research_package" and normalized == "PRELIMINARY":
            return underwriting == "preliminary", normalized
    else:
        value = result
        normalized = str(value).upper()
    return normalized in PASS_VALUES, normalized


def decide(state: Any) -> dict:
    if not isinstance(state, dict):
        return _blocked(["audit state must be an object"])

    reasons: list[str] = []
    if state.get("schema_version") != SCHEMA_VERSION:
        reasons.append(f"schema_version must equal {SCHEMA_VERSION!r}")
    underwriting = state.get("underwriting_status")
    circulation = state.get("circulation_status")
    disclosure_mode = state.get("disclosure_mode")
    disclosure_verified = state.get("disclosure_verified_by_user") is True

    if underwriting not in {"preliminary", "target_ready", "ownership_ready"}:
        reasons.append(f"invalid or missing underwriting_status: {underwriting!r}")
    if circulation not in {"internal", "external"}:
        reasons.append(f"invalid or missing circulation_status: {circulation!r}")
    if disclosure_mode not in DISCLOSURE_MODES:
        reasons.append(f"invalid or missing disclosure_mode: {disclosure_mode!r}")
    if not isinstance(state.get("disclosure_verified_by_user"), bool):
        reasons.append("disclosure_verified_by_user must be a boolean")

    type_a = state.get("type_a")
    if not isinstance(type_a, dict):
        reasons.append("Type-A gate results are missing")
    else:
        missing = sorted(REQUIRED_TYPE_A_GATES - set(type_a))
        unknown = sorted(set(type_a) - REQUIRED_TYPE_A_GATES)
        if missing:
            reasons.append("missing Type-A gates: " + ", ".join(missing))
        if unknown:
            reasons.append("unknown Type-A gates: " + ", ".join(unknown))
        for gate in sorted(REQUIRED_TYPE_A_GATES & set(type_a)):
            passed, value = _type_a_passes(gate, type_a[gate], underwriting)
            if not passed:
                reasons.append(f"Type-A gate '{gate}' is {value!r}, not PASS")

    type_b = state.get("type_b")
    if not isinstance(type_b, dict):
        reasons.append("Type-B review object is missing")
        type_b = {}
    type_b_status = str(type_b.get("review_status", "MISSING")).upper()
    reviewer_family = str(type_b.get("reviewer_family", "")).strip()
    dimensions = type_b.get("dimensions")
    critical_count = _nonnegative_int(type_b.get("critical_count"), "type_b.critical_count", reasons)
    high_count = _nonnegative_int(type_b.get("high_count"), "type_b.high_count", reasons)
    if type_b_status not in {"PASS", "UNVERIFIED"}:
        reasons.append(f"Type-B gate is {type_b_status}, not PASS/UNVERIFIED")
    if dimensions != 8:
        reasons.append("Type-B review requires dimensions=8")
    if type_b_status == "PASS":
        if (
            not reviewer_family
            or reviewer_family.lower() in {"self", "same-family", "same_family", "codex-primary"}
        ):
            reasons.append("Type-B PASS requires an independent reviewer_family")

    if critical_count:
        reasons.append(f"{critical_count} unresolved CRITICAL finding(s)")

    blockers = state.get("blockers")
    if not isinstance(blockers, list):
        reasons.append("blockers must be an array")
        blockers = []
    elif blockers:
        reasons.extend(f"blocker: {item}" for item in blockers)

    if circulation == "external" and not disclosure_verified:
        reasons.append("external disclosure context is not user-verified")
    if circulation == "external" and disclosure_mode != "verified_external_circulation":
        reasons.append("external circulation requires verified_external_circulation disclosure mode")
    if circulation == "external" and type_b_status != "PASS":
        reasons.append(f"external circulation requires Type-B PASS, got {type_b_status}")
    if circulation == "internal" and disclosure_mode == "verified_external_circulation" and not disclosure_verified:
        reasons.append("verified disclosure mode requires disclosure_verified_by_user=true")
    if high_count and underwriting in {"target_ready", "ownership_ready"}:
        reasons.append(f"{high_count} unresolved HIGH finding(s) block a formal call")

    if reasons:
        return _blocked(reasons)

    if underwriting == "preliminary":
        return {
            "release_decision": "DRAFT_ONLY",
            "eligible_for_formal_call": False,
            "eligible_for_external_release": False,
            "reasons": ["underwriting status is preliminary"],
        }

    if type_b_status != "PASS":
        return {
            "release_decision": "INTERNAL_UNVERIFIED",
            "eligible_for_formal_call": True,
            "eligible_for_external_release": False,
            "reasons": [f"Type-B review is {type_b_status}"],
        }

    return {
        "release_decision": "READY",
        "eligible_for_formal_call": True,
        "eligible_for_external_release": circulation == "external" and disclosure_verified,
        "reasons": [],
    }


def _blocked(reasons: list[str]) -> dict:
    return {
        "release_decision": "BLOCKED",
        "eligible_for_formal_call": False,
        "eligible_for_external_release": False,
        "reasons": reasons,
    }


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compute the final research release decision.")
    parser.add_argument("audit_state", help="JSON file containing gate results")
    parser.add_argument("--json", action="store_true", help="emit compact machine-readable output")
    args = parser.parse_args(argv)
    try:
        state = json.loads(Path(args.audit_state).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        result = _blocked([str(exc)])
    else:
        result = decide(state)
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["release_decision"] in {"READY", "INTERNAL_UNVERIFIED"} else 3


if __name__ == "__main__":
    raise SystemExit(_main())
