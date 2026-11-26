"""Comprehensive offline unit tests for analyst_collective.data."""

from __future__ import annotations

import json
import sys
import types
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

from analyst_collective.data import (
    TODO,
    CnHkProvider,
    ConsensusData,
    EdgarProvider,
    FetchAttempt,
    FinancialSkeleton,
    MarketDataProvider,
    YFinanceProvider,
    fetch_company_data,
    fetch_consensus,
    fetch_damodaran_snapshot,
    parse_cn_hk_ticker,
    resolve_provider_order,
)
from analyst_collective.data import damodaran as damodaran_mod
from analyst_collective.data import edgar as edgar_mod
from analyst_collective.data import registry as registry_mod
from analyst_collective.data.provider import classify_freshness, stamp_provenance


# ---------------------------------------------------------------------------
# 1. Provider ABC & Provenance
# ---------------------------------------------------------------------------


def test_market_data_provider_abc_enforces_interface():
    with pytest.raises(TypeError):
        MarketDataProvider()  # type: ignore[abstract]

    class IncompleteProvider(MarketDataProvider):
        def supports(self, ticker: str) -> bool:
            return True

    with pytest.raises(TypeError):
        IncompleteProvider()  # type: ignore[abstract]


def test_provenance_tiers_and_freshness_guards():
    skel: dict = {}
    with pytest.raises(ValueError, match="reliability_tier"):
        stamp_provenance(skel, "base_revenue", source_type="regulatory_filing", tier="T9", locator="x")
    with pytest.raises(ValueError, match="evidence_label"):
        stamp_provenance(
            skel,
            "base_revenue",
            source_type="regulatory_filing",
            tier="T0",
            locator="x",
            evidence_label="guessed",
        )

    assert classify_freshness("_price", "market_data_aggregator", None) == "stale"
    old_date = (datetime.now(timezone.utc).date() - timedelta(days=20)).isoformat()
    assert classify_freshness("_price", "market_data_aggregator", old_date) == "stale"
    recent_date = (datetime.now(timezone.utc).date() - timedelta(days=2)).isoformat()
    assert classify_freshness("_price", "market_data_aggregator", recent_date) == "current"


def test_financial_skeleton_and_consensus_serialization():
    attempt = FetchAttempt(provider="edgar", status="available", message="ok", reliability_tier="T0")
    cons = ConsensusData(
        ticker="NVDA",
        fetch_date="2026-11-26",
        revenue_estimates=(130000.0, 180000.0),
        eps_estimates=(2.95, 4.10),
        revenue_periods=("0y", "+1y"),
        eps_periods=("0y", "+1y"),
        reliability_tier="T3",
        reporting_currency="USD",
        trading_currency="USD",
    )
    skel = FinancialSkeleton(
        ticker="nvda",
        company="NVIDIA CORP",
        reporting_currency="USD",
        trading_currency="USD",
        attempts=[attempt],
        status="partial",
        consensus=cons,
    )
    payload = skel.to_dict()
    assert payload["_issuer_identity"]["ticker"] == "NVDA"
    assert payload["_issuer_identity"]["reporting_currency"] == "USD"
    assert payload["_issuer_identity"]["trading_currency"] == "USD"
    assert payload["revenue_growth"] == TODO
    assert payload["_consensus"]["reliability_tier"] == "T3"
    assert payload["_fetch"]["providers_used"] == ["edgar"]


# ---------------------------------------------------------------------------
# 2. SEC EDGAR Adapter
# ---------------------------------------------------------------------------


def _sample_edgar_payload():
    tickers = {"0": {"cik_str": 1045810, "ticker": "NVDA", "title": "NVIDIA CORP"}}
    facts = {
        "entityName": "NVIDIA CORP",
        "facts": {
            "dei": {
                "EntityCommonStockSharesOutstanding": {
                    "units": {
                        "shares": [
                            {"val": 24_500_000_000, "end": "2026-01-25", "filed": "2026-02-25", "form": "10-K", "fp": "FY", "accn": "0001045810-26-000010"}
                        ]
                    }
                }
            },
            "us-gaap": {
                "RevenueFromContractWithCustomerExcludingAssessedTax": {
                    "units": {
                        "USD": [
                            {"val": 60_922_000_000, "start": "2023-01-30", "end": "2024-01-28", "filed": "2024-02-21", "form": "10-K", "fp": "FY", "accn": "0001045810-24-000010"},
                            {"val": 130_497_000_000, "start": "2024-01-29", "end": "2025-01-26", "filed": "2025-02-26", "form": "10-K", "fp": "FY", "accn": "0001045810-25-000010"},
                            {"val": 180_000_000_000, "start": "2025-01-27", "end": "2026-01-25", "filed": "2026-02-25", "form": "10-K", "fp": "FY", "accn": "0001045810-26-000010"},
                        ]
                    }
                },
                "OperatingIncomeLoss": {
                    "units": {
                        "USD": [
                            {"val": 32_972_000_000, "start": "2023-01-30", "end": "2024-01-28", "filed": "2024-02-21", "form": "10-K", "fp": "FY", "accn": "0001045810-24-000010"},
                            {"val": 81_453_000_000, "start": "2024-01-29", "end": "2025-01-26", "filed": "2025-02-26", "form": "10-K", "fp": "FY", "accn": "0001045810-25-000010"},
                            {"val": 117_000_000_000, "start": "2025-01-27", "end": "2026-01-25", "filed": "2026-02-25", "form": "10-K", "fp": "FY", "accn": "0001045810-26-000010"},
                        ]
                    }
                },
                "ResearchAndDevelopmentExpense": {
                    "units": {
                        "USD": [
                            {"val": 12_914_000_000, "start": "2024-01-29", "end": "2025-01-26", "filed": "2025-02-26", "form": "10-K", "fp": "FY", "accn": "0001045810-25-000010"},
                            {"val": 16_000_000_000, "start": "2025-01-27", "end": "2026-01-25", "filed": "2026-02-25", "form": "10-K", "fp": "FY", "accn": "0001045810-26-000010"},
                        ]
                    }
                },
                "ShareBasedCompensation": {
                    "units": {
                        "USD": [
                            {"val": 4_737_000_000, "start": "2024-01-29", "end": "2025-01-26", "filed": "2025-02-26", "form": "10-K", "fp": "FY", "accn": "0001045810-25-000010"},
                            {"val": 5_500_000_000, "start": "2025-01-27", "end": "2026-01-25", "filed": "2026-02-25", "form": "10-K", "fp": "FY", "accn": "0001045810-26-000010"},
                        ]
                    }
                },
                "OperatingLeaseLiability": {
                    "units": {
                        "USD": [
                            {"val": 1_800_000_000, "end": "2026-01-25", "filed": "2026-02-25", "form": "10-K", "fp": "FY", "accn": "0001045810-26-000010"}
                        ]
                    }
                },
                "CashAndCashEquivalentsAtCarryingValue": {
                    "units": {
                        "USD": [
                            {"val": 8_589_000_000, "end": "2026-01-25", "filed": "2026-02-25", "form": "10-K", "fp": "FY", "accn": "0001045810-26-000010"}
                        ]
                    }
                },
                "MarketableSecuritiesCurrent": {
                    "units": {
                        "USD": [
                            {"val": 34_621_000_000, "end": "2026-01-25", "filed": "2026-02-25", "form": "10-K", "fp": "FY", "accn": "0001045810-26-000010"}
                        ]
                    }
                },
                "LongTermDebtNoncurrent": {
                    "units": {
                        "USD": [
                            {"val": 8_463_000_000, "end": "2026-01-25", "filed": "2026-02-25", "form": "10-K", "fp": "FY", "accn": "0001045810-26-000010"}
                        ]
                    }
                },
                "WeightedAverageNumberOfDilutedSharesOutstanding": {
                    "units": {
                        "shares": [
                            {"val": 24_804_000_000, "start": "2024-01-29", "end": "2025-01-26", "filed": "2025-02-26", "form": "10-K", "fp": "FY", "accn": "0001045810-25-000010"},
                            {"val": 24_700_000_000, "start": "2025-01-27", "end": "2026-01-25", "filed": "2026-02-25", "form": "10-K", "fp": "FY", "accn": "0001045810-26-000010"},
                        ]
                    }
                },
            },
        },
    }
    return tickers, facts


def test_edgar_extracts_t0_facts_and_multiyear_history(monkeypatch):
    tickers, facts = _sample_edgar_payload()

    class _Resp:
        def __init__(self, data):
            self._data = json.dumps(data).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return self._data

    def fake_urlopen(req, timeout=20):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if "company_tickers.json" in url:
            return _Resp(tickers)
        if "CIK0001045810.json" in url:
            return _Resp(facts)
        raise AssertionError(f"unexpected URL: {url}")

    monkeypatch.setattr(edgar_mod.urllib.request, "urlopen", fake_urlopen)
    prov = EdgarProvider()
    assert prov.supports("NVDA") is True
    assert prov.supports("0700.HK") is False
    assert prov.supports("601899.SS") is False
    assert prov.supports("601899") is False

    skel = prov.fetch_financials("NVDA").to_dict()
    assert skel["company"] == "NVIDIA CORP"
    assert skel["base_revenue"] == 180000.0
    assert skel["base_operating_margin"] == 0.65
    assert skel["shares_outstanding"] == 24500.0
    assert skel["cash"] == 43210.0  # 8589 + 34621
    assert skel["_bridge_components"]["rd_expense"] == 16000.0
    assert skel["_bridge_components"]["sbc"] == 5500.0
    assert skel["_bridge_components"]["lease_liabilities"] == 1800.0
    assert skel["_bridge_components"]["diluted_shares"] == 24700.0
    assert skel["_bridge_components"]["long_term_debt"] == 8463.0

    # Tier discipline: reported facts T0, derived ratios T3
    assert skel["_provenance"]["base_revenue"]["reliability_tier"] == "T0"
    assert skel["_provenance"]["_bridge_components.rd_expense"]["reliability_tier"] == "T0"
    assert skel["_provenance"]["base_operating_margin"]["reliability_tier"] == "T3"
    assert skel["_provenance"]["base_operating_margin"]["evidence_label"] == "derived_calculation"

    # Multi-year history
    annual = skel["_history"]["annual"]
    assert len(annual) == 3
    assert [row["end_date"] for row in annual] == ["2024-01-28", "2025-01-26", "2026-01-25"]
    assert annual[-1]["revenue"] == 180000.0
    assert annual[-1]["sbc"] == 5500.0
    assert prov.fetch_consensus("NVDA") is None


def test_edgar_never_relabels_non_usd_units():
    facts = {"Revenues": {"units": {"EUR": [{"val": 100, "end": "2025-12-31"}]}}}
    assert edgar_mod._edgar_latest_fact(facts, ("Revenues",)) == (None, None)


# ---------------------------------------------------------------------------
# 3. YFinance Adapter (always T3)
# ---------------------------------------------------------------------------


def test_yfinance_supplement_and_consensus_always_t3(monkeypatch):
    class Frame:
        def iterrows(self):
            return iter([
                ("0q", {"avg": 30_000_000_000}),
                ("0y", {"avg": 195_000_000_000}),
                ("+1y", {"avg": 240_000_000_000}),
            ])

    class FakeTicker:
        info = {
            "longName": "NVIDIA Corporation",
            "exchange": "NMS",
            "quoteType": "EQUITY",
            "financialCurrency": "USD",
            "currency": "USD",
            "currentPrice": 140.5,
            "regularMarketTime": 1_795_000_000,
            "mostRecentQuarter": 1_790_000_000,
            "sharesOutstanding": 24_500_000_000,
            "totalRevenue": 180_000_000_000,
            "totalCash": 43_210_000_000,
            "totalDebt": 10_000_000_000,
            "operatingMargins": 0.62,
            "targetMeanPrice": 175.0,
            "numberOfAnalystOpinions": 42,
        }
        revenue_estimates = Frame()
        earnings_estimates = {"+1y": 4.2, "0y": 3.1, "-1y": 2.1}

    fake_yf = types.SimpleNamespace(Ticker=lambda _t: FakeTicker())
    monkeypatch.setitem(sys.modules, "yfinance", fake_yf)

    provider = YFinanceProvider()
    skel = provider.fetch_financials("NVDA").to_dict()
    assert skel["_price"] == 140.5
    assert skel["debt"] == 10000.0
    assert skel["_provenance"]["_price"]["reliability_tier"] == "T3"
    assert skel["_provenance"]["base_revenue"]["reliability_tier"] == "T3"
    assert skel["_provenance"]["debt"]["reliability_tier"] == "T3"
    assert skel["_provenance"]["shares_outstanding"]["as_of"] is None
    assert skel["_provenance"]["shares_outstanding"]["freshness_status"] == "stale"

    cons = fetch_consensus("NVDA")
    assert cons.has_data
    assert cons.reliability_tier == "T3"
    assert cons.evidence_label == "provider_consensus"
    assert cons.revenue_periods == ("0y", "+1y")
    assert cons.revenue_estimates == (195000.0, 240000.0)
    assert cons.eps_periods == ("0y", "+1y")
    assert cons.eps_estimates == (3.1, 4.2)


# ---------------------------------------------------------------------------
# 4. CN / HK AKShare Adapter & Currency Separation
# ---------------------------------------------------------------------------


def test_parse_cn_hk_ticker_variants():
    assert parse_cn_hk_ticker("601899.SS")["sina_symbol"] == "sh601899"
    assert parse_cn_hk_ticker("601899")["canonical"] == "601899.SS"
    assert parse_cn_hk_ticker("000001.SZ")["sina_symbol"] == "sz000001"
    assert parse_cn_hk_ticker("000001")["canonical"] == "000001.SZ"
    assert parse_cn_hk_ticker("430047.BJ")["exchange"] == "BSE"
    assert parse_cn_hk_ticker("0700.HK")["code"] == "00700"
    assert parse_cn_hk_ticker("700.HK")["trading_currency"] == "HKD"
    assert parse_cn_hk_ticker("NVDA") is None


def test_hk_currency_separation_cny_reporting_vs_hkd_trading(monkeypatch):
    import pandas as pd

    hk_is = pd.DataFrame([
        {"报告期": "2023-12-31", "股票简称": "腾讯控股", "项目名称": "营运收入", "金额": 609_015_000_000.0},
        {"报告期": "2023-12-31", "股票简称": "腾讯控股", "项目名称": "经营溢利", "金额": 160_000_000_000.0},
        {"报告期": "2024-12-31", "股票简称": "腾讯控股", "项目名称": "营运收入", "金额": 660_257_000_000.0},
        {"报告期": "2024-12-31", "股票简称": "腾讯控股", "项目名称": "经营溢利", "金额": 208_000_000_000.0},
        {"报告期": "2025-12-31", "股票简称": "腾讯控股", "项目名称": "营运收入", "金额": 751_766_000_000.0},
        {"报告期": "2025-12-31", "股票简称": "腾讯控股", "项目名称": "经营溢利", "金额": 240_000_000_000.0},
    ])
    hk_bs = pd.DataFrame([
        {"报告期": "2025-12-31", "项目名称": "现金及现金等价物", "金额": 170_000_000_000.0},
        {"报告期": "2025-12-31", "项目名称": "长期贷款", "金额": 150_000_000_000.0},
        {"报告期": "2025-12-31", "项目名称": "短期贷款", "金额": 30_000_000_000.0},
        {"报告期": "2025-12-31", "项目名称": "股东权益", "金额": 1_000_000_000_000.0},
    ])
    hk_cf = pd.DataFrame([
        {"报告期": "2025-12-31", "项目名称": "经营业务现金净额", "金额": 260_000_000_000.0},
        {"报告期": "2025-12-31", "项目名称": "购建固定资产", "金额": 50_000_000_000.0},
    ])
    hk_ind = pd.DataFrame([
        {
            "REPORT_DATE": "2025-12-31 00:00:00",
            "SECURITY_NAME_ABBR": "腾讯控股",
            "CURRENCY": "人民币",
            "OPERATE_INCOME": 751_766_000_000.0,
            "PER_OI": 82.4283,
            "ROE_AVG": 21.13,
        }
    ])
    hk_px = pd.DataFrame([{"date": "2026-11-25", "close": 412.6}])

    fake_ak = types.SimpleNamespace(
        stock_financial_hk_analysis_indicator_em=lambda symbol, indicator="年度": hk_ind,
        stock_financial_hk_report_em=lambda symbol, indicator="利润表", period="年度": (
            hk_is if indicator == "利润表" else hk_bs if indicator == "资产负债表" else hk_cf
        ),
        stock_hk_security_profile_em=lambda symbol: pd.DataFrame([{"已发行股本": 9_120_000_000.0}]),
        stock_hk_hist_sina=lambda symbol, period="daily", adjust="": hk_px,
    )
    monkeypatch.setitem(sys.modules, "akshare", fake_ak)

    skel = CnHkProvider().fetch_financials("0700.HK").to_dict()
    assert skel["company"] == "腾讯控股"
    assert skel["_issuer_identity"]["reporting_currency"] == "CNY"
    assert skel["_issuer_identity"]["trading_currency"] == "HKD"
    assert skel["_market_snapshot"]["trading_currency"] == "HKD"
    assert skel["_market_snapshot"]["reporting_currency"] == "CNY"
    assert skel["_price"] == 412.6
    assert skel["base_revenue"] == 751766.0
    assert skel["debt"] == 180000.0
    assert len(skel["_history"]["annual"]) == 3
    assert any("Currency separation" in w for w in skel["_bridge_warnings"])


def test_cn_ashare_extraction_and_offline_degradation(monkeypatch):
    import pandas as pd

    sina_is = pd.DataFrame([
        {"报告日": "20231231", "营业总收入": 293_403_000_000.0, "营业利润": 31_000_000_000.0, "研发费用": 1_500_000_000.0},
        {"报告日": "20241231", "营业总收入": 303_640_000_000.0, "营业利润": 46_000_000_000.0, "研发费用": 1_700_000_000.0},
        {"报告日": "20251231", "营业总收入": 320_000_000_000.0, "营业利润": 52_000_000_000.0, "研发费用": 1_900_000_000.0},
    ])
    sina_bs = pd.DataFrame([
        {"报告日": "20251231", "货币资金": 28_000_000_000.0, "短期借款": 15_000_000_000.0, "长期借款": 60_000_000_000.0, "租赁负债": 1_000_000_000.0, "实收资本(或股本)": 26_577_000_000.0},
    ])
    sina_cf = pd.DataFrame([
        {"报告日": "20251231", "经营活动产生的现金流量净额": 48_000_000_000.0, "购建固定资产、无形资产和其他长期资产所支付的现金": 22_000_000_000.0},
    ])
    tx_px = pd.DataFrame([{"date": "2026-11-26", "close": 23.75}])

    fake_ak = types.SimpleNamespace(
        stock_financial_report_sina=lambda symbol, indicator: (
            sina_is if indicator == "利润表" else sina_bs if indicator == "资产负债表" else sina_cf
        ),
        stock_individual_info_em=lambda symbol: pd.DataFrame([{"item": "股票简称", "value": "紫金矿业"}, {"item": "总股本", "value": 26_577_573_940.0}]),
        stock_zh_a_hist_tx=lambda symbol, start_date, end_date: tx_px,
    )
    monkeypatch.setitem(sys.modules, "akshare", fake_ak)

    skel = CnHkProvider().fetch_financials("601899.SS").to_dict()
    assert skel["company"] == "紫金矿业"
    assert skel["_issuer_identity"]["reporting_currency"] == "CNY"
    assert skel["_issuer_identity"]["trading_currency"] == "CNY"
    assert skel["base_revenue"] == 320000.0
    assert skel["debt"] == 76000.0
    assert skel["_price"] == 23.75
    assert skel["revenue_growth"] == TODO
    assert len(skel["_history"]["annual"]) == 3

    # Graceful offline degradation
    def failing_endpoint(*args, **kwargs):
        raise ConnectionError("Network is unreachable")

    offline_ak = types.SimpleNamespace(
        stock_financial_report_sina=failing_endpoint,
        stock_individual_info_em=failing_endpoint,
        stock_zh_a_hist_tx=failing_endpoint,
    )
    monkeypatch.setitem(sys.modules, "akshare", offline_ak)
    off_skel = CnHkProvider().fetch_financials("601899.SS").to_dict()
    assert off_skel["_fetch"]["status"] == "offline"
    assert off_skel["_fetch"]["provider_attempts"][0]["status"] == "offline"
    assert off_skel["revenue_growth"] == TODO
    assert off_skel["_issuer_identity"]["reporting_currency"] == "CNY"
    assert off_skel["_issuer_identity"]["trading_currency"] == "CNY"


# ---------------------------------------------------------------------------
# 5. Damodaran HTML Parsing, Non-Aaa Spread, TTL Cache, Stale Fallback
# ---------------------------------------------------------------------------


_IMPLIED_ERP_HTML = """
<html><body>
<table>
  <tr><th>Date</th><th>Metric</th><th>Value</th></tr>
  <tr><td>Nov 2026</td><td>Implied Premium (FCFE)</td><td>4.45%</td></tr>
  <tr><td>2026</td><td>Historical ERP (Geometric 1928-2025)</td><td>5.12%</td></tr>
</table>
</body></html>
"""

_CTRYPREM_HTML = """
<html><body>
<p>Updated July 2026</p>
<table>
  <tr><th>Country</th><th>Moody's rating</th><th>Adj. Default Spread</th><th>Equity Risk Premium</th><th>Country Risk Premium</th></tr>
  <tr><td>United States</td><td>Aaa</td><td>0.00%</td><td>4.45%</td><td>0.00%</td></tr>
  <tr><td>China</td><td>A1</td><td>0.69%</td><td>5.38%</td><td>0.93%</td></tr>
  <tr><td>Brazil</td><td>Ba1</td><td>2.42%</td><td>7.71%</td><td>3.26%</td></tr>
</table>
</body></html>
"""

_BETAS_HTML = """
<html><body>
<p>Data as of January 2026</p>
<table>
  <tr><th>Industry Name</th><th>Number of firms</th><th>Beta</th><th>D/E Ratio</th><th>Unlevered beta</th></tr>
  <tr><td>Semiconductor</td><td>72</td><td>1.58</td><td>6.20%</td><td>1.51</td></tr>
  <tr><td>Total Market</td><td>6200</td><td>1.00</td><td>24.5%</td><td>0.84</td></tr>
</table>
</body></html>
"""

_WACC_HTML = """
<html><body>
<p>Data as of January 2026</p>
<table>
  <tr><th>Industry Name</th><th>Number of firms</th><th>Cost of Equity</th><th>Cost of Capital</th></tr>
  <tr><td>Semiconductor</td><td>72</td><td>11.48%</td><td>11.05%</td></tr>
</table>
</body></html>
"""

_RATINGS_HTML = """
<html><body>
<table>
  <tr><th>Rating is</th><th>Spread is</th></tr>
  <tr><td>Aaa</td><td>0.00%</td></tr>
  <tr><td>A1</td><td>0.69%</td></tr>
</table>
</body></html>
"""

_FRED_CSV = "observation_date,DGS10\n2026-11-24,4.21\n2026-11-25,.\n2026-11-26,4.25\n"


def test_damodaran_html_parsing_non_aaa_adjustment_and_cache(tmp_path, monkeypatch):
    calls: list[str] = []

    def fake_get(url: str, timeout: int = 20) -> str:
        calls.append(url)
        if "DGS10" in url:
            return _FRED_CSV
        if "impliedERP.html" in url:
            return _IMPLIED_ERP_HTML
        if "ctryprem.html" in url:
            return _CTRYPREM_HTML
        if "Betas.html" in url:
            return _BETAS_HTML
        if "wacc.html" in url:
            return _WACC_HTML
        if "ratings.html" in url:
            return _RATINGS_HTML
        raise AssertionError(f"unexpected URL {url}")

    monkeypatch.setattr(damodaran_mod, "_http_get_text", fake_get)

    us_snap = fetch_damodaran_snapshot(cache_dir=tmp_path, domicile="United States")
    assert us_snap["_stale"] is False
    assert us_snap["riskfree_rate"]["us_10y_yield"] == 0.0425
    assert us_snap["riskfree_rate"]["rate"] == 0.0425
    assert us_snap["riskfree_rate"]["sovereign_default_spread"] == 0.0
    assert us_snap["riskfree_rate"]["non_aaa_adjustment_applied"] is False
    assert us_snap["equity_risk_premium"]["implied_erp"] == 0.0445
    assert len(us_snap["country_risk_premiums"]["countries"]) == 3
    assert us_snap["industry_betas"]["industries"][0]["unlevered_beta"] == 1.51
    assert us_snap["industry_cost_of_capital"]["industries"][0]["cost_of_capital"] == 0.1105
    assert len(calls) == 6

    # Cached hit for non-Aaa domicile (China A1 +0.69% spread) -> zero HTTP calls!
    cn_snap = fetch_damodaran_snapshot(cache_dir=tmp_path, domicile="China")
    assert len(calls) == 6
    assert cn_snap["_cache_status"]["riskfree"] == "cached"
    assert cn_snap["riskfree_rate"]["sovereign_moodys_rating"] == "A1"
    assert cn_snap["riskfree_rate"]["sovereign_default_spread"] == 0.0069
    assert cn_snap["riskfree_rate"]["non_aaa_adjustment_applied"] is True
    assert cn_snap["riskfree_rate"]["rate"] == pytest.approx(0.0425 + 0.0069, abs=1e-6)

    # Expire riskfree cache and simulate offline -> stale fallback with _stale=True
    rf_cache = tmp_path / "riskfree.json"
    env = json.loads(rf_cache.read_text(encoding="utf-8"))
    env["cached_at"] = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
    rf_cache.write_text(json.dumps(env), encoding="utf-8")

    monkeypatch.setattr(
        damodaran_mod,
        "_http_get_text",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(urllib.error.URLError("offline")),
    )
    stale_snap = fetch_damodaran_snapshot(cache_dir=tmp_path, domicile="China")
    assert stale_snap["_stale"] is True
    assert stale_snap["riskfree_rate"]["_stale"] is True
    assert stale_snap["_cache_status"]["riskfree"] == "stale_fallback"
    assert stale_snap["riskfree_rate"]["rate"] == pytest.approx(0.0425 + 0.0069, abs=1e-6)


# ---------------------------------------------------------------------------
# 6. Registry Routing & Plugin Discovery
# ---------------------------------------------------------------------------


def test_registry_routing_and_entry_point_plugin(monkeypatch):
    assert resolve_provider_order("NVDA") == ["edgar", "yfinance"]
    assert resolve_provider_order("0700.HK") == ["cn_hk", "yfinance"]
    assert resolve_provider_order("601899.SS") == ["cn_hk", "yfinance"]
    assert resolve_provider_order("000001") == ["cn_hk", "yfinance"]

    offline_res = fetch_company_data("NVDA", provider="offline")
    assert offline_res["_fetch"]["status"] == "offline"
    assert offline_res["revenue_growth"] == TODO

    class MockWindProvider(MarketDataProvider):
        name = "wind"
        reliability_tier = "T2"

        def supports(self, ticker: str) -> bool:
            return ticker.endswith(".SS")

        def fetch_financials(self, ticker: str, *, financials_mode: bool = False) -> FinancialSkeleton:
            s = FinancialSkeleton(
                ticker=ticker,
                company="Zijin Mining (Wind)",
                reporting_currency="CNY",
                trading_currency="CNY",
                attempts=[FetchAttempt(provider="wind", status="available", message="wind ok", reliability_tier="T2")],
                status="partial",
            )
            s.data["base_revenue"] = 320000.0
            return s

        def fetch_consensus(self, ticker: str) -> ConsensusData | None:
            return ConsensusData(
                ticker=ticker,
                fetch_date="2026-11-26",
                revenue_estimates=(350000.0, 380000.0),
                eps_estimates=(1.2, 1.4),
                source="wind",
                reliability_tier="T2",
            )

    class FakeEP:
        name = "wind"

        def load(self):
            return MockWindProvider

    with patch.object(registry_mod.metadata, "entry_points", return_value=[FakeEP()]):
        monkeypatch.setenv("AC_PROVIDER", "wind")
        res = fetch_company_data("601899.SS")
        assert res["company"] == "Zijin Mining (Wind)"
        assert res["base_revenue"] == 320000.0
        assert res["_fetch"]["providers_used"] == ["wind"]
        assert res["_consensus"]["source"] == "wind"
        assert res["_consensus"]["revenue_estimates"] == [350000.0, 380000.0]
