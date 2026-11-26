"""Core abstractions, dataclasses, and provenance helpers for market data providers."""

from __future__ import annotations

import hashlib
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any

TODO = "FILL-IN: judgment input, not mechanically fetchable"

RELIABILITY_TIERS = ("T0", "T1", "T2", "T3", "T4")
EVIDENCE_LABELS = (
    "reported",
    "management_guidance",
    "provider_snapshot",
    "provider_consensus",
    "derived_calculation",
    "model_assumption",
    "derived_proxy",
)
FRESHNESS_STATUSES = ("current", "stale", "not_applicable")


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def parse_as_of_date(value: Any) -> date | None:
    """Parse an ISO date or datetime prefix into a ``date`` object."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def classify_freshness(
    field_name: str,
    source_type: str,
    as_of: str | None,
    period: str | None = None,
) -> str:
    """Classify source age instead of treating every dated value as current."""
    observed = parse_as_of_date(as_of)
    if observed is None:
        return "stale"
    age_days = (datetime.now(timezone.utc).date() - observed).days
    if age_days < -7:
        return "stale"

    name = str(field_name).lower()
    period_name = str(period or "").lower()
    if name == "_price" or "price" in name:
        max_age_days = 7
    elif any(token in period_name for token in ("ttm", "quarter", "10-q", "balance sheet")):
        max_age_days = 200
    elif source_type in {"regulatory_filing", "derived_from_regulatory_filing", "exchange_filing"}:
        max_age_days = 550
    else:
        max_age_days = 365
    return "current" if age_days <= max_age_days else "stale"


def millions(value: Any, *, digits: int = 1) -> float | None:
    """Convert raw units to millions, returning None on invalid input."""
    if value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num != num:  # NaN check
        return None
    return round(num / 1e6, digits)


def fcff_skeleton_template() -> dict[str, Any]:
    """Return an empty FCFF assumptions skeleton with explicit TODO judgment fields."""
    return {
        "_comment": "AUTO-GENERATED skeleton. Confirm mechanical fields and fill judgment inputs.",
        "_fetch": {},
        "_issuer_identity": {},
        "_market_snapshot": {},
        "_provenance": {},
        "_sources": {},
        "_bridge_components": {},
        "_bridge_warnings": [],
        "_history": {},
        "company": None,
        "valuation_date": None,
        "base_revenue": None,
        "_base_revenue_source": None,
        "revenue_growth": TODO,
        "_revenue_growth": "story->numbers: TAM x share path",
        "base_operating_margin": None,
        "_base_margin_source": None,
        "target_operating_margin": TODO,
        "margin_convergence_year": TODO,
        "sales_to_capital": TODO,
        "tax_rate": TODO,
        "cost_of_capital_initial": TODO,
        "cost_of_capital_terminal": TODO,
        "coc_glide_start_year": TODO,
        "coc_glide_end_year": TODO,
        "terminal_growth": TODO,
        "terminal_roc": TODO,
        "cash": None,
        "_cash_source": None,
        "debt": None,
        "_debt_source": None,
        "shares_outstanding": None,
        "_shares_source": None,
        "_price": None,
    }


def financial_skeleton_template() -> dict[str, Any]:
    """Return an empty Financials (bank/insurer) assumptions skeleton."""
    return {
        "_comment": "AUTO-GENERATED financials skeleton for financial valuation.",
        "_fetch": {},
        "_issuer_identity": {},
        "_market_snapshot": {},
        "_provenance": {},
        "_sources": {},
        "_bridge_components": {},
        "_bridge_warnings": [],
        "_history": {},
        "company": None,
        "valuation_date": None,
        "book_value_equity": None,
        "_book_value_source": None,
        "shares_outstanding": None,
        "_shares_source": None,
        "base_roe": None,
        "_base_roe_source": None,
        "target_roe": TODO,
        "_target_roe": "THROUGH-CYCLE, not peak",
        "roe_convergence_year": TODO,
        "payout_ratio": TODO,
        "cost_of_equity_initial": TODO,
        "cost_of_equity_terminal": TODO,
        "coe_glide_start_year": TODO,
        "coe_glide_end_year": TODO,
        "horizon": 10,
        "terminal_growth": TODO,
        "terminal_roe": TODO,
        "failure_probability": TODO,
        "_price": None,
    }


def stamp_provenance(
    skel: dict[str, Any],
    field_name: str,
    *,
    source_type: str,
    tier: str,
    locator: str,
    as_of: str | None = None,
    period: str | None = None,
    unit: str | None = None,
    evidence_label: str = "reported",
    publisher: str | None = None,
    freshness_status: str | None = None,
    retrieved_at: str | None = None,
) -> dict[str, Any]:
    """Attach structured field-level provenance and source register entry to a skeleton dict."""
    if tier not in RELIABILITY_TIERS:
        raise ValueError(f"invalid reliability_tier {tier!r}; expected one of {RELIABILITY_TIERS}")
    if evidence_label not in EVIDENCE_LABELS:
        raise ValueError(f"invalid evidence_label {evidence_label!r}; expected one of {EVIDENCE_LABELS}")

    ts = retrieved_at or utc_now_iso()
    freshness = freshness_status or classify_freshness(field_name, source_type, as_of, period)
    if freshness not in FRESHNESS_STATUSES:
        raise ValueError(f"invalid freshness_status {freshness!r}")

    if publisher is None:
        if "regulatory" in source_type:
            publisher = "U.S. Securities and Exchange Commission"
        elif "akshare" in locator.lower() or "cninfo" in locator.lower() or "hkex" in locator.lower():
            publisher = "AKShare Market & Filing Feed"
        else:
            publisher = "Yahoo Finance"

    source_id = "SRC-AUTO-" + hashlib.sha1(
        f"{source_type}|{locator}|{as_of or 'undated'}".encode("utf-8")
    ).hexdigest()[:12].upper()

    record = {
        "source_id": source_id,
        "source_type": source_type,
        "reliability_tier": tier,
        "evidence_label": evidence_label,
        "title": field_name,
        "publisher": publisher,
        "locator": locator,
        "as_of": as_of,
        "period": period,
        "unit": unit,
        "retrieved_at": ts,
        "freshness_status": freshness,
    }
    skel.setdefault("_provenance", {})[field_name] = record
    skel.setdefault("_sources", {})[source_id] = {
        key: record[key]
        for key in (
            "source_id",
            "source_type",
            "reliability_tier",
            "evidence_label",
            "title",
            "publisher",
            "locator",
            "as_of",
            "retrieved_at",
            "freshness_status",
        )
    }
    return record


@dataclass(frozen=True)
class FetchAttempt:
    """Record of one provider execution attempt during data gathering."""

    provider: str
    status: str  # available | partial | empty | unavailable | offline | error
    message: str = ""
    reliability_tier: str | None = None
    retrieved_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "provider": self.provider,
            "status": self.status,
            "message": self.message,
            "retrieved_at": self.retrieved_at,
        }
        if self.reliability_tier is not None:
            payload["reliability_tier"] = self.reliability_tier
        return payload


@dataclass(frozen=True)
class ConsensusData:
    """Analyst consensus estimates for a single ticker at a point in time."""

    ticker: str
    fetch_date: str
    revenue_estimates: tuple[float, ...]
    eps_estimates: tuple[float, ...]
    revenue_periods: tuple[str, ...] = ()
    eps_periods: tuple[str, ...] = ()
    ebitda_estimates: tuple[float, ...] | None = None
    target_price: float | None = None
    num_analysts: int = 0
    source: str = "yfinance"
    status: str = "available"
    warnings: tuple[str, ...] = ()
    reliability_tier: str = "T3"
    evidence_label: str = "provider_consensus"
    as_of: str | None = None
    retrieved_at: str = field(default_factory=utc_now_iso)
    locator: str = "yfinance:estimates"
    freshness_status: str = "current"
    reporting_currency: str | None = None
    trading_currency: str | None = None

    @property
    def has_data(self) -> bool:
        """True if at least one revenue or EPS estimate was fetched."""
        return len(self.revenue_estimates) > 0 or len(self.eps_estimates) > 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticker": self.ticker,
            "fetch_date": self.fetch_date,
            "source": self.source,
            "status": self.status,
            "reliability_tier": self.reliability_tier,
            "evidence_label": self.evidence_label,
            "as_of": self.as_of,
            "retrieved_at": self.retrieved_at,
            "locator": self.locator,
            "freshness_status": self.freshness_status,
            "reporting_currency": self.reporting_currency,
            "trading_currency": self.trading_currency,
            "revenue_estimates": list(self.revenue_estimates),
            "revenue_periods": list(self.revenue_periods),
            "eps_estimates": list(self.eps_estimates),
            "eps_periods": list(self.eps_periods),
            "ebitda_estimates": list(self.ebitda_estimates) if self.ebitda_estimates else None,
            "target_price": self.target_price,
            "num_analysts": self.num_analysts,
            "warnings": list(self.warnings),
        }


@dataclass
class FinancialSkeleton:
    """Structured assumptions skeleton with issuer identity, currency metadata, and provenance."""

    ticker: str
    financials_mode: bool = False
    company: str | None = None
    reporting_currency: str | None = None
    trading_currency: str | None = None
    exchange: str | None = None
    security_type: str | None = None
    valuation_date: str | None = None
    data: dict[str, Any] = field(default_factory=dict)
    issuer_identity: dict[str, Any] = field(default_factory=dict)
    market_snapshot: dict[str, Any] = field(default_factory=dict)
    provenance: dict[str, dict[str, Any]] = field(default_factory=dict)
    sources: dict[str, dict[str, Any]] = field(default_factory=dict)
    history: dict[str, Any] = field(default_factory=dict)
    bridge_components: dict[str, Any] = field(default_factory=dict)
    bridge_warnings: list[str] = field(default_factory=list)
    attempts: list[FetchAttempt] = field(default_factory=list)
    status: str = "unavailable"
    retrieved_at: str = field(default_factory=utc_now_iso)
    consensus: ConsensusData | None = None

    def __post_init__(self) -> None:
        if not self.data:
            self.data = (
                financial_skeleton_template()
                if self.financials_mode
                else fcff_skeleton_template()
            )
        self.ticker = self.ticker.upper().strip()
        if self.company and not self.data.get("company"):
            self.data["company"] = self.company
        elif self.data.get("company") and not self.company:
            self.company = self.data["company"]

        self.issuer_identity.setdefault("ticker", self.ticker)
        if self.exchange:
            self.issuer_identity.setdefault("exchange", self.exchange)
        if self.security_type:
            self.issuer_identity.setdefault("security_type", self.security_type)
        if self.reporting_currency:
            self.issuer_identity.setdefault("reporting_currency", self.reporting_currency)
        if self.trading_currency:
            self.issuer_identity.setdefault("trading_currency", self.trading_currency)

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    @classmethod
    def from_dict(
        cls,
        raw: dict[str, Any],
        *,
        ticker: str | None = None,
        financials_mode: bool = False,
        attempts: list[FetchAttempt] | None = None,
        status: str | None = None,
        consensus: ConsensusData | None = None,
    ) -> "FinancialSkeleton":
        identity = dict(raw.get("_issuer_identity") or {})
        resolved_ticker = (ticker or identity.get("ticker") or "").upper().strip()
        fetch_meta = raw.get("_fetch") or {}
        if attempts is None:
            attempts = [
                FetchAttempt(
                    provider=a.get("provider", "unknown"),
                    status=a.get("status", "error"),
                    message=a.get("message", ""),
                    reliability_tier=a.get("reliability_tier"),
                    retrieved_at=a.get("retrieved_at", utc_now_iso()),
                )
                for a in fetch_meta.get("provider_attempts", [])
            ]
        return cls(
            ticker=resolved_ticker,
            financials_mode=financials_mode,
            company=raw.get("company"),
            reporting_currency=identity.get("reporting_currency"),
            trading_currency=identity.get("trading_currency") or (raw.get("_market_snapshot") or {}).get("trading_currency") or (raw.get("_market_snapshot") or {}).get("currency"),
            exchange=identity.get("exchange"),
            security_type=identity.get("security_type"),
            valuation_date=raw.get("valuation_date"),
            data=dict(raw),
            issuer_identity=identity,
            market_snapshot=dict(raw.get("_market_snapshot") or {}),
            provenance=dict(raw.get("_provenance") or {}),
            sources=dict(raw.get("_sources") or {}),
            history=dict(raw.get("_history") or {}),
            bridge_components=dict(raw.get("_bridge_components") or {}),
            bridge_warnings=list(raw.get("_bridge_warnings") or []),
            attempts=attempts,
            status=status or fetch_meta.get("status", "unavailable"),
            retrieved_at=fetch_meta.get("retrieved_at") or utc_now_iso(),
            consensus=consensus,
        )

    def to_dict(self) -> dict[str, Any]:
        out = dict(self.data)
        if self.company is not None:
            out["company"] = self.company
        if self.valuation_date is not None:
            out["valuation_date"] = self.valuation_date

        identity = dict(out.get("_issuer_identity") or {})
        identity.update(self.issuer_identity)
        identity["ticker"] = self.ticker
        if self.reporting_currency:
            identity["reporting_currency"] = self.reporting_currency
        if self.trading_currency:
            identity["trading_currency"] = self.trading_currency
        if self.exchange:
            identity["exchange"] = self.exchange
        if self.security_type:
            identity["security_type"] = self.security_type
        out["_issuer_identity"] = identity

        snapshot = dict(out.get("_market_snapshot") or {})
        snapshot.update(self.market_snapshot)
        if self.trading_currency and not snapshot.get("trading_currency"):
            snapshot["trading_currency"] = self.trading_currency
        if self.reporting_currency and not snapshot.get("reporting_currency"):
            snapshot["reporting_currency"] = self.reporting_currency
        out["_market_snapshot"] = snapshot

        out["_provenance"] = {**(out.get("_provenance") or {}), **self.provenance}
        out["_sources"] = {**(out.get("_sources") or {}), **self.sources}
        out["_history"] = {**(out.get("_history") or {}), **self.history}
        out["_bridge_components"] = {
            **(out.get("_bridge_components") or {}),
            **self.bridge_components,
        }
        existing_warnings = list(out.get("_bridge_warnings") or [])
        for w in self.bridge_warnings:
            if w not in existing_warnings:
                existing_warnings.append(w)
        out["_bridge_warnings"] = existing_warnings

        if not out.get("_fetch"):
            used = [a.provider for a in self.attempts if a.status in {"available", "partial"}]
            out["_fetch"] = {
                "status": self.status,
                "source_priority": [a.provider for a in self.attempts],
                "providers_used": used,
                "provider_attempts": [a.to_dict() for a in self.attempts],
                "retrieved_at": self.retrieved_at,
            }
        if self.consensus is not None:
            out["_consensus"] = self.consensus.to_dict()
        return out


class MarketDataProvider(ABC):
    """Abstract provider interface for company financial skeletons and analyst consensus."""

    name: str = "base"
    reliability_tier: str = "T3"

    @abstractmethod
    def supports(self, ticker: str) -> bool:
        """Return True if this provider supports the given ticker."""

    @abstractmethod
    def fetch_financials(
        self,
        ticker: str,
        *,
        financials_mode: bool = False,
    ) -> FinancialSkeleton:
        """Fetch financial statements and market snapshot for ``ticker``."""

    @abstractmethod
    def fetch_consensus(self, ticker: str) -> ConsensusData | None:
        """Fetch analyst consensus estimates for ``ticker``, or None if unsupported."""
