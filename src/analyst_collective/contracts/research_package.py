"""Validate provenance, readiness, disclosure truthfulness, and artifact lineage."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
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
    "reported",
    "management_guidance",
    "provider_snapshot",
    "provider_consensus",
    "derived_calculation",
    "model_assumption",
    "derived_proxy",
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
        _required(
            source,
            (
                "source_id", "source_type", "reliability_tier", "title", "publisher",
                "locator", "as_of", "retrieved_at", "freshness_status",
            ),
            path,
            issues,
        )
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


def validate_package(pkg_path: str | Path, assumptions_path: str | Path | None = None) -> dict:
    """Validate a research package JSON file, optionally cross-checking an assumptions JSON."""
    return validate_file(pkg_path, assumptions=assumptions_path)


def _today_iso() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_date(value: Any, fallback: str) -> str:
    if isinstance(value, str) and value.strip():
        candidate = value.strip()[:10]
        try:
            date.fromisoformat(candidate)
            return candidate
        except ValueError:
            pass
    return fallback


def _normalize_datetime(value: Any, fallback: str) -> str:
    if isinstance(value, str) and value.strip():
        try:
            datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
            return value.strip()
        except ValueError:
            candidate = _normalize_date(value, "")
            if candidate:
                return f"{candidate}T00:00:00+00:00"
    return fallback


def _auto_source_id(key: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", str(key).strip().upper()).strip("-_")
    if not slug:
        slug = "FETCH"
    if slug.startswith("SRC-AUTO-"):
        return slug
    if slug.startswith("SRC-"):
        return f"SRC-AUTO-{slug[4:]}"
    return f"SRC-AUTO-{slug}"


def _is_finite_number(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(float(value))


def _infer_unit(key: str, currency: str = "USD") -> str:
    lower = key.lower()
    if any(tok in lower for tok in ("margin", "growth", "tax", "cost_of_", "coc", "coe", "roc", "roe", "payout", "probability")):
        return "decimal"
    if "share" in lower:
        return "millions"
    if "year" in lower or "horizon" in lower:
        return "years"
    if any(tok in lower for tok in ("revenue", "cash", "debt", "book_value", "minority", "value")):
        return f"{currency} millions"
    if "sales_to_capital" in lower:
        return "ratio"
    return "unitless"


def default_package(
    ticker: str = "TICKER",
    company: str | None = None,
    *,
    exchange: str | None = None,
    security_type: str | None = None,
    reporting_currency: str | None = None,
    mode: str = "full_initiation",
    audience: str = "long_only",
    underwriting_status: str = "preliminary",
    circulation_status: str = "internal",
    as_of: str | None = None,
) -> dict[str, Any]:
    """Create a schema-valid baseline equity-research-package.v1 dictionary."""
    eff_date = _normalize_date(as_of, _today_iso())
    defaulted_issuer_fields: list[str] = []

    if isinstance(company, str) and company.strip() and not PLACEHOLDER.fullmatch(company.strip()):
        eff_company = company.strip()
        if eff_company in {"Unknown Company", "Pending Company"}:
            defaulted_issuer_fields.append("company")
    else:
        eff_company = "Unknown Company"
        defaulted_issuer_fields.append("company")

    if (
        isinstance(exchange, str)
        and exchange.strip()
        and not PLACEHOLDER.fullmatch(exchange.strip())
        and exchange.strip() != "UNASSIGNED"
    ):
        eff_exchange = exchange.strip()
    else:
        eff_exchange = "UNASSIGNED"
        defaulted_issuer_fields.append("exchange")

    if isinstance(security_type, str) and security_type.strip() and not PLACEHOLDER.fullmatch(security_type.strip()):
        eff_security_type = security_type.strip()
    else:
        eff_security_type = "common_stock"
        defaulted_issuer_fields.append("security_type")

    if (
        isinstance(reporting_currency, str)
        and len(reporting_currency.strip()) >= 3
        and not PLACEHOLDER.fullmatch(reporting_currency.strip())
    ):
        eff_ccy = reporting_currency.strip()
    else:
        eff_ccy = "USD"
        defaulted_issuer_fields.append("reporting_currency")

    eff_ticker = ticker.strip() if isinstance(ticker, str) and ticker.strip() else "TICKER"
    if eff_ticker == "TICKER":
        defaulted_issuer_fields.append("ticker")

    pkg: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "coverage": {
            "mode": mode if mode in MODES else "full_initiation",
            "audience": audience if audience in AUDIENCES else "long_only",
            "underwriting_status": underwriting_status if underwriting_status in UNDERWRITING else "preliminary",
            "circulation_status": circulation_status if circulation_status in CIRCULATION else "internal",
            "as_of": eff_date,
        },
        "issuer": {
            "company": eff_company,
            "ticker": eff_ticker,
            "exchange": eff_exchange,
            "security_type": eff_security_type,
            "reporting_currency": eff_ccy,
        },
        "market_snapshot": {
            "source_ids": [],
        },
        "sources": [],
        "assumptions": [],
        "conflicts": [],
        "disclosure": {
            "mode": "internal_research",
            "verified_by_user": False,
        },
        "artifacts": [],
    }
    if defaulted_issuer_fields:
        pkg["_defaulted_issuer_fields"] = defaulted_issuer_fields
    return pkg


def _upsert_source(sources_by_id: dict[str, dict], source: dict[str, Any]) -> str:
    sid = source["source_id"]
    sources_by_id[sid] = source
    return sid


def seed_package_from_fetch(
    pkg_path: str | Path,
    fetch_data: dict[str, Any],
    damodaran_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Populate market_snapshot, risk_snapshot, sources, and assumptions from SRC-AUTO-* fetch payloads."""
    pkg_file = Path(pkg_path)
    today = _today_iso()
    now = _now_iso()

    if pkg_file.is_file():
        package = json.loads(pkg_file.read_text(encoding="utf-8"))
    else:
        issuer_raw = fetch_data.get("_issuer_identity") or fetch_data.get("issuer") or {}
        package = default_package(
            ticker=str(issuer_raw.get("ticker") or fetch_data.get("ticker") or pkg_file.stem or "TICKER"),
            company=issuer_raw.get("company") or fetch_data.get("company"),
            exchange=issuer_raw.get("exchange") or fetch_data.get("exchange"),
            security_type=issuer_raw.get("security_type") or fetch_data.get("security_type"),
            reporting_currency=issuer_raw.get("reporting_currency") or fetch_data.get("reporting_currency"),
            as_of=fetch_data.get("valuation_date") or fetch_data.get("as_of"),
        )

    issuer = package.setdefault("issuer", {})
    issuer_in = fetch_data.get("_issuer_identity") or fetch_data.get("issuer") or {}
    defaulted_raw = package.get("_defaulted_issuer_fields")
    defaulted_fields: set[str] = (
        {str(f) for f in defaulted_raw if isinstance(f, str)}
        if isinstance(defaulted_raw, list)
        else set()
    )
    ticker_ref = str(issuer.get("ticker") or fetch_data.get("ticker") or "").strip()

    def _can_overwrite_issuer_field(field_key: str, existing: Any) -> bool:
        if not existing:
            return True
        if field_key in defaulted_fields:
            return True
        if not isinstance(existing, str):
            return False
        stripped = existing.strip()
        if not stripped or stripped in {"Unknown Company", "Pending Company", "UNASSIGNED"} or PLACEHOLDER.fullmatch(stripped):
            return True
        if field_key == "ticker" and stripped == "TICKER":
            return True
        if field_key == "company" and ticker_ref and stripped.upper() == ticker_ref.upper():
            return True
        return False

    for key in ("company", "ticker", "exchange", "security_type", "reporting_currency", "trading_currency"):
        val = issuer_in.get(key) or fetch_data.get(key)
        if isinstance(val, str) and val.strip() and not PLACEHOLDER.fullmatch(val.strip()):
            if _can_overwrite_issuer_field(key, issuer.get(key)):
                issuer[key] = val.strip()
                defaulted_fields.discard(key)

    if isinstance(defaulted_raw, list):
        if defaulted_fields:
            package["_defaulted_issuer_fields"] = sorted(defaulted_fields)
        else:
            package.pop("_defaulted_issuer_fields", None)

    if issuer_in.get("adr_ratio") is not None and _is_finite_number(issuer_in["adr_ratio"]):
        issuer["adr_ratio"] = issuer_in["adr_ratio"]
    if not issuer.get("exchange") or PLACEHOLDER.fullmatch(str(issuer.get("exchange", "")).strip()):
        issuer["exchange"] = "UNASSIGNED"
    if not issuer.get("security_type"):
        issuer["security_type"] = "common_stock"
    reporting_ccy = str(issuer.get("reporting_currency") or "USD")

    coverage = package.setdefault("coverage", {})
    if fetch_data.get("valuation_date") or fetch_data.get("as_of"):
        coverage["as_of"] = _normalize_date(fetch_data.get("valuation_date") or fetch_data.get("as_of"), coverage.get("as_of", today))

    sources_by_id: dict[str, dict[str, Any]] = {
        s["source_id"]: dict(s)
        for s in package.get("sources", [])
        if isinstance(s, dict) and isinstance(s.get("source_id"), str)
    }

    provenance = fetch_data.get("_provenance") or fetch_data.get("provenance") or {}
    raw_sources = fetch_data.get("_sources") or fetch_data.get("sources") or {}

    def _register_provenance_source(key: str, meta: dict[str, Any]) -> str:
        sid = _auto_source_id(meta.get("source_id") or key)
        tier = meta.get("reliability_tier") or "T3"
        if tier not in TIERS:
            tier = "T3"
        freshness = meta.get("freshness_status") or "current"
        if freshness not in {"current", "stale", "not_applicable"}:
            freshness = "current"
        source_type = str(meta.get("source_type") or "provider_snapshot")
        locator = str(meta.get("locator") or meta.get("url") or f"auto://{key}")
        publisher = str(meta.get("publisher") or meta.get("provider") or source_type)
        title = str(meta.get("title") or f"Auto-fetched {key}")
        as_of_val = _normalize_date(meta.get("as_of"), today)
        retrieved_val = _normalize_datetime(meta.get("retrieved_at"), now)
        return _upsert_source(
            sources_by_id,
            {
                "source_id": sid,
                "source_type": source_type,
                "reliability_tier": tier,
                "title": title,
                "publisher": publisher,
                "locator": locator,
                "as_of": as_of_val,
                "retrieved_at": retrieved_val,
                "freshness_status": freshness,
            },
        )

    if isinstance(raw_sources, dict):
        for s_key, s_meta in raw_sources.items():
            if isinstance(s_meta, dict):
                _register_provenance_source(s_key, s_meta)
    elif isinstance(raw_sources, list):
        for idx, s_meta in enumerate(raw_sources):
            if isinstance(s_meta, dict):
                _register_provenance_source(str(s_meta.get("source_id") or f"FETCH-{idx}"), s_meta)

    field_source_map: dict[str, list[str]] = {}
    if isinstance(provenance, dict):
        for field_name, meta in provenance.items():
            if isinstance(meta, dict):
                sid = _register_provenance_source(field_name, meta)
                field_source_map[field_name] = [sid]

    market_in = fetch_data.get("_market_snapshot") or fetch_data.get("market_snapshot") or {}
    market = package.setdefault("market_snapshot", {})
    market_source_ids = set(market.get("source_ids") or [])
    for field_name, target_name in (
        ("price", "price"),
        ("diluted_shares", "diluted_shares"),
        ("cash", "cash"),
        ("debt", "debt"),
    ):
        val = market_in.get(field_name)
        if val is None and field_name == "price":
            val = fetch_data.get("_price")
        if val is None and field_name == "diluted_shares":
            val = fetch_data.get("shares_outstanding")
        if val is None and field_name in {"cash", "debt"}:
            val = fetch_data.get(field_name)
        if _is_finite_number(val):
            market[target_name] = float(val)
    fetched_market_ccy = (
        market_in.get("currency")
        or market_in.get("trading_currency")
        or fetch_data.get("trading_currency")
        or issuer_in.get("trading_currency")
    )
    if (
        isinstance(fetched_market_ccy, str)
        and fetched_market_ccy.strip()
        and not PLACEHOLDER.fullmatch(fetched_market_ccy.strip())
    ):
        market["currency"] = fetched_market_ccy.strip()
    elif not market.get("currency"):
        market["currency"] = str(issuer.get("trading_currency") or reporting_ccy)
    if market_in.get("price_as_of"):
        market["price_as_of"] = _normalize_datetime(market_in["price_as_of"], now)
    elif market.get("price") is not None and not market.get("price_as_of"):
        market["price_as_of"] = now
    if market_in.get("shares_as_of"):
        market["shares_as_of"] = _normalize_date(market_in["shares_as_of"], today)
    elif market.get("diluted_shares") is not None and not market.get("shares_as_of"):
        market["shares_as_of"] = coverage.get("as_of", today)
    if market_in.get("balance_sheet_as_of"):
        market["balance_sheet_as_of"] = _normalize_date(market_in["balance_sheet_as_of"], today)
    elif (market.get("cash") is not None or market.get("debt") is not None) and not market.get("balance_sheet_as_of"):
        market["balance_sheet_as_of"] = coverage.get("as_of", today)

    for m_field in ("_price", "price", "shares_outstanding", "diluted_shares", "cash", "debt"):
        market_source_ids.update(field_source_map.get(m_field, []))
    for sid in market_in.get("source_ids", []) or []:
        if isinstance(sid, str):
            norm_sid = _auto_source_id(sid)
            if norm_sid in sources_by_id:
                market_source_ids.add(norm_sid)
            elif sid in sources_by_id:
                market_source_ids.add(sid)
    if not market_source_ids and any(market.get(k) is not None for k in ("price", "diluted_shares", "cash", "debt")):
        fallback_sid = _register_provenance_source(
            "MARKET-SNAPSHOT",
            {
                "source_type": "market_data_snapshot",
                "reliability_tier": "T3",
                "title": f"Auto-fetched market snapshot for {issuer.get('ticker', 'TICKER')}",
                "publisher": str((fetch_data.get("_fetch") or {}).get("providers_used") or "auto-fetch"),
                "locator": f"auto://market_snapshot/{issuer.get('ticker', 'TICKER')}",
                "as_of": coverage.get("as_of", today),
                "retrieved_at": now,
                "freshness_status": "current",
            },
        )
        market_source_ids.add(fallback_sid)
    market["source_ids"] = sorted(market_source_ids)

    if damodaran_data:
        rf_section = damodaran_data.get("riskfree_rate")
        if isinstance(rf_section, dict):
            rf = rf_section.get("rate")
            if rf is None:
                rf = rf_section.get("us_10y_yield")
            dam_as_of = _normalize_date(rf_section.get("as_of_date") or damodaran_data.get("as_of"), today)
            dam_stale = bool(rf_section.get("_stale") or damodaran_data.get("_stale") or damodaran_data.get("stale"))
            dam_domicile = rf_section.get("domicile") or damodaran_data.get("_domicile") or damodaran_data.get("domicile") or "United States"
            dam_locator = str(rf_section.get("source_url") or damodaran_data.get("locator") or "https://pages.stern.nyu.edu/~adamodar/")
        else:
            rf = damodaran_data.get("risk_free_rate")
            if rf is None:
                rf = rf_section
            if rf is None:
                rf = damodaran_data.get("rf")
            dam_as_of = _normalize_date(damodaran_data.get("as_of"), today)
            dam_stale = bool(damodaran_data.get("_stale") or damodaran_data.get("stale"))
            dam_domicile = damodaran_data.get("_domicile") or damodaran_data.get("domicile") or "United States"
            dam_locator = str(damodaran_data.get("locator") or damodaran_data.get("source_url") or "https://pages.stern.nyu.edu/~adamodar/")

        if _is_finite_number(rf):
            dam_retrieved = _normalize_datetime(damodaran_data.get("_fetched_at") or damodaran_data.get("retrieved_at"), now)
            dam_sid = _upsert_source(
                sources_by_id,
                {
                    "source_id": "SRC-AUTO-DAMODARAN",
                    "source_type": "academic_dataset",
                    "reliability_tier": "T4" if dam_stale else "T2",
                    "title": f"Damodaran country/risk dataset ({dam_domicile})",
                    "publisher": "Aswath Damodaran / NYU Stern & US Treasury",
                    "locator": dam_locator,
                    "as_of": dam_as_of,
                    "retrieved_at": dam_retrieved,
                    "freshness_status": "stale" if dam_stale else "current",
                },
            )
            risk_snapshot: dict[str, Any] = {
                "risk_free_rate": float(rf),
                "as_of": dam_as_of,
                "source_ids": [dam_sid],
                "domicile": dam_domicile,
            }
            erp_section = damodaran_data.get("equity_risk_premium")
            if isinstance(erp_section, dict):
                erp_val = erp_section.get("implied_erp") or erp_section.get("erp") or erp_section.get("rate")
                if _is_finite_number(erp_val):
                    risk_snapshot["erp"] = float(erp_val)
            for extra_key in ("erp", "equity_risk_premium", "country_risk_premium", "crp"):
                if _is_finite_number(damodaran_data.get(extra_key)):
                    risk_snapshot[extra_key] = float(damodaran_data[extra_key])
            package["risk_snapshot"] = risk_snapshot

    assumptions_by_path: dict[str, dict[str, Any]] = {
        item["input_path"]: dict(item)
        for item in package.get("assumptions", [])
        if isinstance(item, dict) and isinstance(item.get("input_path"), str)
    }
    financials_in = fetch_data.get("financials") if isinstance(fetch_data.get("financials"), dict) else {}
    candidate_fields: dict[str, Any] = {}
    for key in (
        "base_revenue",
        "base_operating_margin",
        "cash",
        "debt",
        "shares_outstanding",
        "book_value_equity",
        "base_roe",
        "minority_interests",
    ):
        val = fetch_data.get(key)
        if val is None and financials_in:
            val = financials_in.get(key)
        if _is_finite_number(val):
            candidate_fields[key] = float(val)

    for input_path, value in candidate_fields.items():
        meta = provenance.get(input_path, {}) if isinstance(provenance, dict) else {}
        sids = field_source_map.get(input_path)
        if not sids:
            sid = _register_provenance_source(
                input_path,
                {
                    "source_type": meta.get("source_type") or "provider_snapshot",
                    "reliability_tier": meta.get("reliability_tier") or "T3",
                    "title": f"Auto-fetched {input_path}",
                    "publisher": str(meta.get("publisher") or "auto-fetch"),
                    "locator": str(meta.get("locator") or f"auto://{input_path}"),
                    "as_of": _normalize_date(meta.get("as_of"), coverage.get("as_of", today)),
                    "retrieved_at": now,
                    "freshness_status": meta.get("freshness_status") or "current",
                },
            )
            sids = [sid]
        label = meta.get("evidence_label")
        if label not in EVIDENCE_LABELS:
            tier = sources_by_id.get(sids[0], {}).get("reliability_tier", "T3")
            label = "reported" if tier in {"T0", "T1"} else "provider_snapshot"
        assumptions_by_path[input_path] = {
            "input_path": input_path,
            "value": value,
            "unit": str(meta.get("unit") or _infer_unit(input_path, reporting_ccy)),
            "as_of": _normalize_date(meta.get("as_of"), coverage.get("as_of", today)),
            "evidence_label": label,
            "source_ids": sids,
            "basis": str(meta.get("basis") or f"Auto-populated from fetch ({meta.get('period') or 'latest'})"),
            "transformation": str(meta.get("transformation") or "none"),
        }

    package["sources"] = [sources_by_id[k] for k in sorted(sources_by_id)]
    package["assumptions"] = list(assumptions_by_path.values())

    pkg_file.parent.mkdir(parents=True, exist_ok=True)
    pkg_file.write_text(json.dumps(package, indent=2, ensure_ascii=False), encoding="utf-8")
    return package


def sync_package_with_assumptions(pkg_path: str | Path, assumptions_path: str | Path) -> dict[str, Any]:
    """Synchronize a research_package.json with a model assumptions JSON file."""
    pkg_file = Path(pkg_path)
    assump_file = Path(assumptions_path)
    raw_assumptions = json.loads(assump_file.read_text(encoding="utf-8"))
    if not isinstance(raw_assumptions, dict):
        raise ValueError("assumptions root must be an object")

    today = _today_iso()
    now = _now_iso()
    if pkg_file.is_file():
        package = json.loads(pkg_file.read_text(encoding="utf-8"))
    else:
        package = default_package(
            ticker=pkg_file.parent.parent.name if pkg_file.parent.name == "data" else "TICKER",
            company=str(raw_assumptions.get("company") or "Pending Company"),
            as_of=raw_assumptions.get("valuation_date"),
        )

    coverage = package.setdefault("coverage", {})
    issuer = package.setdefault("issuer", {})
    market = package.setdefault("market_snapshot", {})
    if isinstance(raw_assumptions.get("company"), str) and raw_assumptions["company"].strip():
        issuer["company"] = raw_assumptions["company"].strip()
        if isinstance(package.get("_defaulted_issuer_fields"), list):
            remaining = [f for f in package["_defaulted_issuer_fields"] if f != "company"]
            if remaining:
                package["_defaulted_issuer_fields"] = remaining
            else:
                package.pop("_defaulted_issuer_fields", None)
    if isinstance(raw_assumptions.get("valuation_date"), str) and raw_assumptions["valuation_date"].strip():
        coverage["as_of"] = _normalize_date(raw_assumptions["valuation_date"], coverage.get("as_of", today))
    if raw_assumptions.get("shares_outstanding") is not None:
        market["diluted_shares"] = raw_assumptions["shares_outstanding"]
        market.setdefault("shares_as_of", coverage.get("as_of", today))
    if raw_assumptions.get("cash") is not None:
        market["cash"] = raw_assumptions["cash"]
        market.setdefault("balance_sheet_as_of", coverage.get("as_of", today))
    if raw_assumptions.get("debt") is not None:
        market["debt"] = raw_assumptions["debt"]
        market.setdefault("balance_sheet_as_of", coverage.get("as_of", today))

    sources_list = package.setdefault("sources", [])
    known_source_ids = {s["source_id"] for s in sources_list if isinstance(s, dict) and isinstance(s.get("source_id"), str)}
    default_model_sid = "SRC-MODEL-ASSUMPTION"
    reporting_ccy = str(issuer.get("reporting_currency") or "USD")
    as_of_date = _normalize_date(coverage.get("as_of"), today)

    existing_items: list[dict[str, Any]] = [
        dict(item) for item in package.get("assumptions", [])
        if isinstance(item, dict) and isinstance(item.get("input_path"), str)
    ]
    by_path: dict[str, dict[str, Any]] = {item["input_path"]: item for item in existing_items}

    expected_inputs: dict[str, Any] = {
        key: value
        for key, value in raw_assumptions.items()
        if not key.startswith("_") and key not in {"company", "valuation_date", "segments"}
    }
    if "segments" in raw_assumptions:
        if "segments" in by_path:
            expected_inputs["segments"] = raw_assumptions["segments"]
        else:
            expected_inputs.update(_segment_leaf_inputs(raw_assumptions["segments"]))
            # Drop stale whole-array segments entry if leaf paths are used, and vice versa
            by_path.pop("segments", None)
    else:
        for stale_key in [k for k in by_path if k == "segments" or k.startswith("segments[")]:
            by_path.pop(stale_key, None)

    need_default_source = False
    for input_path, value in expected_inputs.items():
        if input_path in by_path:
            entry = by_path[input_path]
            entry["value"] = value
            if not entry.get("as_of"):
                entry["as_of"] = as_of_date
        else:
            need_default_source = True
            by_path[input_path] = {
                "input_path": input_path,
                "value": value,
                "unit": _infer_unit(input_path, reporting_ccy),
                "as_of": as_of_date,
                "evidence_label": "model_assumption",
                "source_ids": [default_model_sid],
                "basis": f"Synced from {assump_file.name}",
                "transformation": "none",
            }

    if need_default_source and default_model_sid not in known_source_ids:
        sources_list.append(
            {
                "source_id": default_model_sid,
                "source_type": "derived_work",
                "reliability_tier": "T3",
                "title": f"Model assumptions file ({assump_file.name})",
                "publisher": "Analyst Collective Model",
                "locator": assump_file.name,
                "as_of": as_of_date,
                "retrieved_at": now,
                "freshness_status": "current",
            }
        )
        known_source_ids.add(default_model_sid)

    if not market.get("source_ids") and any(market.get(k) is not None for k in ("price", "diluted_shares", "cash", "debt")):
        if default_model_sid not in known_source_ids:
            sources_list.append(
                {
                    "source_id": default_model_sid,
                    "source_type": "derived_work",
                    "reliability_tier": "T3",
                    "title": f"Model assumptions file ({assump_file.name})",
                    "publisher": "Analyst Collective Model",
                    "locator": assump_file.name,
                    "as_of": as_of_date,
                    "retrieved_at": now,
                    "freshness_status": "current",
                }
            )
        market["source_ids"] = [default_model_sid]

    package["assumptions"] = list(by_path.values())
    pkg_file.parent.mkdir(parents=True, exist_ok=True)
    pkg_file.write_text(json.dumps(package, indent=2, ensure_ascii=False), encoding="utf-8")
    return package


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
