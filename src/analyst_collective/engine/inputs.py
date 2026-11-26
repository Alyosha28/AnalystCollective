"""Immutable input model and validator for the intrinsic-DCF valuation engine.

All monetary values are in MILLIONS of the reporting currency (USD by default).
Rates are decimals (0.40 == 40%). Everything here is frozen / immutable so a set
of assumptions can be passed around, copied with overrides, and reasoned about
without hidden mutation.
"""

from __future__ import annotations

import argparse
import json
import math
import re
from dataclasses import MISSING, asdict, dataclass, field, fields, replace
from datetime import date
from pathlib import Path
from typing import Optional


@dataclass(frozen=True)
class Segment:
    """A revenue segment built bottom-up as TAM x market-share, or via an
    explicit revenue path."""

    name: str
    base_revenue: float                       # year-0 revenue ($M)
    tam_path: Optional[tuple] = None          # total market size, years 1..N ($M)
    share_path: Optional[tuple] = None        # market share, years 1..N (decimal)
    revenue_path: Optional[tuple] = None      # explicit revenue, years 1..N ($M)

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("segment name must be a non-empty string.")
        _require_finite_number(self.base_revenue, f"{self.name}.base_revenue")
        if self.base_revenue < 0:
            raise ValueError(f"{self.name}.base_revenue must be >= 0.")
        if self.revenue_path is not None and (
            self.tam_path is not None or self.share_path is not None
        ):
            raise ValueError(
                f"Segment '{self.name}' must use either revenue_path or "
                "(tam_path & share_path), not both."
            )
        if (self.tam_path is None) != (self.share_path is None):
            raise ValueError(
                f"Segment '{self.name}' needs both tam_path and share_path."
            )
        for label, values in (
            ("revenue_path", self.revenue_path),
            ("tam_path", self.tam_path),
            ("share_path", self.share_path),
        ):
            if values is None:
                continue
            for index, value in enumerate(values):
                _require_finite_number(value, f"{self.name}.{label}[{index}]")
                if value < 0:
                    raise ValueError(f"{self.name}.{label}[{index}] must be >= 0.")
        if self.share_path is not None and any(value > 1 for value in self.share_path):
            raise ValueError(f"{self.name}.share_path values must be <= 1.")

    def revenues(self, n_years: int) -> tuple:
        """Return revenue for years 1..n_years ($M)."""
        if self.revenue_path is not None:
            _require_len(self.revenue_path, n_years, f"{self.name}.revenue_path")
            return tuple(float(x) for x in self.revenue_path)
        if self.tam_path is not None and self.share_path is not None:
            _require_len(self.tam_path, n_years, f"{self.name}.tam_path")
            _require_len(self.share_path, n_years, f"{self.name}.share_path")
            return tuple(float(t) * float(s) for t, s in zip(self.tam_path, self.share_path))
        raise ValueError(
            f"Segment '{self.name}' needs either revenue_path or (tam_path & share_path)."
        )


@dataclass(frozen=True)
class ValuationInputs:
    """The full set of intrinsic-DCF assumptions for one company at one date."""

    company: str
    valuation_date: str                       # ISO date, e.g. "2023-06-10"

    # --- Driver 1: growth -------------------------------------------------
    base_revenue: float                       # trailing/base-year revenue ($M)
    revenue_growth: tuple                     # growth rate for each of years 1..N

    # --- Driver 2: profitability -----------------------------------------
    base_operating_margin: float              # current (adjusted) pre-tax op margin
    target_operating_margin: float            # steady-state pre-tax op margin
    margin_convergence_year: int              # year by which target is reached

    # --- Driver 3: reinvestment efficiency -------------------------------
    sales_to_capital: float                   # $ revenue per $ capital invested

    # --- Driver 4: risk ---------------------------------------------------
    tax_rate: float                           # marginal tax rate
    cost_of_capital_initial: float            # CoC during initial growth period
    cost_of_capital_terminal: float           # mature/market CoC
    coc_glide_start_year: int                 # year CoC begins drifting down
    coc_glide_end_year: int                   # year CoC reaches terminal

    # --- Terminal value ---------------------------------------------------
    terminal_growth: float                    # stable growth (<= riskfree rate)
    terminal_roc: float                       # stable return on capital -> reinvestment

    # --- Bridge from operating assets to per-share value ------------------
    cash: float                               # cash + marketable securities ($M)
    debt: float                               # total debt ($M)
    shares_outstanding: float                 # millions of shares
    minority_interests: float = 0.0           # ($M)
    nonoperating_assets: float = 0.0          # cross-holdings etc. ($M)
    failure_probability: float = 0.0          # P(catastrophic failure)
    failure_value_per_share: float = 0.0      # distress value / share if failure

    # --- Optional tax ramp (effective today -> marginal long-term) -------
    effective_tax_rate: Optional[float] = None  # initial effective rate; if None, flat tax_rate
    tax_convergence_year: int = 1               # year effective rate reaches marginal (tax_rate)

    # --- Optional bottoms-up segments (override base_revenue/revenue_growth)
    segments: tuple = field(default_factory=tuple)

    def __post_init__(self):
        """Validate economic invariants up front so a bad assumption fails loudly."""
        if not isinstance(self.company, str) or not self.company.strip():
            raise ValueError("company must be a non-empty string.")
        numeric_fields = (
            "base_revenue", "base_operating_margin", "target_operating_margin",
            "sales_to_capital", "tax_rate", "cost_of_capital_initial",
            "cost_of_capital_terminal", "terminal_growth", "terminal_roc",
            "cash", "debt", "shares_outstanding", "minority_interests",
            "nonoperating_assets", "failure_probability",
            "failure_value_per_share",
        )
        for name in numeric_fields:
            _require_finite_number(getattr(self, name), name)
        if self.effective_tax_rate is not None:
            _require_finite_number(self.effective_tax_rate, "effective_tax_rate")
        for name in (
            "margin_convergence_year", "coc_glide_start_year",
            "coc_glide_end_year", "tax_convergence_year",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int):
                raise TypeError(f"{name} must be an integer.")
        if not isinstance(self.revenue_growth, tuple):
            raise TypeError("revenue_growth must be an array/tuple.")
        if len(self.revenue_growth) < 2:
            raise ValueError("revenue_growth must contain at least two forecast years.")
        for index, growth in enumerate(self.revenue_growth):
            _require_finite_number(growth, f"revenue_growth[{index}]")
            if growth <= -1:
                raise ValueError(f"revenue_growth[{index}] must be greater than -1.")
        if self.base_revenue <= 0:
            raise ValueError("base_revenue must be positive.")
        if self.sales_to_capital <= 0:
            raise ValueError("sales_to_capital must be positive.")
        if self.cost_of_capital_initial <= 0 or self.cost_of_capital_terminal <= 0:
            raise ValueError("cost of capital inputs must be positive.")
        if self.shares_outstanding <= 0:
            raise ValueError("shares_outstanding must be positive.")
        if self.terminal_growth < 0:
            raise ValueError("terminal_growth must be >= 0.")
        if self.terminal_roc <= self.terminal_growth:
            raise ValueError(
                f"terminal_roc ({self.terminal_roc}) must exceed terminal_growth "
                f"({self.terminal_growth}); otherwise the implied reinvestment rate "
                f"g/ROC is >= 100% and terminal FCFF is non-positive.")
        if self.cost_of_capital_terminal <= self.terminal_growth:
            raise ValueError(
                f"terminal cost of capital ({self.cost_of_capital_terminal}) must "
                f"exceed terminal_growth ({self.terminal_growth}).")
        if self.margin_convergence_year < 1:
            raise ValueError("margin_convergence_year must be >= 1.")
        if self.coc_glide_start_year < 1:
            raise ValueError("coc_glide_start_year must be >= 1.")
        if self.coc_glide_end_year <= self.coc_glide_start_year:
            raise ValueError(
                f"coc_glide_end_year ({self.coc_glide_end_year}) must exceed "
                f"coc_glide_start_year ({self.coc_glide_start_year}); otherwise "
                f"the CoC path degenerates to a step function instead of a glide.")
        if not (0.0 <= self.tax_rate < 1.0):
            raise ValueError("tax_rate must be in [0, 1).")
        if self.effective_tax_rate is not None and not (0.0 <= self.effective_tax_rate < 1.0):
            raise ValueError("effective_tax_rate must be in [0, 1).")
        if not (0.0 <= self.failure_probability <= 1.0):
            raise ValueError("failure_probability must be in [0, 1].")
        if self.segments:
            self.revenue_path()

    @property
    def horizon(self) -> int:
        return len(self.revenue_growth)

    def with_(self, **overrides) -> "ValuationInputs":
        """Return a new ValuationInputs with fields replaced (immutable update)."""
        return replace(self, **overrides)

    def revenue_path(self) -> tuple:
        """Revenue for years 0..N. If segments are supplied, build bottom-up
        and DERIVE base_revenue + growth from them; otherwise compound
        base_revenue by revenue_growth."""
        n = self.horizon
        if self.segments:
            base = sum(s.base_revenue for s in self.segments)
            per_year = [sum(col) for col in zip(*[s.revenues(n) for s in self.segments])]
            return tuple([base] + per_year)
        revs = [self.base_revenue]
        for g in self.revenue_growth:
            revs.append(revs[-1] * (1.0 + g))
        return tuple(revs)

    def to_dict(self) -> dict:
        return asdict(self)


def _require_len(seq, n: int, label: str) -> None:
    if len(seq) != n:
        raise ValueError(f"{label} must have length {n}, got {len(seq)}.")


def _require_finite_number(value, label: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{label} must be a number.")
    if not math.isfinite(float(value)):
        raise ValueError(f"{label} must be finite.")


def _tuplify(d: dict) -> dict:
    """Convert JSON lists into tuples for the frozen dataclasses.
    Keys starting with '_' are treated as comments and dropped."""
    out = {k: v for k, v in d.items() if not k.startswith("_")}
    for key in ("revenue_growth",):
        if key in out and out[key] is not None:
            out[key] = tuple(out[key])
    segs = out.get("segments")
    if segs:
        built = []
        for s in segs:
            s = dict(s)
            for k in ("tam_path", "share_path", "revenue_path"):
                if s.get(k) is not None:
                    s[k] = tuple(s[k])
            built.append(Segment(**s))
        out["segments"] = tuple(built)
    return out


def build_declining_growth(base_revenue: float, target_terminal_revenue: float,
                           terminal_growth: float, n: int) -> tuple:
    """Solve the year-1 growth rate for a path that declines linearly from g1
    (year 1) to terminal_growth (year n) and compounds base_revenue up to
    target_terminal_revenue in year n. Returns n growth rates."""
    if n < 2:
        raise ValueError("forecast horizon n must be at least 2.")
    _require_finite_number(base_revenue, "base_revenue")
    _require_finite_number(target_terminal_revenue, "target_terminal_revenue")
    _require_finite_number(terminal_growth, "terminal_growth")
    if base_revenue <= 0 or target_terminal_revenue <= 0:
        raise ValueError("base and terminal revenue must be positive.")

    def path(g1: float) -> list:
        return [g1 + (terminal_growth - g1) * ((t - 1) / (n - 1)) for t in range(1, n + 1)]

    def final(g1: float) -> float:
        rev = base_revenue
        for g in path(g1):
            rev *= (1.0 + g)
        return rev

    lo, hi = -0.5, 5.0
    for _ in range(200):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if final(mid) < target_terminal_revenue else (lo, mid)
    return tuple(round(x, 6) for x in path((lo + hi) / 2))


def load_inputs(path: str | Path) -> ValuationInputs:
    """Load a ValuationInputs from a JSON assumptions file."""
    with open(path, "r", encoding="utf-8") as fh:
        raw = json.load(fh)
    return ValuationInputs(**_tuplify(raw))


def inputs_from_dict(raw: dict) -> ValuationInputs:
    """Construct ValuationInputs from a raw dictionary."""
    return ValuationInputs(**_tuplify(raw))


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
    """Validate raw assumptions dict against the live DCF engine contract."""
    from . import dcf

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
            dcf.value(model)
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
    """Validate an assumptions JSON file on disk."""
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


def validate_assumptions(path_or_dict: str | Path | dict) -> dict:
    """Validate assumptions from a file path or dictionary."""
    if isinstance(path_or_dict, (str, Path)):
        return validate_file(path_or_dict)
    return validate_data(path_or_dict)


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
