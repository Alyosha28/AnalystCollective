"""Aggregate Type-A gates, Type-B verdicts, and artifact hashes into equity-audit-state.v1."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from analyst_collective.contracts.release import SCHEMA_VERSION
from analyst_collective.contracts.research_package import _hash, validate_package
from analyst_collective.contracts.verdict import DISALLOWED_FAMILIES, load_verdict


def _read_json(path: Path) -> Any | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _find_report_md(ticker_dir: Path) -> Path | None:
    report_dir = ticker_dir / "report"
    preferred = report_dir / "report.md"
    if preferred.is_file():
        return preferred
    candidates = sorted(report_dir.glob("*.md"))
    return candidates[0] if candidates else None


def _find_pdf(ticker_dir: Path, run_state: dict[str, Any]) -> Path | None:
    recorded = run_state.get("pdf_path")
    if isinstance(recorded, str) and recorded.strip():
        candidate = Path(recorded)
        if not candidate.is_absolute():
            candidate = ticker_dir / candidate
        if candidate.is_file():
            return candidate
    report_dir = ticker_dir / "report"
    preferred = report_dir / "report.pdf"
    if preferred.is_file():
        return preferred
    candidates = sorted(report_dir.glob("*.pdf"))
    return candidates[0] if candidates else None


def _check_assumptions_gate(assump_path: Path) -> dict[str, Any]:
    if not assump_path.is_file():
        return {"status": "FAIL", "valid": False, "evidence_path": str(assump_path), "reason": "missing assumptions.json"}
    digest = _hash(assump_path)
    try:
        from analyst_collective.engine.inputs import validate_assumptions
    except Exception as exc:
        return {"status": "FAIL", "valid": False, "evidence_path": str(assump_path), "sha256": digest, "reason": str(exc)}
    result = validate_assumptions(assump_path)
    valid = bool(result.get("valid"))
    return {
        "status": "PASS" if valid else "FAIL",
        "valid": valid,
        "evidence_path": str(assump_path),
        "sha256": digest,
        "errors": result.get("errors", []),
    }


def _check_research_package_gate(pkg_path: Path, assump_path: Path) -> dict[str, Any]:
    if not pkg_path.is_file():
        return {"status": "FAIL", "valid": False, "evidence_path": str(pkg_path), "reason": "missing research_package.json"}
    digest = _hash(pkg_path)
    res = validate_package(pkg_path, assumptions_path=assump_path if assump_path.is_file() else None)
    return {
        "status": res["status"],
        "valid": bool(res["valid"]),
        "evidence_path": str(pkg_path),
        "sha256": digest,
        "errors": res.get("errors", []),
        "warnings": res.get("warnings", []),
    }


def _check_valuation_gate(engine_dir: Path, run_state: dict[str, Any]) -> dict[str, Any]:
    if not engine_dir.is_dir():
        return {"status": "FAIL", "valid": False, "reason": "missing model/engine_outputs directory"}
    json_files = sorted(engine_dir.glob("*.json"))
    if not json_files:
        return {"status": "FAIL", "valid": False, "reason": "no valuation JSON outputs found"}

    recorded = run_state.get("valuation")
    if isinstance(recorded, dict) and recorded.get("status") == "FAIL":
        return {"status": "FAIL", "valid": False, "reason": "recorded valuation run failed", "errors": recorded.get("errors", [])}

    hashes: dict[str, str] = {}
    has_primary_value = False
    for jf in json_files:
        data = _read_json(jf)
        if not isinstance(data, dict):
            return {"status": "FAIL", "valid": False, "evidence_path": str(jf), "reason": f"invalid JSON in {jf.name}"}
        hashes[jf.name] = _hash(jf)
        for key in ("value_per_share", "going_concern_value_per_share", "sotp_value_per_share", "total_value_per_share"):
            val = data.get(key)
            if isinstance(val, (int, float)) and not isinstance(val, bool) and val > 0:
                has_primary_value = True

    if not has_primary_value:
        return {"status": "FAIL", "valid": False, "reason": "no positive valuation output found"}

    combined = hashlib.sha256(
        "\n".join(f"{k}:{v}" for k, v in sorted(hashes.items())).encode("utf-8")
    ).hexdigest()
    primary = next((p for p in json_files if p.stem in {"dcf", "financials", "sotp", "cyclical"}), json_files[0])
    return {
        "status": "PASS",
        "valid": True,
        "evidence_path": str(primary),
        "sha256": combined,
        "outputs": hashes,
    }


def _check_lint_gate(report_path: Path | None) -> dict[str, Any]:
    if report_path is None or not report_path.is_file():
        return {"status": "FAIL", "valid": False, "reason": "report markdown missing"}
    digest = _hash(report_path)
    try:
        from analyst_collective.publishing.lint import lint_report
    except Exception as exc:
        return {"status": "FAIL", "valid": False, "evidence_path": str(report_path), "sha256": digest, "reason": str(exc)}
    res = lint_report(report_path, strict=True)
    if isinstance(res, dict):
        if "valid" in res:
            passed = bool(res["valid"])
        elif "passed" in res:
            passed = bool(res["passed"])
        elif "status" in res:
            passed = str(res["status"]).upper() == "PASS"
        else:
            passed = not res.get("errors") and not res.get("warnings") and not res.get("fails")
    else:
        passed = False
    return {
        "status": "PASS" if passed else "FAIL",
        "valid": passed,
        "evidence_path": str(report_path),
        "sha256": digest,
        "details": res,
    }


def _check_charts_gate(figs_dir: Path, run_state: dict[str, Any]) -> dict[str, Any]:
    if not figs_dir.is_dir():
        return {"status": "FAIL", "valid": False, "reason": "missing report/figs directory"}

    recorded = run_state.get("charts")
    if isinstance(recorded, dict) and str(recorded.get("status", "")).upper() == "FAIL":
        return {"status": "FAIL", "valid": False, "reason": "recorded chart rendering failed"}

    chart_index_path = figs_dir / "chart-index.json"
    manifest_path = figs_dir.parent / "output-manifest.json"
    if not manifest_path.is_file():
        manifest_path = figs_dir / "output-manifest.json"
    if chart_index_path.is_file():
        idx = _read_json(chart_index_path)
        if not isinstance(idx, dict) or idx.get("valid") is False:
            return {"status": "FAIL", "valid": False, "evidence_path": str(chart_index_path), "reason": "invalid chart-index.json"}
        files_by_stem: dict[str, list[Path]] = {}
        for fitem in idx.get("files") or []:
            if isinstance(fitem, dict):
                for ext_key in ("svg", "png"):
                    raw_p = fitem.get(ext_key)
                    if raw_p:
                        p = Path(raw_p)
                        files_by_stem.setdefault(p.stem, []).append(p)
        required_items = idx.get("required") or []
        for item in required_items:
            rel = item.get("path") if isinstance(item, dict) else str(item)
            cand = Path(rel)
            candidates: list[Path] = []
            if cand.is_absolute():
                candidates.append(cand)
            elif cand.suffix:
                candidates.extend([figs_dir / cand, figs_dir.parent / rel])
            else:
                candidates.extend(files_by_stem.get(rel, []))
                candidates.extend([figs_dir / f"{rel}.svg", figs_dir / f"{rel}.png"])
            if not any(c.is_file() and c.stat().st_size > 0 for c in candidates):
                return {"status": "FAIL", "valid": False, "evidence_path": str(chart_index_path), "reason": f"missing chart asset {rel}"}
        return {"status": "PASS", "valid": True, "evidence_path": str(chart_index_path), "sha256": _hash(chart_index_path)}

    rendered = sorted(p for p in figs_dir.iterdir() if p.is_file() and p.suffix.lower() in {".svg", ".png"} and p.stat().st_size > 0)
    if manifest_path.is_file():
        manifest = _read_json(manifest_path)
        if not isinstance(manifest, dict) or not rendered:
            return {"status": "FAIL", "valid": False, "evidence_path": str(manifest_path), "reason": "manifest present but no rendered charts"}
        return {"status": "PASS", "valid": True, "evidence_path": str(manifest_path), "sha256": _hash(manifest_path)}

    if rendered:
        combined = hashlib.sha256(
            "\n".join(f"{p.name}:{_hash(p)}" for p in rendered).encode("utf-8")
        ).hexdigest()
        return {"status": "PASS", "valid": True, "evidence_path": str(figs_dir), "sha256": combined}

    return {"status": "FAIL", "valid": False, "reason": "no rendered chart assets or chart-index.json found"}


def _check_pdf_gate(pdf_path: Path | None, run_state: dict[str, Any]) -> dict[str, Any]:
    recorded = run_state.get("pdf")
    if isinstance(recorded, dict):
        rec_status = str(recorded.get("status", "")).upper()
        if recorded.get("ok") is False or (rec_status and rec_status != "PASS"):
            return {"status": "FAIL", "valid": False, "reason": f"recorded PDF render status={rec_status or 'FAIL'}"}
    if pdf_path is None or not pdf_path.is_file():
        return {"status": "FAIL", "valid": False, "reason": "PDF file missing"}
    if pdf_path.stat().st_size == 0:
        return {"status": "FAIL", "valid": False, "evidence_path": str(pdf_path), "reason": "PDF file is empty"}
    header = pdf_path.read_bytes()[:5]
    if header != b"%PDF-":
        return {"status": "FAIL", "valid": False, "evidence_path": str(pdf_path), "reason": "invalid PDF header"}
    return {"status": "PASS", "valid": True, "evidence_path": str(pdf_path), "sha256": _hash(pdf_path)}


def _check_artifacts_gate(
    ticker_dir: Path,
    pkg_gate: dict[str, Any],
    key_paths: dict[str, Path | None],
) -> dict[str, Any]:
    hashes: dict[str, str] = {}
    for label, path in key_paths.items():
        if path is not None and path.is_file():
            rel = path.relative_to(ticker_dir).as_posix() if path.is_relative_to(ticker_dir) else path.name
            hashes[rel] = _hash(path)

    pkg_errors = {err.get("code") for err in pkg_gate.get("errors", []) if isinstance(err, dict)}
    if pkg_errors & {"ARTIFACT_PATH_ESCAPE", "MISSING_ARTIFACT", "ARTIFACT_HASH_MISMATCH", "REPORT_UNKNOWN_SOURCE_ID"}:
        return {
            "status": "FAIL",
            "valid": False,
            "reason": "research_package artifact lineage check failed",
            "hashes": hashes,
        }
    if not hashes:
        return {"status": "FAIL", "valid": False, "reason": "no workspace artifacts found to hash", "hashes": {}}

    combined = hashlib.sha256(
        "\n".join(f"{k}:{v}" for k, v in sorted(hashes.items())).encode("utf-8")
    ).hexdigest()
    return {
        "status": "PASS",
        "valid": True,
        "sha256": combined,
        "hashes": hashes,
    }


def _aggregate_type_b(
    ticker_dir: Path,
    *,
    author_family: str,
) -> tuple[dict[str, Any], list[str]]:
    verdicts_dir = ticker_dir / "review" / "verdicts"
    blockers: list[str] = []
    loaded: dict[str, Any] = {}

    for gate in ("assumptions", "final"):
        vpath = verdicts_dir / f"{gate}.json"
        if not vpath.is_file():
            blockers.append(f"missing Type-B verdict for '{gate}' ({vpath})")
            loaded[gate] = None
            continue
        try:
            verdict = load_verdict(vpath)
        except Exception as exc:
            blockers.append(f"invalid Type-B verdict for '{gate}': {exc}")
            loaded[gate] = None
            continue
        loaded[gate] = (verdict, _hash(vpath))

    if any(v is None for v in loaded.values()):
        return {
            "review_status": "MISSING",
            "reviewer_family": "",
            "dimensions": 0,
            "critical_count": 0,
            "high_count": 0,
            "gates": {
                g: None if loaded[g] is None else {"overall_verdict": loaded[g][0].overall_verdict, "sha256": loaded[g][1]}
                for g in ("assumptions", "final")
            },
        }, blockers

    assump_v, assump_sha = loaded["assumptions"]
    final_v, final_sha = loaded["final"]

    any_failed = False
    any_unverified = False
    for gate, verdict in (("assumptions", assump_v), ("final", final_v)):
        overall = verdict.overall_verdict.upper()
        if overall in {"REVISE", "BLOCK"}:
            any_failed = True
            blockers.append(f"Type-B gate '{gate}' verdict is {overall}")
        elif overall in {"UNVERIFIED", "SKIPPED-TIER3"} or verdict.unverified:
            any_unverified = True
        else:
            norm_rev = verdict.reviewer_family.strip().lower()
            eff_author = (author_family or verdict.author_family or "").strip().lower()
            if norm_rev in DISALLOWED_FAMILIES or not verdict.is_cross_model or (eff_author and norm_rev == eff_author):
                any_failed = True
                blockers.append(
                    f"Type-B gate '{gate}' failed cross-model independence "
                    f"(reviewer_family={verdict.reviewer_family!r}, author_family={eff_author!r})"
                )

    if any_failed:
        review_status = "FAIL"
    elif any_unverified:
        review_status = "UNVERIFIED"
    else:
        review_status = "PASS"

    dims = len(final_v.dimensions) if isinstance(final_v.dimensions, dict) else 0
    if review_status == "UNVERIFIED" and dims == 0:
        dims = 8

    return {
        "review_status": review_status,
        "reviewer_family": final_v.reviewer_family,
        "dimensions": dims,
        "critical_count": int(assump_v.critical_count) + int(final_v.critical_count),
        "high_count": int(assump_v.high_count) + int(final_v.high_count),
        "gates": {
            "assumptions": {
                "overall_verdict": assump_v.overall_verdict,
                "reviewer_family": assump_v.reviewer_family,
                "is_cross_model": assump_v.is_cross_model,
                "sha256": assump_sha,
            },
            "final": {
                "overall_verdict": final_v.overall_verdict,
                "reviewer_family": final_v.reviewer_family,
                "is_cross_model": final_v.is_cross_model,
                "sha256": final_sha,
            },
        },
    }, blockers


def build_audit_state(ticker_dir: Path | str, *, author_family: str | None = None) -> dict[str, Any]:
    """Auto-aggregate all 7 Type-A gates, both Type-B verdicts, and SHA-256 artifact hashes."""
    root = Path(ticker_dir)
    run_state = _read_json(root / "run_state.json") or {}
    pkg_path = root / "data" / "research_package.json"
    pkg_data = _read_json(pkg_path) or {}
    assump_path = root / "data" / "assumptions.json"
    engine_dir = root / "model" / "engine_outputs"
    figs_dir = root / "report" / "figs"
    report_path = _find_report_md(root)
    pdf_path = _find_pdf(root, run_state)

    coverage = pkg_data.get("coverage") if isinstance(pkg_data.get("coverage"), dict) else {}
    disclosure = pkg_data.get("disclosure") if isinstance(pkg_data.get("disclosure"), dict) else {}

    underwriting_status = coverage.get("underwriting_status") or run_state.get("underwriting_status") or "preliminary"
    circulation_status = coverage.get("circulation_status") or run_state.get("circulation_status") or "internal"
    disclosure_mode = disclosure.get("mode") or run_state.get("disclosure_mode") or "internal_research"
    disclosure_verified = disclosure.get("verified_by_user")
    if not isinstance(disclosure_verified, bool):
        disclosure_verified = bool(run_state.get("disclosure_verified_by_user", False))

    eff_author = (author_family or run_state.get("author_family") or "").strip().lower()

    assumptions_gate = _check_assumptions_gate(assump_path)
    pkg_gate = _check_research_package_gate(pkg_path, assump_path)
    valuation_gate = _check_valuation_gate(engine_dir, run_state)
    lint_gate = _check_lint_gate(report_path)
    charts_gate = _check_charts_gate(figs_dir, run_state)
    pdf_gate = _check_pdf_gate(pdf_path, run_state)
    artifacts_gate = _check_artifacts_gate(
        root,
        pkg_gate,
        {
            "assumptions": assump_path,
            "research_package": pkg_path,
            "report_md": report_path,
            "report_pdf": pdf_path,
            "output_manifest": (
                figs_dir.parent / "output-manifest.json"
                if (figs_dir.parent / "output-manifest.json").is_file()
                else figs_dir / "output-manifest.json"
            ),
            "chart_index": figs_dir / "chart-index.json",
        },
    )

    type_b, type_b_blockers = _aggregate_type_b(root, author_family=eff_author)
    blockers = list(run_state.get("blockers") or []) + type_b_blockers

    return {
        "schema_version": SCHEMA_VERSION,
        "underwriting_status": underwriting_status,
        "circulation_status": circulation_status,
        "disclosure_mode": disclosure_mode,
        "disclosure_verified_by_user": disclosure_verified,
        "type_a": {
            "assumptions": assumptions_gate,
            "research_package": pkg_gate,
            "valuation": valuation_gate,
            "lint": lint_gate,
            "charts": charts_gate,
            "pdf": pdf_gate,
            "artifacts": artifacts_gate,
        },
        "type_b": type_b,
        "blockers": blockers,
    }
