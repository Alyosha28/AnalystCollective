"""Provider routing, plugin entry-point discovery, and unified company data fetch API."""

from __future__ import annotations

import copy
import os
from importlib import metadata
from typing import Any

from .cn_hk import CnHkProvider, parse_cn_hk_ticker
from .edgar import EdgarProvider
from .provider import (
    ConsensusData,
    FetchAttempt,
    FinancialSkeleton,
    MarketDataProvider,
    fcff_skeleton_template,
    financial_skeleton_template,
    utc_now_iso,
)
from .yfinance_adapter import YFinanceProvider

ENTRY_POINT_GROUP = "analyst_collective.providers"


def is_cn_hk_ticker(ticker: str) -> bool:
    """Return True if ``ticker`` is an A-share (.SS/.SZ/.BJ/6-digit) or HK (.HK) symbol."""
    return parse_cn_hk_ticker(ticker) is not None


def _instantiate_plugin(loaded: Any) -> MarketDataProvider | None:
    if isinstance(loaded, MarketDataProvider):
        return loaded
    if isinstance(loaded, type) and issubclass(loaded, MarketDataProvider):
        return loaded()
    if callable(loaded):
        instance = loaded()
        if isinstance(instance, MarketDataProvider):
            return instance
    return None


def discover_entry_point_providers() -> dict[str, MarketDataProvider]:
    """Load external MarketDataProvider plugins registered via entry points."""
    plugins: dict[str, MarketDataProvider] = {}
    try:
        eps = metadata.entry_points(group=ENTRY_POINT_GROUP)
    except TypeError:
        eps = metadata.entry_points().get(ENTRY_POINT_GROUP, ())
    for ep in eps:
        try:
            loaded = ep.load()
            provider = _instantiate_plugin(loaded)
            if provider is not None:
                plugins[ep.name.lower()] = provider
        except Exception:
            continue
    return plugins


def builtin_providers() -> dict[str, MarketDataProvider]:
    """Return built-in MarketDataProvider instances keyed by canonical name."""
    edgar = EdgarProvider()
    yf_provider = YFinanceProvider()
    cn_hk = CnHkProvider()
    return {
        "edgar": edgar,
        "yfinance": yf_provider,
        "cn_hk": cn_hk,
        "akshare": cn_hk,
    }


def resolve_provider_order(
    ticker: str,
    *,
    provider: str = "auto",
    plugins: dict[str, MarketDataProvider] | None = None,
) -> list[str]:
    """Determine ordered provider names for ``ticker`` honoring ``AC_PROVIDER``."""
    requested = provider.strip() if provider else "auto"
    if requested.lower() == "auto":
        env_override = os.environ.get("AC_PROVIDER", "").strip()
        if env_override:
            requested = env_override

    lowered = requested.lower()
    if lowered == "offline":
        return []
    if lowered == "auto":
        if is_cn_hk_ticker(ticker):
            return ["cn_hk", "yfinance"]
        return ["edgar", "yfinance"]

    available = {**builtin_providers(), **(plugins or {})}
    names: list[str] = []
    for token in [part.strip().lower() for part in requested.split(",") if part.strip()]:
        if token not in available:
            raise ValueError(
                f"Unknown market data provider {token!r}. "
                f"Available: {sorted(set(available) | {'auto', 'offline'})}"
            )
        names.append(token)
    return names


def _merge_skeleton_non_destructive(
    base: dict[str, Any],
    incoming: dict[str, Any],
) -> dict[str, Any]:
    """Merge ``incoming`` into ``base`` without overwriting already-populated fields."""
    merged = copy.deepcopy(base)

    scalar_fields = (
        "company",
        "valuation_date",
        "base_revenue",
        "_base_revenue_source",
        "base_operating_margin",
        "_base_margin_source",
        "cash",
        "_cash_source",
        "debt",
        "_debt_source",
        "shares_outstanding",
        "_shares_source",
        "book_value_equity",
        "_book_value_source",
        "base_roe",
        "_base_roe_source",
        "_price",
    )
    for field_name in scalar_fields:
        if merged.get(field_name) is None and incoming.get(field_name) is not None:
            merged[field_name] = incoming[field_name]

    base_id = merged.setdefault("_issuer_identity", {})
    for k, v in (incoming.get("_issuer_identity") or {}).items():
        if base_id.get(k) in (None, "") and v not in (None, ""):
            base_id[k] = v

    base_snap = merged.setdefault("_market_snapshot", {})
    for k, v in (incoming.get("_market_snapshot") or {}).items():
        if base_snap.get(k) in (None, "") and v not in (None, ""):
            base_snap[k] = v

    base_comp = merged.setdefault("_bridge_components", {})
    for k, v in (incoming.get("_bridge_components") or {}).items():
        if base_comp.get(k) is None and v is not None:
            base_comp[k] = v

    warnings = list(merged.get("_bridge_warnings") or [])
    for w in incoming.get("_bridge_warnings") or []:
        if w not in warnings:
            warnings.append(w)
    merged["_bridge_warnings"] = warnings

    base_prov = merged.setdefault("_provenance", {})
    for k, v in (incoming.get("_provenance") or {}).items():
        if k not in base_prov:
            base_prov[k] = v

    base_sources = merged.setdefault("_sources", {})
    for k, v in (incoming.get("_sources") or {}).items():
        if k not in base_sources:
            base_sources[k] = v

    if not (merged.get("_history") or {}).get("annual") and (incoming.get("_history") or {}).get("annual"):
        merged["_history"] = copy.deepcopy(incoming["_history"])

    return merged


def fetch_company_data(
    ticker: str,
    *,
    provider: str = "auto",
    financials_mode: bool = False,
) -> dict[str, Any]:
    """Fetch financial skeleton + market snapshot + consensus for US, HK, or CN equities."""
    norm_ticker = ticker.strip().upper()
    skel = (
        financial_skeleton_template()
        if financials_mode
        else fcff_skeleton_template()
    )
    skel["_issuer_identity"]["ticker"] = norm_ticker

    plugins = discover_entry_point_providers()
    providers = {**builtin_providers(), **plugins}
    order = resolve_provider_order(norm_ticker, provider=provider, plugins=plugins)

    attempts: list[dict[str, Any]] = []
    used: list[str] = []
    consensus_obj: ConsensusData | None = None

    for prov_name in order:
        prov = providers[prov_name]
        if not prov.supports(norm_ticker):
            attempts.append(
                FetchAttempt(
                    provider=prov_name,
                    status="unavailable",
                    message=f"{prov_name} does not support ticker {norm_ticker}",
                    reliability_tier=prov.reliability_tier,
                ).to_dict()
            )
            continue

        try:
            result: FinancialSkeleton = prov.fetch_financials(
                norm_ticker, financials_mode=financials_mode
            )
            prov_attempts = [a.to_dict() for a in result.attempts]
            if not prov_attempts:
                prov_attempts = [
                    FetchAttempt(
                        provider=prov_name,
                        status="available" if result.status in {"available", "partial"} else result.status,
                        message=prov_name,
                        reliability_tier=prov.reliability_tier,
                    ).to_dict()
                ]
            attempts.extend(prov_attempts)

            if result.status in {"available", "partial"}:
                skel = _merge_skeleton_non_destructive(skel, result.to_dict())
                used.append(prov_name)
        except Exception as exc:
            attempts.append(
                FetchAttempt(
                    provider=prov_name,
                    status="error",
                    message=f"{prov_name} error: {exc}",
                    reliability_tier=prov.reliability_tier,
                ).to_dict()
            )

        if consensus_obj is None or not consensus_obj.has_data:
            try:
                cand_consensus = prov.fetch_consensus(norm_ticker)
                if cand_consensus is not None:
                    if cand_consensus.has_data or consensus_obj is None:
                        consensus_obj = cand_consensus
            except Exception:
                pass

    if not order and (provider.strip().lower() == "offline" or os.environ.get("AC_PROVIDER", "").strip().lower() == "offline"):
        overall_status = "offline"
    elif not used:
        if attempts and all(a.get("status") == "offline" for a in attempts):
            overall_status = "offline"
        else:
            overall_status = "unavailable"
    else:
        required = (
            ("company", "shares_outstanding", "book_value_equity")
            if financials_mode
            else ("company", "shares_outstanding", "base_revenue", "cash", "debt")
        )
        values_complete = all(skel.get(f) is not None for f in required)
        dated_fields = [f for f in required if f != "company"]
        prov_complete = all(
            skel.get("_provenance", {}).get(f, {}).get("as_of")
            for f in dated_fields
        )
        overall_status = "available" if (values_complete and prov_complete) else "partial"

    skel["_fetch"] = {
        "status": overall_status,
        "source_priority": order if order else ["offline"],
        "providers_used": used,
        "provider_attempts": attempts,
        "retrieved_at": utc_now_iso(),
    }
    if consensus_obj is not None:
        skel["_consensus"] = consensus_obj.to_dict()

    return skel
