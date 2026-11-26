"""Unified `ac` command-line interface for AnalystCollective."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from analyst_collective.contracts.audit_state import build_audit_state
from analyst_collective.contracts.release import decide
from analyst_collective.contracts.research_package import (
    seed_package_from_fetch,
    sync_package_with_assumptions,
    validate_package,
)
from analyst_collective.contracts.review_bundle import export_review_bundle
from analyst_collective.contracts.verdict import VALID_GATES, validate_and_record_verdict
from analyst_collective.workspace import (
    init_workspace,
    load_run_state,
    refresh_workspace,
    update_run_state,
    workspace_paths,
)


def _resolve_ticker_dir(target: str, base_dir: str | Path) -> Path:
    candidate = Path(target)
    if candidate.exists() or "/" in target or "\\" in target:
        return candidate
    return Path(base_dir) / target.strip().upper()


def _emit(payload: Any, *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
        return
    if isinstance(payload, dict):
        print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
    else:
        print(payload)


def _cmd_init(args: argparse.Namespace) -> int:
    ticker_dir = init_workspace(
        args.ticker,
        base_dir=args.dir,
        company=args.company,
        archetype=args.archetype,
        author_family=args.author_family,
        underwriting_status=args.underwriting_status,
        circulation_status=args.circulation_status,
        disclosure_mode=args.disclosure_mode,
        lang=args.lang,
    )
    payload = {
        "status": "OK",
        "ticker_dir": str(ticker_dir),
        "run_state": load_run_state(ticker_dir),
    }
    _emit(payload, as_json=args.json)
    return 0


def _cmd_fetch(args: argparse.Namespace) -> int:
    from analyst_collective.data.damodaran import fetch_damodaran_snapshot
    from analyst_collective.data.registry import fetch_company_data

    ticker_dir = _resolve_ticker_dir(args.ticker, args.dir)
    ticker = args.ticker if ticker_dir == Path(args.dir) / args.ticker.strip().upper() else ticker_dir.name
    if not ticker_dir.exists():
        ticker_dir = init_workspace(ticker, base_dir=args.dir)
    paths = workspace_paths(ticker_dir)

    provider = "offline" if args.offline else args.provider
    fetch_data = fetch_company_data(ticker, provider=provider, financials_mode=args.financials)
    if hasattr(fetch_data, "to_dict"):
        fetch_data = fetch_data.to_dict()

    damodaran_data: dict[str, Any] = {}
    if not args.offline:
        try:
            damodaran_data = fetch_damodaran_snapshot(force_refresh=args.force_refresh, domicile=args.domicile)
        except Exception as exc:
            damodaran_data = {"_error": str(exc), "_stale": True}

    paths["fetch_skeleton"].write_text(json.dumps(fetch_data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    if damodaran_data:
        paths["damodaran"].write_text(json.dumps(damodaran_data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    if not paths["assumptions"].is_file():
        paths["assumptions"].write_text(json.dumps(fetch_data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")

    package = seed_package_from_fetch(paths["research_package"], fetch_data, damodaran_data or None)
    update_run_state(
        ticker_dir,
        company=package.get("issuer", {}).get("company", ticker),
        last_fetch_status=(fetch_data.get("_fetch") or {}).get("status", "fetched"),
    )
    payload = {
        "status": "OK",
        "ticker_dir": str(ticker_dir),
        "fetch_skeleton": str(paths["fetch_skeleton"]),
        "research_package": str(paths["research_package"]),
        "sources_count": len(package.get("sources", [])),
        "assumptions_count": len(package.get("assumptions", [])),
    }
    _emit(payload, as_json=args.json)
    return 0


def _cmd_sync_package(args: argparse.Namespace) -> int:
    ticker_dir = _resolve_ticker_dir(args.target, args.dir)
    paths = workspace_paths(ticker_dir)
    pkg_path = Path(args.package) if args.package else paths["research_package"]
    assump_path = Path(args.assumptions) if args.assumptions else paths["assumptions"]

    package = sync_package_with_assumptions(pkg_path, assump_path)
    validation = validate_package(pkg_path, assumptions_path=assump_path)
    payload = {
        "status": validation["status"],
        "valid": validation["valid"],
        "package_path": str(pkg_path),
        "assumptions_path": str(assump_path),
        "assumptions_count": len(package.get("assumptions", [])),
        "validation": validation,
    }
    _emit(payload, as_json=args.json)
    return 0 if validation["valid"] else 2


def _cmd_review_pack(args: argparse.Namespace) -> int:
    ticker_dir = _resolve_ticker_dir(args.target, args.dir)
    bundle_path = export_review_bundle(ticker_dir, gate=args.gate)
    payload = {
        "status": "OK",
        "gate": args.gate,
        "bundle_path": str(bundle_path),
    }
    _emit(payload, as_json=args.json)
    return 0


def _cmd_verdict_record(args: argparse.Namespace) -> int:
    ticker_dir = _resolve_ticker_dir(args.target, args.dir)
    paths = workspace_paths(ticker_dir)
    run_state = load_run_state(ticker_dir)
    author_family = args.author_family or run_state.get("author_family") or ""
    dest_path = Path(args.out) if args.out else paths["verdicts_dir"] / f"{args.gate}.json"

    verdict = validate_and_record_verdict(
        args.verdict_in,
        dest_path,
        gate=args.gate,
        author_family=author_family,
        unverified=args.unverified,
        notes=args.notes,
    )
    payload = {
        "status": "OK",
        "gate": args.gate,
        "verdict_path": str(dest_path),
        "verdict": verdict.to_dict(),
    }
    _emit(payload, as_json=args.json)
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    from analyst_collective.engine.inputs import validate_assumptions
    from analyst_collective.engine.runner import run_valuation_suite

    ticker_dir = _resolve_ticker_dir(args.target, args.dir)
    paths = workspace_paths(ticker_dir)
    run_state = load_run_state(ticker_dir)
    assump_path = Path(args.assumptions) if args.assumptions else paths["assumptions"]
    out_dir = Path(args.out_dir) if args.out_dir else paths["engine_outputs"]
    archetype = args.archetype or run_state.get("archetype") or "default"

    validation = validate_assumptions(assump_path)
    if not validation.get("valid"):
        update_run_state(ticker_dir, valuation={"status": "FAIL", "errors": validation.get("errors", [])})
        payload = {"status": "FAIL", "stage": "validate_assumptions", "validation": validation}
        _emit(payload, as_json=args.json)
        return 2

    suite_res = run_valuation_suite(
        assump_path,
        out_dir,
        archetype=archetype,
        price=args.price,
        comps_path=Path(args.comps) if args.comps else None,
        sotp_path=Path(args.sotp) if args.sotp else None,
        strategic_path=Path(args.strategic) if args.strategic else None,
        trials=args.trials,
        seed=args.seed,
    )
    update_run_state(ticker_dir, archetype=archetype, valuation=suite_res)
    _emit(suite_res, as_json=args.json)
    return 0 if suite_res.get("status") == "PASS" else 1


def _cmd_charts(args: argparse.Namespace) -> int:
    from analyst_collective.charts import render_from_manifest
    from analyst_collective.charts.manifest import build_output_manifest

    ticker_dir = _resolve_ticker_dir(args.target, args.dir)
    paths = workspace_paths(ticker_dir)
    run_state = load_run_state(ticker_dir)
    engine_dir = Path(args.engine_dir) if args.engine_dir else paths["engine_outputs"]
    manifest_path = Path(args.manifest) if args.manifest else paths["report_dir"] / "output-manifest.json"
    ticker = run_state.get("ticker") or ticker_dir.name
    company = args.company or run_state.get("company") or ""
    lang = args.lang or run_state.get("lang") or "en-US"

    manifest = build_output_manifest(
        engine_dir,
        manifest_path,
        ticker=ticker,
        company=company,
        theme=args.theme,
        lang=lang,
    )
    render_res = render_from_manifest(manifest_path, theme_name=args.theme, lang=lang)
    update_run_state(ticker_dir, charts={"status": "PASS", "manifest": str(manifest_path), "render": render_res})
    payload = {
        "status": "PASS",
        "manifest_path": str(manifest_path),
        "charts_requested": len(manifest.get("charts", [])),
        "render": render_res,
    }
    _emit(payload, as_json=args.json)
    return 0


def _cmd_render(args: argparse.Namespace) -> int:
    from analyst_collective.publishing.lint import lint_report
    from analyst_collective.publishing.pdf import render_report_pdf

    ticker_dir = _resolve_ticker_dir(args.target, args.dir)
    paths = workspace_paths(ticker_dir)
    run_state = load_run_state(ticker_dir)
    report_path = Path(args.report) if args.report else paths["report_md"]
    out_pdf = Path(args.out) if args.out else paths["report_pdf"]
    chart_index = Path(args.chart_index) if args.chart_index else (paths["figs_dir"] / "chart-index.json")
    if not chart_index.is_file():
        chart_index = None

    lint_res = lint_report(report_path, strict=args.strict)
    lint_valid = bool(
        lint_res.get("valid")
        if "valid" in lint_res
        else lint_res.get("passed", str(lint_res.get("status", "")).upper() == "PASS")
    )
    update_run_state(ticker_dir, lint=lint_res)
    if not lint_valid:
        payload = {"status": "FAIL", "stage": "lint", "lint": lint_res}
        _emit(payload, as_json=args.json)
        return 2

    lang = args.lang or run_state.get("lang") or "zh"
    pdf_res = render_report_pdf(
        report_path,
        out_pdf,
        chart_index=chart_index,
        style=args.style,
        lang=lang,
        cjk=args.cjk,
        logo=Path(args.logo) if args.logo else None,
        logo_height=args.logo_height,
        verify_visual=args.verify_visual,
    )
    if "ok" in pdf_res:
        pdf_ok = bool(pdf_res["ok"])
    elif "status" in pdf_res:
        pdf_ok = str(pdf_res["status"]).upper() == "PASS"
    elif "valid" in pdf_res:
        pdf_ok = bool(pdf_res["valid"])
    else:
        pdf_ok = out_pdf.is_file() and out_pdf.stat().st_size > 0
    pdf_record = dict(pdf_res)
    pdf_record["status"] = "PASS" if pdf_ok else str(pdf_res.get("status") or "FAIL").upper()
    if pdf_record["status"] == "PASS" and not pdf_ok:
        pdf_record["status"] = "FAIL"
    update_run_state(ticker_dir, pdf_path=str(out_pdf), pdf=pdf_record)
    payload = {
        "status": "PASS" if pdf_ok else "FAIL",
        "lint": lint_res,
        "pdf": pdf_res,
        "out_pdf": str(out_pdf),
    }
    _emit(payload, as_json=args.json)
    return 0 if pdf_ok else 1


def _cmd_release(args: argparse.Namespace) -> int:
    ticker_dir = _resolve_ticker_dir(args.target, args.dir)
    paths = workspace_paths(ticker_dir)
    state = build_audit_state(ticker_dir, author_family=args.author_family)
    audit_path = Path(args.out) if args.out else paths["audit_state"]
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    audit_path.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")

    decision = decide(state)
    update_run_state(ticker_dir, release=decision, audit_state_path=str(audit_path))
    payload = {
        **decision,
        "audit_state_path": str(audit_path),
        "audit_state": state,
    }
    _emit(payload, as_json=args.json)
    return 0 if decision["release_decision"] in {"READY", "INTERNAL_UNVERIFIED"} else 3


def _cmd_status(args: argparse.Namespace) -> int:
    ticker_dir = _resolve_ticker_dir(args.target, args.dir)
    paths = workspace_paths(ticker_dir)
    run_state = load_run_state(ticker_dir)
    files_present = {
        name: path.exists()
        for name, path in paths.items()
        if name not in {"root"}
    }
    payload = {
        "ticker_dir": str(ticker_dir),
        "exists": ticker_dir.is_dir(),
        "run_state": run_state,
        "files_present": files_present,
    }
    _emit(payload, as_json=args.json)
    return 0 if ticker_dir.is_dir() else 1


def _cmd_refresh(args: argparse.Namespace) -> int:
    ticker_dir = _resolve_ticker_dir(args.target, args.dir)
    result = refresh_workspace(ticker_dir, date_str=args.date)
    _emit(result, as_json=args.json)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ac", description="AnalystCollective v2 equity research CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    # init
    p_init = sub.add_parser("init", help="Initialize a coverage/<TICKER>/ workspace")
    p_init.add_argument("ticker", help="Ticker symbol (e.g. NVDA, 0700.HK)")
    p_init.add_argument("--dir", default="coverage", help="Coverage root directory")
    p_init.add_argument("--company", default="", help="Company name")
    p_init.add_argument("--archetype", default="default", help="Valuation archetype")
    p_init.add_argument("--author-family", default="anthropic", help="Primary authoring model family")
    p_init.add_argument("--underwriting-status", default="preliminary", choices=["preliminary", "target_ready", "ownership_ready"])
    p_init.add_argument("--circulation-status", default="internal", choices=["internal", "external"])
    p_init.add_argument("--disclosure-mode", default="internal_research", choices=["internal_research", "publication_style_unverified", "verified_external_circulation"])
    p_init.add_argument("--lang", default="en-US", help="Report language")
    p_init.add_argument("--json", action="store_true", help="Emit JSON output")
    p_init.set_defaults(func=_cmd_init)

    # fetch
    p_fetch = sub.add_parser("fetch", help="Fetch financials & Damodaran data and seed research_package.json")
    p_fetch.add_argument("ticker", help="Ticker symbol or workspace path")
    p_fetch.add_argument("--dir", default="coverage")
    p_fetch.add_argument("--provider", default="auto")
    p_fetch.add_argument("--financials", action="store_true", help="Use financials (bank/insurer) skeleton")
    p_fetch.add_argument("--domicile", default="United States")
    p_fetch.add_argument("--force-refresh", action="store_true")
    p_fetch.add_argument("--offline", action="store_true")
    p_fetch.add_argument("--json", action="store_true")
    p_fetch.set_defaults(func=_cmd_fetch)

    # sync-package
    p_sync = sub.add_parser("sync-package", help="Sync research_package.json with assumptions.json")
    p_sync.add_argument("target", help="Ticker symbol or workspace path")
    p_sync.add_argument("--dir", default="coverage")
    p_sync.add_argument("--package", default="")
    p_sync.add_argument("--assumptions", default="")
    p_sync.add_argument("--json", action="store_true")
    p_sync.set_defaults(func=_cmd_sync_package)

    # review-pack
    p_pack = sub.add_parser("review-pack", help="Export zero-LLM review bundle markdown")
    p_pack.add_argument("target", help="Ticker symbol or workspace path")
    p_pack.add_argument("--dir", default="coverage")
    p_pack.add_argument("--gate", required=True, choices=sorted(VALID_GATES))
    p_pack.add_argument("--json", action="store_true")
    p_pack.set_defaults(func=_cmd_review_pack)

    # verdict record
    p_verdict = sub.add_parser("verdict", help="Manage Type-B verdicts")
    v_sub = p_verdict.add_subparsers(dest="verdict_command", required=True)
    p_vrec = v_sub.add_parser("record", help="Validate and record a Type-B verdict")
    p_vrec.add_argument("target", help="Ticker symbol or workspace path")
    p_vrec.add_argument("--dir", default="coverage")
    p_vrec.add_argument("--gate", required=True, choices=sorted(VALID_GATES))
    p_vrec.add_argument("--in", dest="verdict_in", default=None, help="Input verdict JSON path")
    p_vrec.add_argument("--out", default="", help="Destination verdict JSON path")
    p_vrec.add_argument("--author-family", default="", help="Author model family")
    p_vrec.add_argument("--unverified", action="store_true", help="Record explicit UNVERIFIED internal draft verdict")
    p_vrec.add_argument("--notes", default="", help="Optional notes override")
    p_vrec.add_argument("--json", action="store_true")
    p_vrec.set_defaults(func=_cmd_verdict_record)

    # run
    p_run = sub.add_parser("run", help="Validate assumptions and run valuation engine suite")
    p_run.add_argument("target", help="Ticker symbol or workspace path")
    p_run.add_argument("--dir", default="coverage")
    p_run.add_argument("--assumptions", default="")
    p_run.add_argument("--out-dir", default="")
    p_run.add_argument("--archetype", default="")
    p_run.add_argument("--price", type=float, default=None)
    p_run.add_argument("--comps", default="")
    p_run.add_argument("--sotp", default="")
    p_run.add_argument("--strategic", default="")
    p_run.add_argument("--trials", type=int, default=10000)
    p_run.add_argument("--seed", type=int, default=42)
    p_run.add_argument("--json", action="store_true")
    p_run.set_defaults(func=_cmd_run)

    # charts
    p_charts = sub.add_parser("charts", help="Build output-manifest.json and render all charts")
    p_charts.add_argument("target", help="Ticker symbol or workspace path")
    p_charts.add_argument("--dir", default="coverage")
    p_charts.add_argument("--engine-dir", default="")
    p_charts.add_argument("--manifest", default="")
    p_charts.add_argument("--company", default="")
    p_charts.add_argument("--theme", default="default")
    p_charts.add_argument("--lang", default="")
    p_charts.add_argument("--json", action="store_true")
    p_charts.set_defaults(func=_cmd_charts)

    # render
    p_render = sub.add_parser("render", help="Lint report markdown and render PDF")
    p_render.add_argument("target", help="Ticker symbol or workspace path")
    p_render.add_argument("--dir", default="coverage")
    p_render.add_argument("--report", default="")
    p_render.add_argument("--out", default="")
    p_render.add_argument("--chart-index", default="")
    p_render.add_argument("--style", default="professional")
    p_render.add_argument("--lang", default="")
    p_render.add_argument("--no-cjk", dest="cjk", action="store_false", default=True)
    p_render.add_argument("--logo", default="")
    p_render.add_argument("--logo-height", type=float, default=1.4)
    p_render.add_argument("--verify-visual", action="store_true", default=False)
    p_render.add_argument("--no-strict", dest="strict", action="store_false", default=True)
    p_render.add_argument("--json", action="store_true")
    p_render.set_defaults(func=_cmd_render)

    # release
    p_release = sub.add_parser("release", help="Auto-build audit_state.json and compute release decision")
    p_release.add_argument("target", help="Ticker symbol or workspace path")
    p_release.add_argument("--dir", default="coverage")
    p_release.add_argument("--author-family", default="")
    p_release.add_argument("--out", default="")
    p_release.add_argument("--json", action="store_true")
    p_release.set_defaults(func=_cmd_release)

    # status
    p_status = sub.add_parser("status", help="Inspect workspace state and artifact presence")
    p_status.add_argument("target", help="Ticker symbol or workspace path")
    p_status.add_argument("--dir", default="coverage")
    p_status.add_argument("--json", action="store_true")
    p_status.set_defaults(func=_cmd_status)

    # refresh
    p_refresh = sub.add_parser("refresh", help="Archive prior model/report/review and emit delta skeleton")
    p_refresh.add_argument("target", help="Ticker symbol or workspace path")
    p_refresh.add_argument("--dir", default="coverage")
    p_refresh.add_argument("--date", default=None)
    p_refresh.add_argument("--json", action="store_true")
    p_refresh.set_defaults(func=_cmd_refresh)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:
        if getattr(args, "json", False):
            print(json.dumps({"status": "ERROR", "error": str(exc)}, indent=2, ensure_ascii=False))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
