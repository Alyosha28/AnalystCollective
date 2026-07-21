"""Validate provenance, readiness, disclosure truthfulness, and artifact lineage."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from dataclasses import dataclass, asdict
from datetime import date, datetime
from pathlib import Path
from typing import Any


SCHEMA_VERSION = "equity-research-package.v1"
MODES = {"full_initiation", "focused_valuation", "critique", "refresh", "research_skeleton"}
AUDIENCES = {"long_only", "buy_side", "sell_side", "model_first", "general"}
UNDERWRITING = {"preliminary", "target_ready", "ownership_ready"}
CIRCULATION = {"internal", "external"}
DISCLOSURE_MODES = {"internal_research", "publication_style_unverified", "verified_external_circulation"}
TIERS = {"T0", "T1", "T2", "T3", "T4"}
EVIDENCE_LABELS = {
    "reported", "management_guidance", "provider_snapshot", "provider_consensus",
    "derived_calculation", "model_assumption", "derived_proxy",
}
SOURCE_REF = re.compile(r"\bSRC-[A-Za-z0-9_-]+\b")
CONFLICT_SEVERITIES = {"low", "medium", "high", "critical"}
CONFLICT_STATUSES = {"open", "resolved", "accepted_uncertainty"}
PLACEHOLDER = re.compile(r"^(?:tbd|unknown|n/?a|none|xx+|placeholder|to be confirmed)$", re.IGNORECASE)


@dataclass(frozen=True)
class Issue:
    severity: str
    code: str
    path: str
    message: str


def _issue(issues: list[Issue], severity: str, code: str, path: str, message: str) -> None:
    issues.append(Issue(severity, code, path, message))


def _required(obj: Any, names: tuple[str, ...], path: str, issues: list[Issue]) -> None:
    if not isinstance(obj, dict):
        _issue(issues, "ERROR", "SCHEMA_INVALID", path, "must be an object")
        return
    for name in names:
        if name not in obj or obj[name] in (None, ""):
            _issue(issues, "ERROR", "SCHEMA_INVALID", f"{path}.{name}", "required field is missing")


def _valid_date(value: Any, path: str, issues: list[Issue], with_time: bool = False) -> None:
    try:
        if with_time:
            datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        else:
            date.fromisoformat(str(value))
    except (TypeError, ValueError):
        _issue(issues, "ERROR", "SCHEMA_INVALID", path, "invalid ISO date" + ("-time" if with_time else ""))


def _known_refs(values: Any, known: set[str], path: str, issues: list[Issue]) -> None:
    if not isinstance(values, list):
        _issue(issues, "ERROR", "SCHEMA_INVALID", path, "must be an array of source IDs")
        return
    if len(values) != len(set(map(str, values))):
        _issue(issues, "ERROR", "SCHEMA_INVALID", path, "source IDs must be unique")
    for source_id in values:
        if not isinstance(source_id, str):
            _issue(issues, "ERROR", "SCHEMA_INVALID", path, "source IDs must be strings")
            continue
        if source_id not in known:
            _issue(issues, "ERROR", "DANGLING_SOURCE_ID", path, f"unknown source ID '{source_id}'")


def _number(
    value: Any,
    path: str,
    issues: list[Issue],
    *,
    positive: bool = False,
    nonnegative: bool = False,
) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        _issue(issues, "ERROR", "SCHEMA_INVALID", path, "must be a finite number")
        return False
    if positive and value <= 0:
        _issue(issues, "ERROR", "SCHEMA_INVALID", path, "must be greater than zero")
        return False
    if nonnegative and value < 0:
        _issue(issues, "ERROR", "SCHEMA_INVALID", path, "must be non-negative")
        return False
    return True


def _equivalent(left: Any, right: Any) -> bool:
    """Compare JSON values while treating numerically equal ints/floats alike."""
    if (
        not isinstance(left, bool) and isinstance(left, (int, float))
        and not isinstance(right, bool) and isinstance(right, (int, float))
    ):
        return math.isclose(float(left), float(right), rel_tol=1e-9, abs_tol=1e-9)
    return left == right


def _segment_leaf_inputs(segments: Any) -> dict[str, Any]:
    """Return stable leaf paths for segment model inputs."""
    out: dict[str, Any] = {}
    if not isinstance(segments, list):
        return out
    for index, segment in enumerate(segments):
        if not isinstance(segment, dict):
            continue
        for key, value in segment.items():
            if key.startswith("_"):
                continue
            if isinstance(value, list):
                for item_index, item in enumerate(value):
                    out[f"segments[{index}].{key}[{item_index}]"] = item
            else:
                out[f"segments[{index}].{key}"] = value
    return out


def _hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_data(data: Any, package_path: Path | None = None, assumptions_path: Path | None = None) -> dict:
    issues: list[Issue] = []
    if not isinstance(data, dict):
        _issue(issues, "ERROR", "SCHEMA_INVALID", "$", "root must be an object")
        return _result(issues, "preliminary")

    if data.get("schema_version") != SCHEMA_VERSION:
        _issue(issues, "ERROR", "SCHEMA_INVALID", "schema_version", f"must equal '{SCHEMA_VERSION}'")

    coverage = data.get("coverage")
    issuer = data.get("issuer")
    market = data.get("market_snapshot")
    disclosure = data.get("disclosure")
    _required(coverage, ("mode", "audience", "underwriting_status", "circulation_status", "as_of"), "coverage", issues)
    _required(issuer, ("company", "ticker", "exchange", "security_type", "reporting_currency"), "issuer", issues)
    _required(market, (), "market_snapshot", issues)
    _required(disclosure, ("mode", "verified_by_user"), "disclosure", issues)

    coverage = coverage if isinstance(coverage, dict) else {}
    issuer = issuer if isinstance(issuer, dict) else {}
    market = market if isinstance(market, dict) else {}
    disclosure = disclosure if isinstance(disclosure, dict) else {}
    mode = coverage.get("mode")
    audience = coverage.get("audience")
    underwriting = coverage.get("underwriting_status", "preliminary")
    circulation = coverage.get("circulation_status")
    if mode not in MODES:
        _issue(issues, "ERROR", "SCHEMA_INVALID", "coverage.mode", f"expected one of {sorted(MODES)}")
    if audience not in AUDIENCES:
        _issue(issues, "ERROR", "SCHEMA_INVALID", "coverage.audience", f"expected one of {sorted(AUDIENCES)}")
    if underwriting not in UNDERWRITING:
        _issue(issues, "ERROR", "SCHEMA_INVALID", "coverage.underwriting_status", f"expected one of {sorted(UNDERWRITING)}")
    if circulation not in CIRCULATION:
        _issue(issues, "ERROR", "SCHEMA_INVALID", "coverage.circulation_status", f"expected one of {sorted(CIRCULATION)}")
    if coverage.get("as_of") is not None:
        _valid_date(coverage["as_of"], "coverage.as_of", issues)
    for field in ("company", "ticker", "exchange", "security_type", "reporting_currency"):
        value = issuer.get(field)
        minimum = 3 if field == "reporting_currency" else 1
        if (
            not isinstance(value, str)
            or len(value.strip()) < minimum
            or PLACEHOLDER.fullmatch(value.strip())
        ):
            _issue(issues, "ERROR", "SCHEMA_INVALID", f"issuer.{field}", "must be a non-placeholder string")
    if issuer.get("adr_ratio") is not None:
        _number(issuer["adr_ratio"], "issuer.adr_ratio", issues, positive=True)

    sources = data.get("sources")
    if not isinstance(sources, list):
        _issue(issues, "ERROR", "SCHEMA_INVALID", "sources", "must be an array")
        sources = []
    source_ids: set[str] = set()
    source_by_id: dict[str, dict] = {}
    for index, source in enumerate(sources):
        path = f"sources[{index}]"
        _required(source, ("source_id", "source_type", "reliability_tier", "title", "publisher", "locator", "as_of", "retrieved_at", "freshness_status"), path, issues)
        if not isinstance(source, dict):
            continue
        source_id = source.get("source_id")
        if not isinstance(source_id, str) or not re.fullmatch(r"SRC-[A-Za-z0-9_-]+", source_id):
            _issue(issues, "ERROR", "SCHEMA_INVALID", f"{path}.source_id", "use stable ID format SRC-...")
        if isinstance(source_id, str):
            if source_id in source_ids:
                _issue(issues, "ERROR", "DUPLICATE_ID", f"{path}.source_id", f"duplicate source ID '{source_id}'")
            else:
                source_ids.add(source_id)
                source_by_id[source_id] = source
            if source_id == "SRC-UNSPECIFIED":
                _issue(issues, "ERROR", "SRC_UNSPECIFIED", f"{path}.source_id", "placeholder source IDs are forbidden")
        if source.get("reliability_tier") not in TIERS:
            _issue(issues, "ERROR", "SCHEMA_INVALID", f"{path}.reliability_tier", "expected T0-T4")
        if source.get("freshness_status") not in {"current", "stale", "not_applicable"}:
            _issue(issues, "ERROR", "SCHEMA_INVALID", f"{path}.freshness_status", "expected current, stale, or not_applicable")
        if source.get("as_of") is not None:
            _valid_date(source["as_of"], f"{path}.as_of", issues)
        if source.get("retrieved_at") is not None:
            _valid_date(source["retrieved_at"], f"{path}.retrieved_at", issues, with_time=True)
        for field in ("source_type", "title", "publisher", "locator"):
            value = source.get(field)
            if not isinstance(value, str) or not value.strip():
                _issue(issues, "ERROR", "SCHEMA_INVALID", f"{path}.{field}", "must be a non-empty string")

    market_source_ids = market.get("source_ids", [])
    _known_refs(market_source_ids, source_ids, "market_snapshot.source_ids", issues)
    material_source_ids = {
        source_id for source_id in market_source_ids if isinstance(source_id, str)
    } if isinstance(market_source_ids, list) else set()

    assumptions = data.get("assumptions")
    if not isinstance(assumptions, list):
        _issue(issues, "ERROR", "SCHEMA_INVALID", "assumptions", "must be an array")
        assumptions = []
    registered_inputs: set[str] = set()
    registered_values: dict[str, Any] = {}
    for index, item in enumerate(assumptions):
        path = f"assumptions[{index}]"
        _required(item, ("input_path", "value", "unit", "as_of", "evidence_label", "source_ids", "basis", "transformation"), path, issues)
        if not isinstance(item, dict):
            continue
        input_path = item.get("input_path")
        if not isinstance(input_path, str) or not input_path.strip():
            _issue(issues, "ERROR", "SCHEMA_INVALID", f"{path}.input_path", "must be a non-empty string")
        if isinstance(input_path, str):
            if input_path in registered_inputs:
                _issue(issues, "ERROR", "DUPLICATE_ID", f"{path}.input_path", f"duplicate input path '{input_path}'")
            else:
                registered_inputs.add(input_path)
                registered_values[input_path] = item.get("value")
        label = item.get("evidence_label")
        if label not in EVIDENCE_LABELS:
            _issue(issues, "ERROR", "SCHEMA_INVALID", f"{path}.evidence_label", "unknown evidence label")
        refs = item.get("source_ids")
        if not refs:
            _issue(issues, "ERROR", "MISSING_INPUT_PROVENANCE", f"{path}.source_ids", "every material input needs at least one source")
        else:
            _known_refs(refs, source_ids, f"{path}.source_ids", issues)
            if isinstance(refs, list):
                material_source_ids.update(ref for ref in refs if isinstance(ref, str))
        if label == "provider_consensus" and any(
            source_by_id.get(ref, {}).get("reliability_tier") in {"T3", "T4"}
            or source_by_id.get(ref, {}).get("source_type") not in {
                "consensus_provider", "market_data_aggregator", "broker_consensus",
            }
            for ref in (refs or []) if isinstance(ref, str)
        ):
            _issue(issues, "ERROR", "MISLABELED_CONSENSUS", path, "derived or proxy data cannot be labelled provider consensus")
        for field in ("unit", "basis", "transformation"):
            value = item.get(field)
            if not isinstance(value, str) or not value.strip():
                _issue(issues, "ERROR", "SCHEMA_INVALID", f"{path}.{field}", "must be a non-empty string")
        if item.get("as_of") is not None:
            _valid_date(item["as_of"], f"{path}.as_of", issues)

    conflicts = data.get("conflicts")
    if not isinstance(conflicts, list):
        _issue(issues, "ERROR", "SCHEMA_INVALID", "conflicts", "must be an array")
        conflicts = []
    conflict_ids: set[str] = set()
    for index, conflict in enumerate(conflicts):
        path = f"conflicts[{index}]"
        _required(conflict, ("conflict_id", "input_path", "source_ids", "severity", "status", "resolution_basis"), path, issues)
        if not isinstance(conflict, dict):
            continue
        conflict_id = conflict.get("conflict_id")
        if not isinstance(conflict_id, str) or not conflict_id.strip():
            _issue(issues, "ERROR", "SCHEMA_INVALID", f"{path}.conflict_id", "must be a non-empty string")
        elif conflict_id in conflict_ids:
            _issue(issues, "ERROR", "DUPLICATE_ID", f"{path}.conflict_id", f"duplicate conflict ID '{conflict_id}'")
        else:
            conflict_ids.add(conflict_id)
        refs = conflict.get("source_ids", [])
        _known_refs(refs, source_ids, f"{path}.source_ids", issues)
        if not isinstance(refs, list) or len(set(map(str, refs))) < 2:
            _issue(issues, "ERROR", "SCHEMA_INVALID", f"{path}.source_ids", "a conflict requires at least two distinct sources")
        if conflict.get("severity") not in CONFLICT_SEVERITIES:
            _issue(issues, "ERROR", "SCHEMA_INVALID", f"{path}.severity", f"expected one of {sorted(CONFLICT_SEVERITIES)}")
        if conflict.get("status") not in CONFLICT_STATUSES:
            _issue(issues, "ERROR", "SCHEMA_INVALID", f"{path}.status", f"expected one of {sorted(CONFLICT_STATUSES)}")
        if conflict.get("status") == "open" and conflict.get("severity") in {"high", "critical"}:
            severity = "ERROR" if underwriting in {"target_ready", "ownership_ready"} else "WARN"
            _issue(issues, severity, "OPEN_MATERIAL_CONFLICT", path, "material conflict must be resolved before a formal target")

    formal = underwriting in {"target_ready", "ownership_ready"}
    if formal and not assumptions:
        _issue(issues, "ERROR", "MISSING_INPUT_PROVENANCE", "assumptions", "formal readiness requires a non-empty assumption register")
    if formal and assumptions_path is None:
        _issue(issues, "ERROR", "MISSING_ASSUMPTIONS_CROSSCHECK", "assumptions", "formal readiness requires --assumptions to cross-check model values")
    market_required = ("price", "price_as_of", "currency", "diluted_shares", "shares_as_of", "cash", "debt", "balance_sheet_as_of", "source_ids")
    for field in market_required:
        if market.get(field) in (None, "", []):
            severity = "ERROR" if formal else "WARN"
            _issue(issues, severity, "MISSING_MARKET_SNAPSHOT", f"market_snapshot.{field}", "required before publishing a formal target")
    for field in ("price", "diluted_shares"):
        if market.get(field) is not None:
            _number(market[field], f"market_snapshot.{field}", issues, positive=True)
    for field in ("cash", "debt"):
        if market.get(field) is not None:
            _number(market[field], f"market_snapshot.{field}", issues, nonnegative=True)
    if market.get("currency") is not None and (
        not isinstance(market["currency"], str) or len(market["currency"].strip()) < 3
    ):
        _issue(issues, "ERROR", "SCHEMA_INVALID", "market_snapshot.currency", "must be a currency code/name of at least three characters")
    if market.get("price_as_of") is not None:
        _valid_date(market["price_as_of"], "market_snapshot.price_as_of", issues, with_time=True)
    for field in ("shares_as_of", "balance_sheet_as_of"):
        if market.get(field) is not None:
            _valid_date(market[field], f"market_snapshot.{field}", issues)

    if formal:
        for source in sources:
            if not isinstance(source, dict) or source.get("source_id") not in material_source_ids:
                continue
            if source.get("freshness_status") == "stale":
                _issue(issues, "ERROR", "STALE_MATERIAL_INPUT", "sources", "formal target cannot rely on an unwaived stale source")
            if source.get("reliability_tier") == "T4":
                _issue(issues, "ERROR", "T4_FORMAL_TARGET", "sources", "T4 proxy data cannot support a formal target")

    disclosure_mode = disclosure.get("mode")
    if disclosure_mode not in DISCLOSURE_MODES:
        _issue(issues, "ERROR", "SCHEMA_INVALID", "disclosure.mode", f"expected one of {sorted(DISCLOSURE_MODES)}")
    if not isinstance(disclosure.get("verified_by_user"), bool):
        _issue(issues, "ERROR", "SCHEMA_INVALID", "disclosure.verified_by_user", "must be a boolean")
    if circulation == "external":
        if disclosure_mode != "verified_external_circulation" or disclosure.get("verified_by_user") is not True:
            _issue(issues, "ERROR", "UNVERIFIED_EXTERNAL_DISCLOSURE", "disclosure", "external circulation requires user-verified disclosure context")
        for field in ("analyst_name", "firm_name"):
            value = disclosure.get(field)
            if not isinstance(value, str) or not value.strip() or PLACEHOLDER.fullmatch(value.strip()):
                _issue(issues, "ERROR", "UNVERIFIED_EXTERNAL_DISCLOSURE", f"disclosure.{field}", "verified external circulation requires a non-placeholder user-supplied identity")
        for field in ("conflicts_verified", "rating_distribution_verified"):
            if disclosure.get(field) is not True:
                _issue(issues, "ERROR", "UNVERIFIED_EXTERNAL_DISCLOSURE", f"disclosure.{field}", "must be the boolean true after user verification")
    elif disclosure_mode == "verified_external_circulation" and disclosure.get("verified_by_user") is not True:
        _issue(issues, "ERROR", "UNVERIFIED_EXTERNAL_DISCLOSURE", "disclosure.verified_by_user", "cannot claim verified disclosure without user confirmation")

    if underwriting == "ownership_ready":
        liquidity = data.get("liquidity")
        monitoring = data.get("monitoring")
        _required(liquidity, ("adv_20d", "adv_as_of", "source_ids"), "liquidity", issues)
        _required(monitoring, ("revisit_by", "catalysts", "thesis_breakers"), "monitoring", issues)
        if isinstance(liquidity, dict):
            _known_refs(liquidity.get("source_ids", []), source_ids, "liquidity.source_ids", issues)
            if liquidity.get("adv_20d") is not None:
                _number(liquidity["adv_20d"], "liquidity.adv_20d", issues, positive=True)
            if not liquidity.get("source_ids"):
                _issue(issues, "ERROR", "SCHEMA_INVALID", "liquidity.source_ids", "must contain at least one source ID")
            if liquidity.get("adv_as_of") is not None:
                _valid_date(liquidity["adv_as_of"], "liquidity.adv_as_of", issues)
        if isinstance(monitoring, dict) and monitoring.get("revisit_by") is not None:
            _valid_date(monitoring["revisit_by"], "monitoring.revisit_by", issues)
        if isinstance(monitoring, dict):
            for field in ("catalysts", "thesis_breakers"):
                values = monitoring.get(field)
                if not isinstance(values, list) or not values or not all(isinstance(item, str) and item.strip() for item in values):
                    _issue(issues, "ERROR", "SCHEMA_INVALID", f"monitoring.{field}", f"must contain at least one non-empty {field.replace('_', ' ')}")

    if assumptions_path is not None:
        try:
            raw_assumptions = json.loads(assumptions_path.read_text(encoding="utf-8"))
            if not isinstance(raw_assumptions, dict):
                raise ValueError("assumptions root must be an object")
            expected_inputs = {
                key: value for key, value in raw_assumptions.items()
                if not key.startswith("_") and key not in {"company", "valuation_date", "segments"}
            }
            if "segments" in raw_assumptions:
                # A whole-array register entry is accepted; otherwise require and
                # compare every stable segment leaf path.
                if "segments" in registered_values:
                    expected_inputs["segments"] = raw_assumptions["segments"]
                else:
                    expected_inputs.update(_segment_leaf_inputs(raw_assumptions["segments"]))
            for input_path in sorted(set(expected_inputs) - registered_inputs):
                _issue(issues, "ERROR", "MISSING_INPUT_PROVENANCE", input_path, "model input is absent from assumption register")
            for input_path in sorted(set(expected_inputs) & registered_inputs):
                if not _equivalent(expected_inputs[input_path], registered_values[input_path]):
                    _issue(
                        issues, "ERROR", "ASSUMPTION_VALUE_MISMATCH", input_path,
                        f"registered value {registered_values[input_path]!r} does not match model value {expected_inputs[input_path]!r}",
                    )

            identity_pairs = (
                ("company", raw_assumptions.get("company"), issuer.get("company")),
                ("valuation_date", raw_assumptions.get("valuation_date"), coverage.get("as_of")),
                ("shares_outstanding", raw_assumptions.get("shares_outstanding"), market.get("diluted_shares")),
                ("cash", raw_assumptions.get("cash"), market.get("cash")),
                ("debt", raw_assumptions.get("debt"), market.get("debt")),
            )
            for label, model_value, package_value in identity_pairs:
                if model_value is not None and package_value is not None and not _equivalent(model_value, package_value):
                    _issue(
                        issues, "ERROR", "MODEL_PACKAGE_MISMATCH", label,
                        f"model value {model_value!r} does not match package value {package_value!r}",
                    )
            if "terminal_growth" in raw_assumptions:
                risk = data.get("risk_snapshot")
                _required(risk, ("risk_free_rate", "as_of", "source_ids"), "risk_snapshot", issues)
                if isinstance(risk, dict):
                    _known_refs(risk.get("source_ids", []), source_ids, "risk_snapshot.source_ids", issues)
                    if risk.get("as_of") is not None:
                        _valid_date(risk["as_of"], "risk_snapshot.as_of", issues)
                    if risk.get("risk_free_rate") is not None and _number(
                        risk["risk_free_rate"], "risk_snapshot.risk_free_rate", issues, nonnegative=True,
                    ):
                        terminal_growth = raw_assumptions.get("terminal_growth")
                        if isinstance(terminal_growth, (int, float)) and not isinstance(terminal_growth, bool):
                            if terminal_growth > risk["risk_free_rate"]:
                                _issue(
                                    issues, "ERROR", "TERMINAL_GROWTH_ABOVE_RISK_FREE",
                                    "terminal_growth", "terminal growth must not exceed the dated risk-free rate",
                                )
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            _issue(issues, "ERROR", "INVALID_ASSUMPTIONS", str(assumptions_path), str(exc))

    base_dir = package_path.parent if package_path is not None else Path.cwd()
    artifacts = data.get("artifacts", [])
    if not isinstance(artifacts, list):
        _issue(issues, "ERROR", "SCHEMA_INVALID", "artifacts", "must be an array")
        artifacts = []
    for index, artifact in enumerate(artifacts):
        path = f"artifacts[{index}]"
        _required(artifact, ("role", "path", "sha256"), path, issues)
        if not isinstance(artifact, dict):
            continue
        artifact_role = artifact.get("role")
        artifact_location = artifact.get("path")
        expected_hash = artifact.get("sha256")
        if not isinstance(artifact_role, str) or not artifact_role.strip():
            _issue(issues, "ERROR", "SCHEMA_INVALID", f"{path}.role", "must be a non-empty string")
        if not isinstance(artifact_location, str) or not artifact_location.strip():
            _issue(issues, "ERROR", "SCHEMA_INVALID", f"{path}.path", "must be a non-empty string")
            continue
        if not isinstance(expected_hash, str) or not re.fullmatch(r"[A-Fa-f0-9]{64}", expected_hash):
            _issue(issues, "ERROR", "SCHEMA_INVALID", f"{path}.sha256", "must be a 64-character SHA-256 hex digest")
            continue
        resolved_base = base_dir.resolve()
        artifact_path = (resolved_base / artifact_location).resolve()
        try:
            artifact_path.relative_to(resolved_base)
        except ValueError:
            _issue(
                issues, "ERROR", "ARTIFACT_PATH_ESCAPE", f"{path}.path",
                "artifact paths must remain inside the research-package directory",
            )
            continue
        if not artifact_path.is_file():
            _issue(issues, "ERROR", "MISSING_ARTIFACT", f"{path}.path", str(artifact_path))
            continue
        expected = expected_hash.lower()
        actual = _hash(artifact_path)
        if expected != actual:
            _issue(issues, "ERROR", "ARTIFACT_HASH_MISMATCH", f"{path}.sha256", f"expected {expected}, got {actual}")
        if artifact_role == "report":
            report_refs = set(SOURCE_REF.findall(artifact_path.read_text(encoding="utf-8")))
            for unknown in sorted(report_refs - source_ids):
                _issue(issues, "ERROR", "REPORT_UNKNOWN_SOURCE_ID", f"{path}.path", f"report references unknown source '{unknown}'")

    return _result(issues, underwriting)


def _result(issues: list[Issue], underwriting: str) -> dict:
    errors = [asdict(issue) for issue in issues if issue.severity == "ERROR"]
    warnings = [asdict(issue) for issue in issues if issue.severity == "WARN"]
    if errors:
        status = "BLOCKED"
    elif underwriting == "preliminary" or warnings:
        status = "PRELIMINARY"
    else:
        status = "READY"
    return {"valid": not errors, "status": status, "errors": errors, "warnings": warnings}


def validate_file(package: str | Path, assumptions: str | Path | None = None) -> dict:
    package_path = Path(package)
    try:
        data = json.loads(package_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return _result([Issue("ERROR", "INVALID_JSON", str(package_path), str(exc))], "preliminary")
    assumptions_path = Path(assumptions) if assumptions is not None else None
    result = validate_data(data, package_path=package_path, assumptions_path=assumptions_path)
    result["file"] = str(package_path)
    result["schema"] = "templates/schemas/research-package.schema.json"
    return result


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a public-equity research package sidecar.")
    parser.add_argument("package", help="research-package JSON")
    parser.add_argument("--assumptions", help="cross-check every model input against the assumption register")
    parser.add_argument("--json", action="store_true", help="emit machine-readable result")
    args = parser.parse_args(argv)
    result = validate_file(args.package, assumptions=args.assumptions)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(f"{result['status']}: {args.package}")
        for issue in result["errors"] + result["warnings"]:
            print(f"  {issue['code']} [{issue['path']}]: {issue['message']}")
    return 0 if result["valid"] else 2


if __name__ == "__main__":
    raise SystemExit(_main())
