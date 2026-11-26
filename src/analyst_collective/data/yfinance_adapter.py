"""Yahoo Finance supplemental financials and analyst consensus adapter (T3)."""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import TYPE_CHECKING, Any

from .provider import (
    ConsensusData,
    FetchAttempt,
    FinancialSkeleton,
    MarketDataProvider,
    fcff_skeleton_template,
    financial_skeleton_template,
    millions,
    stamp_provenance,
    utc_now_iso,
)

if TYPE_CHECKING:
    from analyst_collective.engine.inputs import ValuationInputs


@dataclass(frozen=True)
class DeviationAnalysis:
    """Comparison between consensus-implied drivers and intrinsic assumptions."""

    growth_deviation_pct: float
    margin_deviation_pct: float
    revenue_deviation_pct: float
    summary: str
    flags: tuple[str, ...] = ()


def _unix_iso(value: Any, *, date_only: bool = False) -> str | None:
    if value in (None, ""):
        return None
    try:
        moment = datetime.fromtimestamp(float(value), tz=timezone.utc)
    except (TypeError, ValueError, OSError, OverflowError):
        return None
    return moment.date().isoformat() if date_only else moment.isoformat()


def _period_kind(label: Any) -> str:
    normalized = str(label or "").strip().lower()
    if re.search(r"(?:^|[^a-z])(?:fy|[+-]?\d*y|20\d{2}|year|annual)", normalized):
        return "annual"
    if re.search(r"(?:^|[^a-z])(?:fq|[+-]?\d*q|quarter)", normalized):
        return "quarterly"
    return "unknown"


def _period_order(label: Any) -> int | None:
    normalized = str(label or "").strip().lower().replace(" ", "")
    if normalized in {"current", "currentyear", "thisyear", "fy0"}:
        return 0
    if normalized in {"next", "nextyear", "fy1"}:
        return 1
    relative = re.fullmatch(r"(?:fy)?([+-]?\d+)y?", normalized)
    if relative:
        return int(relative.group(1))
    fiscal_year = re.fullmatch(r"fy(\d{4})", normalized)
    if fiscal_year:
        return int(fiscal_year.group(1))
    calendar_year = re.fullmatch(r"(20\d{2})", normalized)
    if calendar_year:
        return int(calendar_year.group(1))
    return None


def _select_annual(records: list[tuple[str, float]]) -> list[tuple[str, float]]:
    annual = [record for record in records if _period_kind(record[0]) == "annual"]
    if annual:
        ordered = sorted(
            enumerate(annual),
            key=lambda pair: (
                _period_order(pair[1][0]) is None,
                _period_order(pair[1][0]) if _period_order(pair[1][0]) is not None else 0,
                pair[0],
            ),
        )
        nonhistorical = [
            record
            for _, record in ordered
            if _period_order(record[0]) is None or _period_order(record[0]) >= 0
        ]
        return nonhistorical[:2]
    if any(_period_kind(label) == "quarterly" for label, _ in records):
        return []
    return records[:2]


def _extract_revenue_estimates(
    t: Any,
    info: dict[str, Any],
    with_periods: bool = False,
    diagnostics: list[str] | None = None,
):
    """Return [fy0_rev_m, fy1_rev_m, ...] in reporting-currency millions, or empty list."""
    records: list[tuple[str, float]] = []
    try:
        raw = t.revenue_estimates
        if raw is not None:
            if hasattr(raw, "iterrows"):
                for label, row in raw.iterrows():
                    avg = row.get("avg")
                    if avg is not None and float(avg) > 0:
                        records.append((str(label), round(float(avg) / 1e6, 1)))
            elif isinstance(raw, dict):
                for key, val in raw.items():
                    if isinstance(val, (int, float)) and float(val) > 0:
                        records.append((str(key), round(float(val) / 1e6, 1)))
            elif isinstance(raw, (list, tuple)):
                for item in raw:
                    if isinstance(item, dict) and item.get("avg"):
                        label = item.get("period") or item.get("year") or "unknown"
                        records.append((str(label), round(float(item["avg"]) / 1e6, 1)))
            selected = _select_annual(records)
            if selected:
                values = [value for _, value in selected]
                periods = [label for label, _ in selected]
                return (values, periods) if with_periods else values
    except Exception as exc:
        if diagnostics is not None:
            diagnostics.append(f"revenue_estimates extraction failed: {exc}")
    return ([], []) if with_periods else []


def _extract_eps_estimates(
    t: Any,
    info: dict[str, Any],
    with_periods: bool = False,
    diagnostics: list[str] | None = None,
):
    """Return [fy0_eps, fy1_eps, ...] in reporting currency per share, or empty list."""
    records: list[tuple[str, float]] = []
    try:
        raw = t.earnings_estimates
        if raw is not None:
            if hasattr(raw, "iterrows"):
                for label, row in raw.iterrows():
                    avg = row.get("avg")
                    if avg is not None and float(avg) != 0:
                        records.append((str(label), round(float(avg), 2)))
            elif isinstance(raw, dict):
                for key, val in raw.items():
                    if isinstance(val, (int, float)):
                        records.append((str(key), round(float(val), 2)))
            elif isinstance(raw, (list, tuple)):
                for item in raw:
                    if isinstance(item, dict) and item.get("avg") is not None:
                        label = item.get("period") or item.get("year") or "unknown"
                        records.append((str(label), round(float(item["avg"]), 2)))
            selected = _select_annual(records)
            if selected:
                values = [value for _, value in selected]
                periods = [label for label, _ in selected]
                return (values, periods) if with_periods else values
    except Exception as exc:
        if diagnostics is not None:
            diagnostics.append(f"earnings_estimates extraction failed: {exc}")

    fwd = info.get("forwardEps")
    if fwd is not None and float(fwd) != 0:
        values = [round(float(fwd), 2)]
        return (values, ["forward"]) if with_periods else values
    return ([], []) if with_periods else []


def _extract_ebitda_estimates(t: Any, info: dict[str, Any]) -> list[float]:
    estimates: list[float] = []
    ebitda = info.get("ebitda")
    if ebitda is not None and float(ebitda) > 0:
        estimates.append(round(float(ebitda) / 1e6, 1))
    return estimates


def _extract_yf_history(t: Any, currency: str | None) -> dict[str, Any]:
    """Best-effort annual history extraction from yfinance DataFrames (T3)."""
    try:
        fin = getattr(t, "financials", None)
        bs = getattr(t, "balance_sheet", None)
        cf = getattr(t, "cashflow", None)
    except Exception:
        return {}
    if fin is None or not hasattr(fin, "columns"):
        return {}

    def _pick(df: Any, col: Any, names: tuple[str, ...]) -> float | None:
        if df is None or not hasattr(df, "index") or col not in df.columns:
            return None
        for name in names:
            if name in df.index:
                val = df.loc[name, col]
                m = millions(val)
                if m is not None:
                    return m
        return None

    rows: list[dict[str, Any]] = []
    cols = sorted(list(fin.columns))[-5:]
    for col in cols:
        end_str = str(col)[:10]
        rows.append({
            "fiscal_year": int(end_str[:4]) if end_str[:4].isdigit() else None,
            "end_date": end_str,
            "revenue": _pick(fin, col, ("Total Revenue", "Operating Revenue")),
            "operating_income": _pick(fin, col, ("Operating Income", "EBIT")),
            "rd_expense": _pick(fin, col, ("Research And Development",)),
            "net_income": _pick(fin, col, ("Net Income",)),
            "cash_and_equivalents": _pick(bs, col, ("Cash And Cash Equivalents",)),
            "long_term_debt": _pick(bs, col, ("Long Term Debt",)),
            "stockholders_equity": _pick(bs, col, ("Stockholders Equity", "Common Stock Equity")),
            "operating_cash_flow": _pick(cf, col, ("Operating Cash Flow",)),
            "capex": _pick(cf, col, ("Capital Expenditure",)),
        })
    if not rows:
        return {}
    return {
        "currency": currency,
        "unit": f"{currency or 'reporting-currency'} millions",
        "reliability_tier": "T3",
        "source": "Yahoo Finance annual statements",
        "annual": rows,
    }


def try_yfinance(
    ticker: str,
    skel: dict[str, Any],
    financials_mode: bool = False,
) -> tuple[bool, str]:
    """Supplement missing fields and price snapshot in ``skel`` from yfinance (always T3)."""
    try:
        import yfinance as yf
    except Exception:
        return False, "yfinance not installed"

    try:
        t = yf.Ticker(ticker)
        info = t.info or {}
        if not info:
            return False, "yfinance empty response"

        reporting_ccy = info.get("financialCurrency") or info.get("currency")
        trading_ccy = info.get("currency")

        identity = skel.setdefault("_issuer_identity", {})
        identity["ticker"] = ticker.upper()
        identity["exchange"] = info.get("exchange") or identity.get("exchange")
        identity["security_type"] = info.get("quoteType") or identity.get("security_type")
        if reporting_ccy and not identity.get("reporting_currency"):
            identity["reporting_currency"] = reporting_ccy
        if trading_ccy and not identity.get("trading_currency"):
            identity["trading_currency"] = trading_ccy

        if not skel.get("company"):
            skel["company"] = info.get("longName") or info.get("shortName") or ticker

        price_time = info.get("regularMarketTime")
        price_as_of = _unix_iso(price_time)
        statement_as_of = _unix_iso(
            info.get("mostRecentQuarter") or info.get("lastFiscalYearEnd"),
            date_only=True,
        )

        if skel.get("shares_outstanding") is None:
            shares_m = millions(info.get("sharesOutstanding"))
            if shares_m is not None:
                skel["shares_outstanding"] = shares_m
                skel["_shares_source"] = "yfinance info.sharesOutstanding"
                stamp_provenance(
                    skel,
                    "shares_outstanding",
                    source_type="market_data_aggregator",
                    tier="T3",
                    locator="yfinance:info.sharesOutstanding",
                    as_of=None,
                    period="provider snapshot",
                    unit="million shares",
                    evidence_label="provider_snapshot",
                    publisher="Yahoo Finance",
                )

        if skel.get("_price") is None:
            price = info.get("currentPrice") or info.get("regularMarketPrice") or info.get("previousClose")
            skel["_price"] = price
            snapshot = skel.setdefault("_market_snapshot", {})
            snapshot.update({
                "price": price,
                "price_as_of": price_as_of,
                "currency": trading_ccy,
                "trading_currency": trading_ccy,
                "reporting_currency": identity.get("reporting_currency") or reporting_ccy,
                "source": "yfinance:info.currentPrice|previousClose",
            })
            if price is not None:
                stamp_provenance(
                    skel,
                    "_price",
                    source_type="market_data_aggregator",
                    tier="T3",
                    locator="yfinance:info.currentPrice|previousClose",
                    as_of=price_as_of,
                    unit=trading_ccy,
                    evidence_label="provider_snapshot",
                    publisher="Yahoo Finance",
                )

        unit_label = f"{reporting_ccy} millions" if reporting_ccy else "reporting-currency millions"
        if financials_mode:
            bv = info.get("bookValue")
            if skel.get("book_value_equity") is None and bv and skel.get("shares_outstanding"):
                skel["book_value_equity"] = round(float(bv) * float(skel["shares_outstanding"]), 1)
                skel["_book_value_source"] = "yfinance bookValue x shares (CONFIRM: tangible?)"
                stamp_provenance(
                    skel,
                    "book_value_equity",
                    source_type="market_data_aggregator",
                    tier="T3",
                    locator="yfinance:info.bookValue*sharesOutstanding",
                    as_of=statement_as_of,
                    period="latest provider balance sheet",
                    unit=unit_label,
                    evidence_label="derived_calculation",
                    publisher="Yahoo Finance",
                )
            roe = info.get("returnOnEquity")
            if skel.get("base_roe") is None and roe is not None:
                skel["base_roe"] = round(float(roe), 4)
                skel["_base_roe_source"] = "yfinance returnOnEquity (CONFIRM: normalize through-cycle)"
                stamp_provenance(
                    skel,
                    "base_roe",
                    source_type="market_data_aggregator",
                    tier="T3",
                    locator="yfinance:info.returnOnEquity",
                    as_of=statement_as_of,
                    period="TTM/provider snapshot",
                    unit="decimal",
                    evidence_label="provider_snapshot",
                    publisher="Yahoo Finance",
                )
        else:
            rev = info.get("totalRevenue")
            if skel.get("base_revenue") is None and rev is not None:
                skel["base_revenue"] = millions(rev)
                skel["_base_revenue_source"] = "yfinance info.totalRevenue"
                stamp_provenance(
                    skel,
                    "base_revenue",
                    source_type="market_data_aggregator",
                    tier="T3",
                    locator="yfinance:info.totalRevenue",
                    as_of=statement_as_of,
                    period="TTM",
                    unit=unit_label,
                    evidence_label="provider_snapshot",
                    publisher="Yahoo Finance",
                )
            if skel.get("cash") is None and info.get("totalCash") is not None:
                skel["cash"] = millions(info.get("totalCash"))
                skel["_cash_source"] = "yfinance info.totalCash"
                stamp_provenance(
                    skel,
                    "cash",
                    source_type="market_data_aggregator",
                    tier="T3",
                    locator="yfinance:info.totalCash",
                    as_of=statement_as_of,
                    period="latest provider balance sheet",
                    unit=unit_label,
                    evidence_label="provider_snapshot",
                    publisher="Yahoo Finance",
                )
            if skel.get("debt") is None and info.get("totalDebt") is not None:
                skel["debt"] = millions(info.get("totalDebt"))
                skel["_debt_source"] = "yfinance info.totalDebt"
                stamp_provenance(
                    skel,
                    "debt",
                    source_type="market_data_aggregator",
                    tier="T3",
                    locator="yfinance:info.totalDebt",
                    as_of=statement_as_of,
                    period="latest provider balance sheet",
                    unit=unit_label,
                    evidence_label="provider_snapshot",
                    publisher="Yahoo Finance",
                )
            op_margin = info.get("operatingMargins")
            if skel.get("base_operating_margin") is None and op_margin is not None:
                skel["base_operating_margin"] = round(float(op_margin), 4)
                skel["_base_margin_source"] = "yfinance operatingMargins (CONFIRM: R&D-adjust)"
                stamp_provenance(
                    skel,
                    "base_operating_margin",
                    source_type="market_data_aggregator",
                    tier="T3",
                    locator="yfinance:info.operatingMargins",
                    as_of=statement_as_of,
                    period="TTM/provider snapshot",
                    unit="decimal",
                    evidence_label="provider_snapshot",
                    publisher="Yahoo Finance",
                )

        if not (skel.get("_history") or {}).get("annual"):
            hist = _extract_yf_history(t, reporting_ccy)
            if hist.get("annual"):
                skel["_history"] = hist

        return True, "yfinance"
    except Exception as exc:
        return False, f"yfinance error: {exc}"


def fetch_consensus(ticker: str) -> ConsensusData:
    """Fetch analyst consensus estimates for ``ticker`` via yfinance (tagged T3)."""
    today = date.today().isoformat()
    now_iso = utc_now_iso()
    norm_ticker = ticker.strip().upper()

    try:
        import yfinance as yf
    except ImportError:
        return ConsensusData(
            ticker=norm_ticker,
            fetch_date=today,
            revenue_estimates=(),
            eps_estimates=(),
            source="yfinance (not installed)",
            status="unavailable",
            reliability_tier="T3",
            evidence_label="provider_consensus",
            as_of=None,
            retrieved_at=now_iso,
            locator="yfinance:estimates",
            freshness_status="stale",
        )

    try:
        t = yf.Ticker(norm_ticker)
        info = t.info or {}
        diagnostics: list[str] = []

        rev, rev_periods = _extract_revenue_estimates(
            t, info, with_periods=True, diagnostics=diagnostics
        )
        eps, eps_periods = _extract_eps_estimates(
            t, info, with_periods=True, diagnostics=diagnostics
        )
        ebitda = _extract_ebitda_estimates(t, info)

        target_price: float | None = None
        tp_raw = info.get("targetMeanPrice")
        if tp_raw is not None:
            target_price = float(tp_raw)
        else:
            try:
                apt = t.analyst_price_targets
                if apt is not None:
                    target_price = float(apt.get("mean") or apt.get("current") or 0) or None
            except Exception as exc:
                diagnostics.append(f"analyst_price_targets extraction failed: {exc}")

        num_analysts = int(info.get("numberOfAnalystOpinions", 0) or 0)
        status = "available" if rev or eps else "empty"
        as_of_date = _unix_iso(info.get("regularMarketTime"), date_only=True) or today

        return ConsensusData(
            ticker=norm_ticker,
            fetch_date=today,
            revenue_estimates=tuple(rev),
            eps_estimates=tuple(eps),
            revenue_periods=tuple(rev_periods),
            eps_periods=tuple(eps_periods),
            ebitda_estimates=tuple(ebitda) if ebitda else None,
            target_price=target_price,
            num_analysts=num_analysts,
            source="yfinance",
            status=status,
            warnings=tuple(diagnostics),
            reliability_tier="T3",
            evidence_label="provider_consensus",
            as_of=as_of_date,
            retrieved_at=now_iso,
            locator=f"yfinance:Ticker({norm_ticker}).revenue_estimates|earnings_estimates",
            freshness_status="current" if status == "available" else "stale",
            reporting_currency=info.get("financialCurrency") or info.get("currency"),
            trading_currency=info.get("currency"),
        )
    except Exception as exc:
        return ConsensusData(
            ticker=norm_ticker,
            fetch_date=today,
            revenue_estimates=(),
            eps_estimates=(),
            source=f"yfinance (error: {exc})",
            status="error",
            warnings=(str(exc),),
            reliability_tier="T3",
            evidence_label="provider_consensus",
            as_of=None,
            retrieved_at=now_iso,
            locator=f"yfinance:Ticker({norm_ticker})",
            freshness_status="stale",
        )


def _back_out_consensus_margin(consensus: ConsensusData, our: ValuationInputs) -> float | None:
    if not consensus.eps_estimates or not consensus.revenue_estimates:
        return None
    shares = our.shares_outstanding
    consensus_eps = consensus.eps_estimates[0]
    consensus_rev = consensus.revenue_estimates[0]
    if shares <= 0 or consensus_rev <= 0 or our.tax_rate >= 1.0:
        return None
    net_income_m = consensus_eps * shares
    pre_tax_m = net_income_m / (1.0 - our.tax_rate)
    margin = pre_tax_m / consensus_rev
    if margin < -0.50 or margin > 0.95:
        return None
    return round(margin, 4)


def analyze_deviation(consensus: ConsensusData, our: ValuationInputs) -> DeviationAnalysis:
    """Compare consensus-implied growth and margin against intrinsic model assumptions."""
    flags: list[str] = []
    our_y1_growth = our.revenue_growth[0] if our.horizon >= 1 else 0.0

    consensus_growth = 0.0
    if len(consensus.revenue_estimates) >= 2:
        fy0, fy1 = consensus.revenue_estimates[0], consensus.revenue_estimates[1]
        if fy0 > 0:
            consensus_growth = fy1 / fy0 - 1.0

    growth_dev = (consensus_growth - our_y1_growth) * 100.0

    our_fy1_rev = our.revenue_path()[1] if our.horizon >= 1 else our.base_revenue
    revenue_dev = 0.0
    if consensus.revenue_estimates and our_fy1_rev > 0:
        revenue_dev = (consensus.revenue_estimates[0] - our_fy1_rev) / our_fy1_rev * 100.0

    consensus_margin = _back_out_consensus_margin(consensus, our)
    margin_dev = 0.0
    if consensus_margin is not None:
        margin_dev = (consensus_margin - our.target_operating_margin) * 100.0

    if abs(growth_dev) > 5.0:
        direction = "above" if growth_dev > 0 else "below"
        flags.append(f"consensus growth {abs(growth_dev):.1f}pp {direction} model")
    if abs(margin_dev) > 3.0:
        direction = "above" if margin_dev > 0 else "below"
        flags.append(f"consensus margin {abs(margin_dev):.1f}pp {direction} model target")
    if abs(revenue_dev) > 10.0:
        direction = "above" if revenue_dev > 0 else "below"
        flags.append(f"consensus revenue {abs(revenue_dev):.1f}% {direction} model fy1")

    parts: list[str] = []
    if not consensus.has_data:
        parts.append("no consensus data available")
    else:
        if growth_dev > 3.0:
            parts.append("market more optimistic on growth")
        elif growth_dev < -3.0:
            parts.append("market more cautious on growth")
        else:
            parts.append("growth broadly aligned")

        if margin_dev > 2.0:
            parts.append("market pricing in higher margins")
        elif margin_dev < -2.0:
            parts.append("market pricing in lower margins")
        else:
            parts.append("margins broadly aligned")

    return DeviationAnalysis(
        growth_deviation_pct=round(growth_dev, 1),
        margin_deviation_pct=round(margin_dev, 1),
        revenue_deviation_pct=round(revenue_dev, 1),
        summary="; ".join(parts) + ".",
        flags=tuple(flags),
    )


class YFinanceProvider(MarketDataProvider):
    """Yahoo Finance supplemental market & consensus provider (always T3)."""

    name = "yfinance"
    reliability_tier = "T3"

    def supports(self, ticker: str) -> bool:
        return bool(ticker and ticker.strip())

    def fetch_financials(
        self,
        ticker: str,
        *,
        financials_mode: bool = False,
    ) -> FinancialSkeleton:
        raw = financial_skeleton_template() if financials_mode else fcff_skeleton_template()
        raw.setdefault("_issuer_identity", {})["ticker"] = ticker.strip().upper()
        candidate = copy.deepcopy(raw)
        ok, message = try_yfinance(ticker, candidate, financials_mode=financials_mode)

        if ok:
            skel_dict = candidate
            attempt_status = "available"
        elif "empty" in message.lower():
            skel_dict = raw
            attempt_status = "empty"
        elif "not installed" in message.lower():
            skel_dict = raw
            attempt_status = "unavailable"
        else:
            skel_dict = raw
            attempt_status = "error"

        attempt = FetchAttempt(
            provider=self.name,
            status=attempt_status,
            message=message,
            reliability_tier=self.reliability_tier,
        )
        overall_status = "unavailable"
        if ok:
            required = (
                ("company", "shares_outstanding", "book_value_equity")
                if financials_mode
                else ("company", "shares_outstanding", "base_revenue", "cash", "debt")
            )
            values_complete = all(skel_dict.get(f) is not None for f in required)
            dated_fields = [f for f in required if f != "company"]
            prov_complete = all(
                skel_dict.get("_provenance", {}).get(f, {}).get("as_of")
                for f in dated_fields
            )
            overall_status = "available" if (values_complete and prov_complete) else "partial"

        skel_dict["_fetch"] = {
            "status": overall_status,
            "source_priority": [self.name],
            "providers_used": [self.name] if ok else [],
            "provider_attempts": [attempt.to_dict()],
            "retrieved_at": utc_now_iso(),
        }
        return FinancialSkeleton.from_dict(
            skel_dict,
            ticker=ticker,
            financials_mode=financials_mode,
            attempts=[attempt],
            status=overall_status,
        )

    def fetch_consensus(self, ticker: str) -> ConsensusData | None:
        return fetch_consensus(ticker)
