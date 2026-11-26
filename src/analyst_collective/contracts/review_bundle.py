"""Deterministic review bundle exporter (zero LLM calls)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from analyst_collective.contracts.research_package import validate_package
from analyst_collective.contracts.verdict import FINAL_AUDIT_DIMENSIONS, VALID_GATES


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


def _try_lint_summary(report_path: Path) -> dict[str, Any] | None:
    try:
        from analyst_collective.publishing.lint import lint_report
    except Exception:
        return None
    try:
        return lint_report(report_path, strict=True)
    except Exception as exc:
        return {"valid": False, "status": "ERROR", "error": str(exc)}


def export_review_bundle(ticker_dir: Path | str, *, gate: str) -> Path:
    """Export an offline review bundle markdown file for *gate* ('assumptions' or 'final')."""
    if gate not in VALID_GATES:
        raise ValueError(f"Invalid review bundle gate {gate!r}; expected one of {sorted(VALID_GATES)}")

    root = Path(ticker_dir)
    bundle_dir = root / "review" / "bundles"
    bundle_dir.mkdir(parents=True, exist_ok=True)
    bundle_path = bundle_dir / f"{gate}_bundle.md"

    run_state = _read_json(root / "run_state.json") or {}
    pkg_path = root / "data" / "research_package.json"
    assump_path = root / "data" / "assumptions.json"
    pkg_data = _read_json(pkg_path) or {}
    assump_data = _read_json(assump_path)
    damodaran_data = _read_json(root / "data" / "damodaran.json")

    ticker = (
        run_state.get("ticker")
        or (pkg_data.get("issuer") or {}).get("ticker")
        or root.name
    )
    company = (
        run_state.get("company")
        or (pkg_data.get("issuer") or {}).get("company")
        or (assump_data or {}).get("company")
        or ticker
    )
    coverage = pkg_data.get("coverage") or {}
    disclosure = pkg_data.get("disclosure") or {}
    pkg_validation = (
        validate_package(pkg_path, assumptions_path=assump_path if assump_path.is_file() else None)
        if pkg_path.is_file()
        else {"valid": False, "status": "MISSING", "errors": [{"code": "MISSING_PACKAGE", "path": str(pkg_path), "message": "research_package.json not found"}], "warnings": []}
    )

    lines: list[str] = [
        f"# Review Bundle — {company} ({ticker}) — Gate: `{gate}`",
        "",
        f"- **Generated (UTC):** {datetime.now(timezone.utc).isoformat()}",
        f"- **Workspace:** `{root}`",
        f"- **Underwriting Status:** `{coverage.get('underwriting_status', run_state.get('underwriting_status', 'preliminary'))}`",
        f"- **Circulation Status:** `{coverage.get('circulation_status', run_state.get('circulation_status', 'internal'))}`",
        f"- **Disclosure Mode:** `{disclosure.get('mode', run_state.get('disclosure_mode', 'internal_research'))}`",
        "",
        "## 1. Research Package Validation",
        "",
        f"- **Status:** `{pkg_validation.get('status')}` (valid={pkg_validation.get('valid')})",
        f"- **Errors:** {len(pkg_validation.get('errors', []))}",
        f"- **Warnings:** {len(pkg_validation.get('warnings', []))}",
        "",
    ]

    if pkg_validation.get("errors"):
        lines.append("### Package Errors")
        for err in pkg_validation["errors"]:
            lines.append(f"- `{err.get('code')}` [{err.get('path')}]: {err.get('message')}")
        lines.append("")

    if gate == "assumptions":
        lines.extend([
            "## 2. Model Assumptions (`data/assumptions.json`)",
            "",
            "```json",
            json.dumps(assump_data, indent=2, ensure_ascii=False) if assump_data is not None else "{}",
            "```",
            "",
            "## 3. Sources & Conflicts Summary",
            "",
            f"- **Registered sources:** {len(pkg_data.get('sources', []))}",
            f"- **Registered assumptions:** {len(pkg_data.get('assumptions', []))}",
            f"- **Conflicts:** {len(pkg_data.get('conflicts', []))}",
        ])
        for conflict in pkg_data.get("conflicts", []):
            if isinstance(conflict, dict):
                lines.append(
                    f"  - `{conflict.get('conflict_id')}` ({conflict.get('severity')}/{conflict.get('status')}): "
                    f"{conflict.get('input_path')} — {conflict.get('resolution_basis')}"
                )
        if damodaran_data is not None:
            lines.extend([
                "",
                "## 4. Damodaran Risk Snapshot (`data/damodaran.json`)",
                "",
                "```json",
                json.dumps(damodaran_data, indent=2, ensure_ascii=False),
                "```",
            ])
        lines.extend([
            "",
            "## 5. Required Type-B Verdict Format (`gate: assumptions`)",
            "",
            "Emit a JSON verdict artifact containing `gate=\"assumptions\"`, `type=\"B\"`, `reviewer_model`, "
            "`reviewer_family` (distinct from author family), `overall_verdict` (`PASS` | `PASS-WITH-NOTES` | `REVISE` | `BLOCK`), "
            "`critical_count`, `high_count`, `dimensions`, and `notes`.",
            "",
        ])
    else:
        engine_dir = root / "model" / "engine_outputs"
        engine_files = sorted(engine_dir.glob("*.json")) if engine_dir.is_dir() else []
        lines.extend(["## 2. Valuation Engine Outputs", ""])
        if not engine_files:
            lines.append("- *(No engine outputs found under `model/engine_outputs/`)*")
        for ef in engine_files:
            payload = _read_json(ef)
            lines.append(f"### `{ef.name}`")
            if isinstance(payload, dict):
                compact = {
                    k: v for k, v in payload.items()
                    if k in {
                        "company", "valuation_date", "value_per_share", "going_concern_value_per_share",
                        "ddm_value_per_share", "terminal_pct_of_value", "median", "mean", "mos_band",
                        "price", "price_percentile", "implied_revenue_cagr", "sotp_value_per_share",
                    }
                }
                lines.append("```json")
                lines.append(json.dumps(compact or payload, indent=2, ensure_ascii=False)[:2000])
                lines.append("```")
            else:
                lines.append("- *(Unreadable JSON)*")
        lines.append("")

        report_path = _find_report_md(root)
        lines.extend(["## 3. Report & Lint Gate", ""])
        if report_path is None:
            lines.append("- *(No report markdown found under `report/`)*")
        else:
            lint_res = _try_lint_summary(report_path) or run_state.get("lint")
            lines.append(f"- **Report file:** `{report_path.relative_to(root)}`")
            if lint_res is not None:
                lines.append("```json")
                lines.append(json.dumps(lint_res, indent=2, ensure_ascii=False)[:3000])
                lines.append("```")
            report_text = report_path.read_text(encoding="utf-8")
            lines.extend([
                "",
                "### Report Content",
                "",
                report_text,
                "",
            ])

        figs_dir = root / "report" / "figs"
        previews_dir = root / "report" / "previews"
        figs = sorted(p.name for p in figs_dir.iterdir() if p.is_file()) if figs_dir.is_dir() else []
        previews = sorted(p.name for p in previews_dir.iterdir() if p.is_file()) if previews_dir.is_dir() else []
        pdfs = sorted(p.name for p in (root / "report").glob("*.pdf")) if (root / "report").is_dir() else []
        lines.extend([
            "## 4. Charts, PDF, and Preview Artifacts",
            "",
            f"- **Figures (`report/figs/`):** {figs}",
            f"- **PDFs (`report/`):** {pdfs}",
            f"- **Previews (`report/previews/`):** {previews}",
            "",
            "## 5. Required 8-Dimension Type-B Verdict (`gate: final`)",
            "",
            "Required dimension keys:",
            *(f"- `{dim}`" for dim in FINAL_AUDIT_DIMENSIONS),
            "",
        ])

    bundle_path.write_text("\n".join(lines), encoding="utf-8")
    return bundle_path
