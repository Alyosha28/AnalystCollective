"""SEC EDGAR XBRL companyfacts adapter (T0 regulatory filing data)."""

from __future__ import annotations

import copy
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import date
from typing import Any

from .provider import (
    FetchAttempt,
    FinancialSkeleton,
    MarketDataProvider,
    ConsensusData,
    fcff_skeleton_template,
    financial_skeleton_template,
    millions,
    stamp_provenance,
    utc_now_iso,
)

EDGAR_TICKERS = "https://www.sec.gov/files/company_tickers.json"
EDGAR_FACTS = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"

_CN_HK_SUFFIX_RE = re.compile(r"\.(SS|SZ|BJ|HK)$", re.IGNORECASE)
_SIX_DIGIT_CN_RE = re.compile(r"^\d{6}$")


def edgar_headers() -> tuple[dict[str, str], bool]:
    """Return HTTP headers for SEC EDGAR and whether SEC_EDGAR_UA was explicitly configured."""
    ua_env = os.environ.get("SEC_EDGAR_UA", "").strip()
    if ua_env:
        return {"User-Agent": ua_env}, True
    return {
        "User-Agent": "equity-research-analyst educational-research; set SEC_EDGAR_UA with contact"
    }, False


def _is_full_year_fact(fact: dict[str, Any]) -> bool:
    """Return True if a duration fact spans ~1 fiscal year (or is an instant/undated fact)."""
    start = fact.get("start")
    end = fact.get("end")
    if not start or not end:
        return True
    try:
        span = (date.fromisoformat(str(end)[:10]) - date.fromisoformat(str(start)[:10])).days
    except ValueError:
        return True
    return span >= 270


def _edgar_cik(ticker: str) -> int | None:
    """Resolve a US equity ticker to its 10-digit SEC CIK integer."""
    headers, _ = edgar_headers()
    req = urllib.request.Request(EDGAR_TICKERS, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.load(resp)
    normalized = ticker.strip().upper()
    alt = normalized.replace(".", "-")
    for row in data.values():
        row_ticker = str(row.get("ticker", "")).upper()
        if row_ticker in {normalized, alt}:
            return int(row["cik_str"])
    return None


def _edgar_latest_fact(
    taxonomy_facts: dict[str, Any],
    keys: tuple[str, ...],
    *,
    annual_preferred: bool = True,
    preferred_unit: str = "USD",
) -> tuple[Any, dict[str, Any] | None]:
    """Return the latest value and filing metadata across matching XBRL concepts.

    Never reinterprets non-matching currency/unit facts as ``preferred_unit``.
    """
    candidates: list[dict[str, Any]] = []
    for concept in keys:
        node = taxonomy_facts.get(concept)
        if not node:
            continue
        units = node.get("units", {}).get(preferred_unit, [])
        if not units:
            continue
        if annual_preferred:
            annual = [
                u for u in units
                if u.get("form") in ("10-K", "20-F")
                and u.get("fp") == "FY"
                and _is_full_year_fact(u)
            ]
            pool = annual or [u for u in units if u.get("form") in ("10-K", "20-F") and u.get("fp") == "FY"] or units
        else:
            pool = units
        for item in pool:
            fact = dict(item)
            fact["concept"] = concept
            fact["xbrl_unit"] = preferred_unit
            candidates.append(fact)
    if not candidates:
        return None, None
    fact = max(candidates, key=lambda u: (u.get("end", ""), u.get("filed", "")))
    return fact.get("val"), fact


def _edgar_annual_series(
    taxonomy_facts: dict[str, Any],
    keys: tuple[str, ...],
    *,
    preferred_unit: str = "USD",
    max_years: int = 5,
    instant: bool = False,
) -> dict[str, dict[str, Any]]:
    """Return mapping of ``end_date -> latest FY fact`` across up to ``max_years`` fiscal years."""
    by_end: dict[str, dict[str, Any]] = {}
    for priority, concept in enumerate(keys):
        node = taxonomy_facts.get(concept)
        if not node:
            continue
        units = node.get("units", {}).get(preferred_unit, [])
        if not units:
            continue
        for item in units:
            if item.get("form") not in ("10-K", "20-F"):
                continue
            if item.get("fp") != "FY":
                continue
            if not instant and not _is_full_year_fact(item):
                continue
            end_date = str(item.get("end", ""))
            if not end_date:
                continue
            candidate = dict(item)
            candidate["concept"] = concept
            candidate["xbrl_unit"] = preferred_unit
            candidate["_priority"] = priority
            existing = by_end.get(end_date)
            if existing is None:
                by_end[end_date] = candidate
            else:
                new_key = (candidate.get("filed", ""), -priority)
                old_key = (existing.get("filed", ""), -existing.get("_priority", 999))
                if new_key > old_key:
                    by_end[end_date] = candidate
    sorted_ends = sorted(by_end.keys())[-max_years:]
    return {end_d: by_end[end_d] for end_d in sorted_ends}


def _stamp_edgar(skel: dict[str, Any], field_name: str, fact: dict[str, Any] | None, unit: str) -> None:
    """Stamp an SEC EDGAR XBRL fact as T0 regulatory filing reported evidence."""
    fact = fact or {}
    xbrl_unit = fact.get("xbrl_unit")
    if unit == "USD millions" and xbrl_unit != "USD":
        raise ValueError(f"cannot stamp {xbrl_unit!r} fact as USD")
    if unit == "million shares" and xbrl_unit != "shares":
        raise ValueError(f"cannot stamp {xbrl_unit!r} fact as shares")
    locator = "SEC EDGAR companyfacts"
    if fact.get("accn"):
        locator += f" accession {fact['accn']}"
    if fact.get("concept"):
        locator += f" ({fact['concept']})"
    stamp_provenance(
        skel,
        field_name,
        source_type="regulatory_filing",
        tier="T0",
        locator=locator,
        as_of=fact.get("end"),
        period=fact.get("fp") or fact.get("form"),
        unit=unit,
        evidence_label="reported",
        publisher="U.S. Securities and Exchange Commission",
    )


def _extract_lease_liabilities(
    us_gaap: dict[str, Any],
) -> tuple[float | None, dict[str, Any] | None, str]:
    """Extract total lease liabilities (operating + finance) when reported in XBRL."""
    op_total, op_fact = _edgar_latest_fact(
        us_gaap, ("OperatingLeaseLiability",), annual_preferred=False
    )
    if op_total is None:
        op_cur, op_cur_fact = _edgar_latest_fact(
            us_gaap, ("OperatingLeaseLiabilityCurrent",), annual_preferred=False
        )
        op_noncur, op_noncur_fact = _edgar_latest_fact(
            us_gaap, ("OperatingLeaseLiabilityNoncurrent",), annual_preferred=False
        )
        if (
            op_cur is not None
            and op_noncur is not None
            and op_cur_fact
            and op_noncur_fact
            and op_cur_fact.get("end") == op_noncur_fact.get("end")
        ):
            op_total = float(op_cur) + float(op_noncur)
            op_fact = dict(op_noncur_fact)
            op_fact["concept"] = "OperatingLeaseLiabilityCurrent+Noncurrent"

    fin_total, fin_fact = _edgar_latest_fact(
        us_gaap, ("FinanceLeaseLiability",), annual_preferred=False
    )
    if fin_total is None:
        fin_cur, fin_cur_fact = _edgar_latest_fact(
            us_gaap, ("FinanceLeaseLiabilityCurrent",), annual_preferred=False
        )
        fin_noncur, fin_noncur_fact = _edgar_latest_fact(
            us_gaap, ("FinanceLeaseLiabilityNoncurrent",), annual_preferred=False
        )
        if (
            fin_cur is not None
            and fin_noncur is not None
            and fin_cur_fact
            and fin_noncur_fact
            and fin_cur_fact.get("end") == fin_noncur_fact.get("end")
        ):
            fin_total = float(fin_cur) + float(fin_noncur)
            fin_fact = dict(fin_noncur_fact)
            fin_fact["concept"] = "FinanceLeaseLiabilityCurrent+Noncurrent"

    if op_total is not None and fin_total is not None and op_fact and fin_fact and op_fact.get("end") == fin_fact.get("end"):
        combined_fact = dict(op_fact)
        combined_fact["concept"] = f"{op_fact.get('concept')}+{fin_fact.get('concept')}"
        return float(op_total) + float(fin_total), combined_fact, "derived_calculation"
    if op_total is not None:
        label = "derived_calculation" if "+" in str((op_fact or {}).get("concept", "")) else "reported"
        return float(op_total), op_fact, label
    if fin_total is not None:
        label = "derived_calculation" if "+" in str((fin_fact or {}).get("concept", "")) else "reported"
        return float(fin_total), fin_fact, label
    return None, None, "reported"


def _build_multi_year_history(us_gaap: dict[str, Any], *, max_years: int = 5) -> dict[str, Any]:
    """Build multi-year FY history from SEC EDGAR XBRL facts."""
    metric_specs: dict[str, tuple[tuple[str, ...], str, bool]] = {
        "revenue": (
            (
                "Revenues",
                "RevenueFromContractWithCustomerExcludingAssessedTax",
                "SalesRevenueNet",
                "RevenueFromContractWithCustomerIncludingAssessedTax",
            ),
            "USD",
            False,
        ),
        "operating_income": (("OperatingIncomeLoss",), "USD", False),
        "rd_expense": (
            ("ResearchAndDevelopmentExpense", "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost"),
            "USD",
            False,
        ),
        "sbc": (("ShareBasedCompensation", "AllocatedShareBasedCompensationExpense"), "USD", False),
        "net_income": (("NetIncomeLoss",), "USD", False),
        "capex": (("PaymentsToAcquirePropertyPlantAndEquipment",), "USD", False),
        "operating_cash_flow": (("NetCashProvidedByUsedInOperatingActivities",), "USD", False),
        "cash_and_equivalents": (("CashAndCashEquivalentsAtCarryingValue",), "USD", True),
        "long_term_debt": (
            ("LongTermDebtAndFinanceLeaseObligations", "LongTermDebt", "LongTermDebtNoncurrent"),
            "USD",
            True,
        ),
        "lease_liabilities": (("OperatingLeaseLiability",), "USD", True),
        "stockholders_equity": (("StockholdersEquity",), "USD", True),
        "diluted_shares": (("WeightedAverageNumberOfDilutedSharesOutstanding",), "shares", False),
    }

    series_by_metric: dict[str, dict[str, dict[str, Any]]] = {}
    all_ends: set[str] = set()
    for metric, (keys, unit, instant) in metric_specs.items():
        series = _edgar_annual_series(
            us_gaap, keys, preferred_unit=unit, max_years=max_years, instant=instant
        )
        series_by_metric[metric] = series
        all_ends.update(series.keys())

    ordered_ends = sorted(all_ends)[-max_years:]
    annual_rows: list[dict[str, Any]] = []
    for end_date in ordered_ends:
        row: dict[str, Any] = {
            "fiscal_year": int(end_date[:4]) if end_date[:4].isdigit() else None,
            "end_date": end_date,
        }
        for metric in metric_specs:
            fact = series_by_metric[metric].get(end_date)
            row[metric] = millions(fact.get("val")) if fact is not None else None
        annual_rows.append(row)

    return {
        "currency": "USD",
        "unit": "USD millions (shares in millions)",
        "reliability_tier": "T0",
        "source": "SEC EDGAR companyfacts (10-K/20-F FY)",
        "annual": annual_rows,
    }


def try_edgar(
    ticker: str,
    skel: dict[str, Any],
    financials_mode: bool = False,
) -> tuple[bool, str]:
    """Populate ``skel`` in-place from SEC EDGAR XBRL companyfacts."""
    headers, ua_configured = edgar_headers()
    if not ua_configured:
        sys.stderr.write(
            "# WARNING: SEC_EDGAR_UA env var not set — using unauthenticated User-Agent.\n"
            "# Set it: export SEC_EDGAR_UA=\"Your Name your.email@company.com\"\n"
        )
    try:
        cik = _edgar_cik(ticker)
        if cik is None:
            return False, "ticker not found in EDGAR"
        req = urllib.request.Request(EDGAR_FACTS.format(cik=cik), headers=headers)
        with urllib.request.urlopen(req, timeout=20) as resp:
            facts = json.load(resp)

        skel["company"] = facts.get("entityName") or ticker.upper()
        us_gaap = facts.get("facts", {}).get("us-gaap", {})
        dei = facts.get("facts", {}).get("dei", {})

        identity = skel.setdefault("_issuer_identity", {})
        identity["ticker"] = ticker.upper()
        identity["cik"] = f"{cik:010d}"

        shares, shares_fact = _edgar_latest_fact(
            us_gaap,
            ("CommonStockSharesOutstanding", "EntityCommonStockSharesOutstanding"),
            annual_preferred=False,
            preferred_unit="shares",
        )
        if shares is None:
            shares, shares_fact = _edgar_latest_fact(
                dei,
                ("EntityCommonStockSharesOutstanding",),
                annual_preferred=False,
                preferred_unit="shares",
            )
        if shares is not None:
            skel["shares_outstanding"] = millions(shares)
            skel["_shares_source"] = "SEC EDGAR companyfacts"
            _stamp_edgar(skel, "shares_outstanding", shares_fact, "million shares")

        diluted, diluted_fact = _edgar_latest_fact(
            us_gaap,
            ("WeightedAverageNumberOfDilutedSharesOutstanding",),
            annual_preferred=True,
            preferred_unit="shares",
        )
        if diluted is not None:
            skel.setdefault("_bridge_components", {})["diluted_shares"] = millions(diluted)
            _stamp_edgar(skel, "_bridge_components.diluted_shares", diluted_fact, "million shares")
            if skel.get("shares_outstanding") is None:
                skel["shares_outstanding"] = millions(diluted)
                skel["_shares_source"] = "SEC EDGAR WeightedAverageNumberOfDilutedSharesOutstanding"
                _stamp_edgar(skel, "shares_outstanding", diluted_fact, "million shares")

        if financials_mode:
            bv, bv_fact = _edgar_latest_fact(us_gaap, ("StockholdersEquity",), annual_preferred=False)
            if bv is not None:
                skel["book_value_equity"] = millions(bv)
                skel["_book_value_source"] = "SEC EDGAR StockholdersEquity (CONFIRM: tangible)"
                _stamp_edgar(skel, "book_value_equity", bv_fact, "USD millions")
                identity.setdefault("reporting_currency", "USD")

            ni, ni_fact = _edgar_latest_fact(us_gaap, ("NetIncomeLoss",), annual_preferred=True)
            if ni is not None:
                skel.setdefault("_bridge_components", {})["net_income"] = millions(ni)
                _stamp_edgar(skel, "_bridge_components.net_income", ni_fact, "USD millions")
                if bv not in (None, 0):
                    skel["base_roe"] = round(float(ni) / float(bv), 4)
                    skel["_base_roe_source"] = "SEC EDGAR NetIncomeLoss / StockholdersEquity (pre-adjustment)"
                    stamp_provenance(
                        skel,
                        "base_roe",
                        source_type="derived_from_regulatory_filing",
                        tier="T3",
                        locator="SEC EDGAR companyfacts NetIncomeLoss/StockholdersEquity",
                        as_of=(ni_fact or {}).get("end"),
                        period=(ni_fact or {}).get("fp") or (ni_fact or {}).get("form"),
                        unit="decimal",
                        evidence_label="derived_calculation",
                        publisher="U.S. Securities and Exchange Commission",
                    )
        else:
            rev, rev_fact = _edgar_latest_fact(
                us_gaap,
                (
                    "Revenues",
                    "RevenueFromContractWithCustomerExcludingAssessedTax",
                    "SalesRevenueNet",
                    "RevenueFromContractWithCustomerIncludingAssessedTax",
                ),
            )
            if rev is not None:
                skel["base_revenue"] = millions(rev)
                skel["_base_revenue_source"] = "SEC EDGAR Revenues"
                _stamp_edgar(skel, "base_revenue", rev_fact, "USD millions")
                identity.setdefault("reporting_currency", "USD")

            op_income, op_fact = _edgar_latest_fact(us_gaap, ("OperatingIncomeLoss",))
            if op_income is not None:
                skel.setdefault("_bridge_components", {})["operating_income"] = millions(op_income)
                _stamp_edgar(skel, "_bridge_components.operating_income", op_fact, "USD millions")
            if (
                rev not in (None, 0)
                and op_income is not None
                and rev_fact
                and op_fact
                and rev_fact.get("end") == op_fact.get("end")
            ):
                skel["base_operating_margin"] = round(float(op_income) / float(rev), 4)
                skel["_base_margin_source"] = "SEC EDGAR OperatingIncomeLoss / Revenues (pre-adjustment)"
                stamp_provenance(
                    skel,
                    "base_operating_margin",
                    source_type="derived_from_regulatory_filing",
                    tier="T3",
                    locator="SEC EDGAR companyfacts OperatingIncomeLoss/Revenues",
                    as_of=op_fact.get("end"),
                    period=op_fact.get("fp") or op_fact.get("form"),
                    unit="decimal",
                    evidence_label="derived_calculation",
                    publisher="U.S. Securities and Exchange Commission",
                )

            rd, rd_fact = _edgar_latest_fact(
                us_gaap,
                (
                    "ResearchAndDevelopmentExpense",
                    "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost",
                ),
            )
            if rd is not None:
                skel.setdefault("_bridge_components", {})["rd_expense"] = millions(rd)
                _stamp_edgar(skel, "_bridge_components.rd_expense", rd_fact, "USD millions")

            sbc, sbc_fact = _edgar_latest_fact(
                us_gaap,
                ("ShareBasedCompensation", "AllocatedShareBasedCompensationExpense"),
            )
            if sbc is not None:
                skel.setdefault("_bridge_components", {})["sbc"] = millions(sbc)
                _stamp_edgar(skel, "_bridge_components.sbc", sbc_fact, "USD millions")

            lease_val, lease_fact, lease_label = _extract_lease_liabilities(us_gaap)
            if lease_val is not None and lease_fact is not None:
                skel.setdefault("_bridge_components", {})["lease_liabilities"] = millions(lease_val)
                if lease_label == "reported":
                    _stamp_edgar(skel, "_bridge_components.lease_liabilities", lease_fact, "USD millions")
                else:
                    stamp_provenance(
                        skel,
                        "_bridge_components.lease_liabilities",
                        source_type="derived_from_regulatory_filing",
                        tier="T3",
                        locator=f"SEC EDGAR companyfacts ({lease_fact.get('concept', 'leases')})",
                        as_of=lease_fact.get("end"),
                        period=lease_fact.get("fp") or lease_fact.get("form"),
                        unit="USD millions",
                        evidence_label="derived_calculation",
                        publisher="U.S. Securities and Exchange Commission",
                    )

            cash_eq, cash_fact = _edgar_latest_fact(
                us_gaap, ("CashAndCashEquivalentsAtCarryingValue",), annual_preferred=False
            )
            if cash_eq is not None:
                skel.setdefault("_bridge_components", {})["cash_and_equivalents"] = millions(cash_eq)
                _stamp_edgar(skel, "_bridge_components.cash_and_equivalents", cash_fact, "USD millions")

            mkt_sec, mkt_fact = _edgar_latest_fact(
                us_gaap,
                (
                    "MarketableSecuritiesCurrent",
                    "ShortTermInvestments",
                    "AvailableForSaleSecuritiesDebtSecuritiesCurrent",
                ),
                annual_preferred=False,
            )
            if mkt_sec is not None:
                skel.setdefault("_bridge_components", {})["marketable_securities"] = millions(mkt_sec)
                _stamp_edgar(skel, "_bridge_components.marketable_securities", mkt_fact, "USD millions")

            total_cash, total_cash_fact = _edgar_latest_fact(
                us_gaap, ("CashCashEquivalentsAndShortTermInvestments",), annual_preferred=False
            )
            if total_cash is not None:
                skel["cash"] = millions(total_cash)
                skel["_cash_source"] = "SEC EDGAR CashCashEquivalentsAndShortTermInvestments"
                _stamp_edgar(skel, "cash", total_cash_fact, "USD millions")
            elif cash_eq is not None and mkt_sec is not None and cash_fact and mkt_fact and cash_fact.get("end") == mkt_fact.get("end"):
                skel["cash"] = round(millions(cash_eq) + millions(mkt_sec), 1)
                skel["_cash_source"] = "SEC EDGAR cash_and_equivalents + marketable_securities"
                stamp_provenance(
                    skel,
                    "cash",
                    source_type="derived_from_regulatory_filing",
                    tier="T3",
                    locator="SEC EDGAR companyfacts CashAndCashEquivalentsAtCarryingValue+MarketableSecuritiesCurrent",
                    as_of=cash_fact.get("end"),
                    period=cash_fact.get("fp") or cash_fact.get("form"),
                    unit="USD millions",
                    evidence_label="derived_calculation",
                    publisher="U.S. Securities and Exchange Commission",
                )
            elif cash_eq is not None:
                skel.setdefault("_bridge_warnings", []).append(
                    "EDGAR cash excludes marketable securities; cash remains unresolved until reconciled."
                )

            lt_debt, lt_debt_fact = _edgar_latest_fact(
                us_gaap,
                ("LongTermDebtAndFinanceLeaseObligations", "LongTermDebt", "LongTermDebtNoncurrent"),
                annual_preferred=False,
            )
            if lt_debt is not None:
                skel.setdefault("_bridge_components", {})["long_term_debt"] = millions(lt_debt)
                _stamp_edgar(skel, "_bridge_components.long_term_debt", lt_debt_fact, "USD millions")

            st_debt, st_debt_fact = _edgar_latest_fact(
                us_gaap,
                ("ShortTermBorrowings", "DebtCurrent", "LongTermDebtCurrent"),
                annual_preferred=False,
            )
            if st_debt is not None:
                skel.setdefault("_bridge_components", {})["short_term_debt"] = millions(st_debt)
                _stamp_edgar(skel, "_bridge_components.short_term_debt", st_debt_fact, "USD millions")

            if lt_debt is not None and skel.get("debt") is None:
                skel.setdefault("_bridge_warnings", []).append(
                    "EDGAR long-term debt may exclude current maturities/short-term borrowings; debt remains unresolved until reconciled."
                )

        skel["_history"] = _build_multi_year_history(us_gaap, max_years=5)
        return True, "edgar"
    except urllib.error.HTTPError as exc:
        return False, f"edgar http error {exc.code}: {exc.reason}"
    except urllib.error.URLError as exc:
        return False, f"edgar offline/network error: {exc.reason}"
    except Exception as exc:
        return False, f"edgar error: {exc}"


class EdgarProvider(MarketDataProvider):
    """SEC EDGAR XBRL companyfacts provider (T0 for US-listed issuers)."""

    name = "edgar"
    reliability_tier = "T0"

    def supports(self, ticker: str) -> bool:
        cleaned = ticker.strip().upper()
        if not cleaned:
            return False
        if _CN_HK_SUFFIX_RE.search(cleaned) or _SIX_DIGIT_CN_RE.match(cleaned):
            return False
        return bool(re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,9}", cleaned))

    def fetch_financials(
        self,
        ticker: str,
        *,
        financials_mode: bool = False,
    ) -> FinancialSkeleton:
        raw = financial_skeleton_template() if financials_mode else fcff_skeleton_template()
        raw.setdefault("_issuer_identity", {})["ticker"] = ticker.strip().upper()
        candidate = copy.deepcopy(raw)
        ok, message = try_edgar(ticker, candidate, financials_mode=financials_mode)

        if ok:
            skel_dict = candidate
            attempt_status = "available"
        elif "not found" in message.lower() or "unavailable" in message.lower():
            skel_dict = raw
            attempt_status = "unavailable"
        elif "offline" in message.lower() or "network" in message.lower():
            skel_dict = raw
            attempt_status = "offline"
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
        elif attempt_status == "offline":
            overall_status = "offline"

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
        return None
