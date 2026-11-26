"""Market data providers, Damodaran cost-of-capital snapshot, and routing registry."""

from .cn_hk import CnHkProvider, parse_cn_hk_ticker
from .damodaran import fetch_damodaran_snapshot
from .edgar import EdgarProvider
from .provider import (
    TODO,
    ConsensusData,
    FetchAttempt,
    FinancialSkeleton,
    MarketDataProvider,
)
from .registry import (
    discover_entry_point_providers,
    fetch_company_data,
    is_cn_hk_ticker,
    resolve_provider_order,
)
from .yfinance_adapter import DeviationAnalysis, YFinanceProvider, analyze_deviation, fetch_consensus

__all__ = [
    "CnHkProvider",
    "ConsensusData",
    "DeviationAnalysis",
    "EdgarProvider",
    "FetchAttempt",
    "FinancialSkeleton",
    "MarketDataProvider",
    "TODO",
    "YFinanceProvider",
    "analyze_deviation",
    "discover_entry_point_providers",
    "fetch_company_data",
    "fetch_consensus",
    "fetch_damodaran_snapshot",
    "is_cn_hk_ticker",
    "parse_cn_hk_ticker",
    "resolve_provider_order",
]
