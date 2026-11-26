"""Manage per-ticker coverage/<TICKER>/ workspaces and refresh archiving."""

from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from analyst_collective.contracts.research_package import default_package


WORKSPACE_SUBDIRS = (
    "data",
    "model/engine_outputs",
    "review/bundles",
    "review/verdicts",
    "report/figs",
    "report/previews",
    "history",
)

ARCHIVE_SUBDIRS = ("model", "report", "review")

DRIVER_KEYS = (
    "base_revenue",
    "revenue_growth",
    "base_operating_margin",
    "target_operating_margin",
    "sales_to_capital",
    "cost_of_capital_initial",
    "cost_of_capital_terminal",
    "terminal_growth",
    "terminal_roc",
    "cash",
    "debt",
    "shares_outstanding",
    "book_value_equity",
    "base_roe",
    "target_roe",
    "terminal_roe",
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _today_iso() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _safe_ticker(ticker: str) -> str:
    cleaned = ticker.strip().upper()
    if not cleaned or "/" in cleaned or "\\" in cleaned or ".." in cleaned or not re.fullmatch(r"[A-Za-z0-9._-]+", cleaned):
        raise ValueError(f"Invalid ticker name for workspace: {ticker!r}")
    return cleaned


def workspace_paths(ticker_dir: Path | str) -> dict[str, Path]:
    """Return canonical paths inside a coverage/<TICKER>/ workspace."""
    root = Path(ticker_dir)
    return {
        "root": root,
        "run_state": root / "run_state.json",
        "data_dir": root / "data",
        "assumptions": root / "data" / "assumptions.json",
        "research_package": root / "data" / "research_package.json",
        "fetch_skeleton": root / "data" / "fetch_skeleton.json",
        "damodaran": root / "data" / "damodaran.json",
        "refresh_delta": root / "data" / "refresh_delta.json",
        "model_dir": root / "model",
        "engine_outputs": root / "model" / "engine_outputs",
        "review_dir": root / "review",
        "bundles_dir": root / "review" / "bundles",
        "verdicts_dir": root / "review" / "verdicts",
        "audit_state": root / "review" / "audit_state.json",
        "report_dir": root / "report",
        "figs_dir": root / "report" / "figs",
        "previews_dir": root / "report" / "previews",
        "report_md": root / "report" / "report.md",
        "report_pdf": root / "report" / "report.pdf",
        "history_dir": root / "history",
    }


def load_run_state(ticker_dir: Path | str) -> dict[str, Any]:
    path = Path(ticker_dir) / "run_state.json"
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def save_run_state(ticker_dir: Path | str, state: dict[str, Any]) -> Path:
    root = Path(ticker_dir)
    root.mkdir(parents=True, exist_ok=True)
    path = root / "run_state.json"
    state["updated_at"] = _now_iso()
    path.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def update_run_state(ticker_dir: Path | str, **updates: Any) -> dict[str, Any]:
    state = load_run_state(ticker_dir)
    state.update(updates)
    save_run_state(ticker_dir, state)
    return state


def init_workspace(
    ticker: str,
    *,
    base_dir: Path | str = Path("coverage"),
    company: str = "",
    reporting_currency: str = "",
    archetype: str = "default",
    author_family: str = "anthropic",
    underwriting_status: str = "preliminary",
    circulation_status: str = "internal",
    disclosure_mode: str = "internal_research",
    lang: str = "en-US",
) -> Path:
    """Create coverage/<TICKER>/ directory layout, run_state.json, and baseline research_package.json."""
    norm_ticker = _safe_ticker(ticker)
    ticker_dir = Path(base_dir) / norm_ticker
    for rel in WORKSPACE_SUBDIRS:
        (ticker_dir / rel).mkdir(parents=True, exist_ok=True)

    paths = workspace_paths(ticker_dir)
    if not paths["run_state"].is_file():
        state = {
            "schema_version": "equity-run-state.v1",
            "ticker": norm_ticker,
            "company": company.strip() or norm_ticker,
            "archetype": archetype,
            "author_family": author_family.strip().lower(),
            "underwriting_status": underwriting_status,
            "circulation_status": circulation_status,
            "disclosure_mode": disclosure_mode,
            "disclosure_verified_by_user": False,
            "lang": lang,
            "created_at": _now_iso(),
            "blockers": [],
            "steps": {},
        }
        save_run_state(ticker_dir, state)
    else:
        state = load_run_state(ticker_dir)
        changed = False
        for key, value in (
            ("company", company.strip()),
            ("archetype", archetype),
            ("author_family", author_family.strip().lower()),
            ("lang", lang),
        ):
            if value and state.get(key) != value:
                state[key] = value
                changed = True
        if changed:
            save_run_state(ticker_dir, state)

    if not paths["research_package"].is_file():
        pkg = default_package(
            ticker=norm_ticker,
            company=company.strip() or None,
            reporting_currency=reporting_currency.strip() or None,
            underwriting_status=underwriting_status,
            circulation_status=circulation_status,
        )
        pkg["disclosure"]["mode"] = disclosure_mode
        paths["research_package"].write_text(json.dumps(pkg, indent=2, ensure_ascii=False), encoding="utf-8")

    return ticker_dir


def _next_archive_dir(history_dir: Path, date_str: str) -> Path:
    candidate = history_dir / date_str
    if not candidate.exists():
        return candidate
    idx = 1
    while True:
        numbered = history_dir / f"{date_str}_{idx:02d}"
        if not numbered.exists():
            return numbered
        idx += 1


def _read_json_safe(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _extract_prior_valuation(model_dir: Path) -> dict[str, Any]:
    engine_dir = model_dir / "engine_outputs"
    if not engine_dir.is_dir():
        return {}
    out: dict[str, Any] = {}
    for stem in ("dcf", "financials", "sotp", "cyclical"):
        payload = _read_json_safe(engine_dir / f"{stem}.json")
        if payload:
            out[stem] = {
                k: payload[k]
                for k in (
                    "company",
                    "valuation_date",
                    "value_per_share",
                    "going_concern_value_per_share",
                    "sotp_value_per_share",
                    "terminal_pct_of_value",
                )
                if k in payload
            }
    mc_payload = _read_json_safe(engine_dir / "mc.json")
    if mc_payload:
        out["mc"] = {
            k: mc_payload[k]
            for k in ("median", "mean", "price", "price_percentile", "mos_band")
            if k in mc_payload
        }
    return out


def refresh_workspace(ticker_dir: Path | str, *, date_str: str | None = None) -> dict[str, Any]:
    """Archive model/, report/, review/ into history/<YYYY-MM-DD>/ and emit a refresh delta skeleton."""
    root = Path(ticker_dir)
    if not root.is_dir():
        raise FileNotFoundError(f"Workspace directory not found: {root}")

    eff_date = date_str or _today_iso()
    history_dir = root / "history"
    history_dir.mkdir(parents=True, exist_ok=True)
    archive_dir = _next_archive_dir(history_dir, eff_date)
    archive_dir.mkdir(parents=True, exist_ok=True)

    archived: list[str] = []
    for name in ARCHIVE_SUBDIRS:
        src = root / name
        if src.exists():
            shutil.move(str(src), str(archive_dir / name))
            archived.append(name)

    for rel in WORKSPACE_SUBDIRS:
        (root / rel).mkdir(parents=True, exist_ok=True)

    paths = workspace_paths(root)
    assump = _read_json_safe(paths["assumptions"]) or {}
    run_state = load_run_state(root)

    prior_assumptions = {k: assump[k] for k in DRIVER_KEYS if k in assump}
    prior_valuation = _extract_prior_valuation(archive_dir / "model")

    delta = {
        "schema_version": "equity-refresh-delta.v1",
        "ticker": run_state.get("ticker") or root.name,
        "company": assump.get("company") or run_state.get("company") or root.name,
        "refresh_date": eff_date,
        "prior_as_of": assump.get("valuation_date"),
        "prior_archive": str(archive_dir.relative_to(root)),
        "prior_valuation": prior_valuation,
        "prior_assumptions": prior_assumptions,
        "driver_deltas": {
            "growth": {
                "status": "PENDING",
                "prior_value": {k: prior_assumptions[k] for k in ("base_revenue", "revenue_growth") if k in prior_assumptions},
                "new_value": None,
                "notes": "",
            },
            "margin": {
                "status": "PENDING",
                "prior_value": {k: prior_assumptions[k] for k in ("base_operating_margin", "target_operating_margin") if k in prior_assumptions},
                "new_value": None,
                "notes": "",
            },
            "reinvestment": {
                "status": "PENDING",
                "prior_value": {k: prior_assumptions[k] for k in ("sales_to_capital",) if k in prior_assumptions},
                "new_value": None,
                "notes": "",
            },
            "risk": {
                "status": "PENDING",
                "prior_value": {k: prior_assumptions[k] for k in ("cost_of_capital_initial", "cost_of_capital_terminal", "terminal_growth", "terminal_roc") if k in prior_assumptions},
                "new_value": None,
                "notes": "",
            },
            "balance_sheet_and_shares": {
                "status": "PENDING",
                "prior_value": {k: prior_assumptions[k] for k in ("cash", "debt", "shares_outstanding") if k in prior_assumptions},
                "new_value": None,
                "notes": "",
            },
        },
        "catalysts_to_refresh": [],
    }
    paths["refresh_delta"].write_text(json.dumps(delta, indent=2, ensure_ascii=False), encoding="utf-8")

    run_state["last_refresh_date"] = eff_date
    run_state["last_archive"] = str(archive_dir.relative_to(root))
    run_state.pop("pdf_path", None)
    run_state.pop("valuation", None)
    run_state.pop("charts", None)
    run_state.pop("lint", None)
    run_state.pop("release", None)
    run_state.setdefault("history", []).append({"date": eff_date, "archive": str(archive_dir.relative_to(root))})
    save_run_state(root, run_state)

    return {
        "ticker_dir": str(root),
        "archive_dir": str(archive_dir),
        "archived": archived,
        "delta_path": str(paths["refresh_delta"]),
        "delta": delta,
    }
