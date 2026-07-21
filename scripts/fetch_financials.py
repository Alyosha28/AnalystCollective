"""Pre-fill an assumptions skeleton for a ticker -- cut the data-gathering chore.

This does the MECHANICAL part (recent revenue, shares, cash, debt, price) and
leaves every JUDGMENT field (target margin, TAM/share, terminal, cost of capital)
as an explicit ``_TODO``. It NEVER produces a finished valuation, and everything it
fetches is tagged as third-party data that a human must confirm before publishing.

Sources, in order: SEC EDGAR companyfacts (official) -> yfinance (supplemental).
If neither is reachable it still emits a fully-commented skeleton, so the command is
useful offline.

    python fetch_financials.py NVDA --out ../path/nvda.skeleton.json
    python fetch_financials.py JPM  --financials --out jpm.skeleton.json

Guardrail: every fetched field carries source type, tier, retrieval date, period,
unit, and locator when available.  This remains a skeleton; validate it and its
research-package sidecar before running the engine.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import sys
from datetime import date, datetime, timezone

EDGAR_TICKERS = "https://www.sec.gov/files/company_tickers.json"
EDGAR_FACTS = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"

# SEC requires a descriptive User-Agent identifying the organization and including
# contact info (name + email).  Set the SEC_EDGAR_UA environment variable, e.g.:
#   export SEC_EDGAR_UA="Your Name your.email@company.com"
# Without this the SEC may rate-limit or block requests.
_SEC_EDGAR_UA = os.environ.get("SEC_EDGAR_UA", "")
if _SEC_EDGAR_UA:
    UA = {"User-Agent": _SEC_EDGAR_UA}
else:
    # Declared identity — no fake / placeholder email.  The SEC will still serve
    # requests but may throttle more aggressively than for a fully-identified UA.
    UA = {"User-Agent": "equity-research-analyst educational-research; set SEC_EDGAR_UA with contact"}

TODO = "FILL-IN: judgment input, not mechanically fetchable"


def _fcff_skeleton():
    return {
        "_comment": "AUTO-GENERATED skeleton. Confirm mechanical fields and fill judgment inputs.",
        "_fetch": {},
        "_issuer_identity": {},
        "_market_snapshot": {},
        "_provenance": {},
        "_sources": {},
        "company": None, "valuation_date": None,
        "base_revenue": None, "_base_revenue_source": None,
        "revenue_growth": TODO, "_revenue_growth": "story->numbers: TAM x share path",
        "base_operating_margin": None, "_base_margin_source": None,
        "target_operating_margin": TODO, "margin_convergence_year": TODO,
        "sales_to_capital": TODO, "tax_rate": TODO,
        "cost_of_capital_initial": TODO, "cost_of_capital_terminal": TODO,
        "coc_glide_start_year": TODO, "coc_glide_end_year": TODO,
        "terminal_growth": TODO, "terminal_roc": TODO,
        "cash": None, "_cash_source": None,
        "debt": None, "_debt_source": None,
        "shares_outstanding": None, "_shares_source": None,
        "_price": None,
    }


def _financial_skeleton():
    return {
        "_comment": "AUTO-GENERATED financials skeleton for financial_valuation.py.",
        "_fetch": {},
        "_issuer_identity": {},
        "_market_snapshot": {},
        "_provenance": {},
        "_sources": {},
        "company": None, "valuation_date": None,
        "book_value_equity": None, "_book_value_source": None,
        "shares_outstanding": None, "_shares_source": None,
        "base_roe": None, "_base_roe_source": None,
        "target_roe": TODO, "_target_roe": "THROUGH-CYCLE, not peak",
        "roe_convergence_year": TODO, "payout_ratio": TODO,
        "cost_of_equity_initial": TODO, "cost_of_equity_terminal": TODO,
        "coe_glide_start_year": TODO, "coe_glide_end_year": TODO,
        "horizon": 10, "terminal_growth": TODO, "terminal_roe": TODO,
        "failure_probability": TODO, "_price": None,
    }


def _parse_as_of_date(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def _freshness_status(field, source_type, as_of, period=None):
    """Classify source age instead of treating every dated value as current."""
    observed = _parse_as_of_date(as_of)
    if observed is None:
        return "stale"
    age_days = (datetime.now(timezone.utc).date() - observed).days
    if age_days < -7:
        return "stale"

    field_name = str(field).lower()
    period_name = str(period or "").lower()
    if field_name == "_price":
        max_age_days = 7
    elif any(token in period_name for token in ("ttm", "quarter", "10-q", "balance sheet")):
        max_age_days = 200
    elif source_type in {"regulatory_filing", "derived_from_regulatory_filing"}:
        max_age_days = 550
    else:
        max_age_days = 365
    return "current" if age_days <= max_age_days else "stale"


def _stamp(skel, field, *, source_type, tier, locator, as_of=None, period=None,
           unit=None, evidence_label="reported"):
    source_id = "SRC-AUTO-" + hashlib.sha1(
        f"{source_type}|{locator}|{as_of or 'undated'}".encode("utf-8")
    ).hexdigest()[:12].upper()
    publisher = (
        "U.S. Securities and Exchange Commission"
        if "regulatory" in source_type else "Yahoo Finance"
    )
    record = {
        "source_id": source_id,
        "source_type": source_type,
        "reliability_tier": tier,
        "evidence_label": evidence_label,
        "title": field,
        "publisher": publisher,
        "locator": locator,
        "as_of": as_of,
        "period": period,
        "unit": unit,
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "freshness_status": _freshness_status(field, source_type, as_of, period),
    }
    skel.setdefault("_provenance", {})[field] = record
    skel.setdefault("_sources", {})[source_id] = {
        key: record[key] for key in (
            "source_id", "source_type", "reliability_tier", "title",
            "publisher", "locator", "as_of", "retrieved_at", "freshness_status",
        )
    }


def _unix_iso(value, *, date_only=False):
    if value in (None, ""):
        return None
    try:
        moment = datetime.fromtimestamp(float(value), tz=timezone.utc)
    except (TypeError, ValueError, OSError, OverflowError):
        return None
    return moment.date().isoformat() if date_only else moment.isoformat()


def _try_yfinance(ticker, skel, financials):
    try:
        import yfinance as yf
    except Exception:
        return False, "yfinance not installed"
    try:
        t = yf.Ticker(ticker)
        info = t.info or {}
        if not info:
            return False, "yfinance empty response"
        identity = skel.setdefault("_issuer_identity", {})
        identity.update({
            "ticker": ticker.upper(),
            "exchange": info.get("exchange") or identity.get("exchange"),
            "security_type": info.get("quoteType") or identity.get("security_type"),
            "reporting_currency": info.get("financialCurrency") or info.get("currency") or identity.get("reporting_currency"),
        })
        if not skel.get("company"):
            skel["company"] = info.get("longName") or ticker
        price_time = info.get("regularMarketTime")
        price_as_of = _unix_iso(price_time)
        statement_as_of = _unix_iso(
            info.get("mostRecentQuarter") or info.get("lastFiscalYearEnd"),
            date_only=True,
        )
        if skel.get("shares_outstanding") is None:
            skel["shares_outstanding"] = _millions(info.get("sharesOutstanding"))
            skel["_shares_source"] = "yfinance info.sharesOutstanding"
            if skel["shares_outstanding"] is not None:
                _stamp(skel, "shares_outstanding", source_type="market_data_aggregator", tier="T2",
                       locator="yfinance:info.sharesOutstanding", as_of=None,
                       period="provider snapshot", unit="million shares",
                       evidence_label="provider_snapshot")
        skel["_price"] = info.get("currentPrice") or info.get("previousClose")
        skel["_market_snapshot"] = {
            "price": skel["_price"],
            "price_as_of": price_as_of,
            "currency": info.get("currency"),
            "source": "yfinance:info.currentPrice|previousClose",
        }
        if skel["_price"] is not None:
            _stamp(skel, "_price", source_type="market_data_aggregator", tier="T2",
                   locator="yfinance:info.currentPrice|previousClose", as_of=price_as_of,
                   unit=info.get("currency"), evidence_label="provider_snapshot")
        if financials:
            bv = info.get("bookValue")
            if skel.get("book_value_equity") is None and bv and skel["shares_outstanding"]:
                skel["book_value_equity"] = round(bv * skel["shares_outstanding"], 1)
                skel["_book_value_source"] = "yfinance bookValue x shares (CONFIRM: tangible?)"
                _stamp(skel, "book_value_equity", source_type="market_data_aggregator", tier="T3",
                       locator="yfinance:info.bookValue*sharesOutstanding", as_of=statement_as_of,
                       period="latest provider balance sheet", unit="reporting-currency millions",
                       evidence_label="derived_calculation")
            roe = info.get("returnOnEquity")
            if skel.get("base_roe") is None and roe:
                skel["base_roe"] = round(roe, 4)
                skel["_base_roe_source"] = "yfinance returnOnEquity (CONFIRM: normalize through-cycle)"
                _stamp(skel, "base_roe", source_type="market_data_aggregator", tier="T2",
                       locator="yfinance:info.returnOnEquity", as_of=statement_as_of,
                       period="TTM/provider snapshot", unit="decimal",
                       evidence_label="provider_snapshot")
        else:
            rev = info.get("totalRevenue")
            if skel.get("base_revenue") is None and rev:
                skel["base_revenue"] = _millions(rev)
                skel["_base_revenue_source"] = "yfinance info.totalRevenue"
                _stamp(skel, "base_revenue", source_type="market_data_aggregator", tier="T2",
                       locator="yfinance:info.totalRevenue", as_of=statement_as_of,
                       period="TTM", unit="reporting-currency millions",
                       evidence_label="provider_snapshot")
            if skel.get("cash") is None:
                skel["cash"] = _millions(info.get("totalCash"))
                skel["_cash_source"] = "yfinance info.totalCash"
                if skel["cash"] is not None:
                    _stamp(skel, "cash", source_type="market_data_aggregator", tier="T2",
                           locator="yfinance:info.totalCash", as_of=statement_as_of,
                           period="latest provider balance sheet", unit="reporting-currency millions",
                           evidence_label="provider_snapshot")
            if skel.get("debt") is None:
                skel["debt"] = _millions(info.get("totalDebt"))
                skel["_debt_source"] = "yfinance info.totalDebt"
                if skel["debt"] is not None:
                    _stamp(skel, "debt", source_type="market_data_aggregator", tier="T2",
                           locator="yfinance:info.totalDebt", as_of=statement_as_of,
                           period="latest provider balance sheet", unit="reporting-currency millions",
                           evidence_label="provider_snapshot")
            m = info.get("operatingMargins")
            if skel.get("base_operating_margin") is None and m is not None:
                skel["base_operating_margin"] = round(m, 4)
                skel["_base_margin_source"] = "yfinance operatingMargins (CONFIRM: R&D-adjust)"
                _stamp(skel, "base_operating_margin", source_type="market_data_aggregator", tier="T2",
                       locator="yfinance:info.operatingMargins", as_of=statement_as_of,
                       period="TTM/provider snapshot", unit="decimal",
                       evidence_label="provider_snapshot")
        return True, "yfinance"
    except Exception as e:
        return False, f"yfinance error: {e}"


def _try_edgar(ticker, skel, financials):
    import urllib.request
    if not _SEC_EDGAR_UA:
        sys.stderr.write(
            "# WARNING: SEC_EDGAR_UA env var not set — using unauthenticated User-Agent.\n"
            "# The SEC may rate-limit or throttle requests without contact info.\n"
            "# Set it: export SEC_EDGAR_UA=\"Your Name your.email@company.com\"\n"
        )
    try:
        cik = _edgar_cik(ticker)
        if cik is None:
            return False, "ticker not found in EDGAR"
        req = urllib.request.Request(EDGAR_FACTS.format(cik=cik), headers=UA)
        with urllib.request.urlopen(req, timeout=20) as r:
            facts = json.load(r)
        skel["company"] = facts.get("entityName") or ticker
        us = facts.get("facts", {}).get("us-gaap", {})
        dei = facts.get("facts", {}).get("dei", {})
        skel.setdefault("_issuer_identity", {})["ticker"] = ticker.upper()
        shares, shares_fact = _edgar_latest_fact(
            us, ("CommonStockSharesOutstanding", "EntityCommonStockSharesOutstanding"),
            annual_preferred=False,
            preferred_unit="shares",
        )
        if shares is None:
            shares, shares_fact = _edgar_latest_fact(
                dei, ("EntityCommonStockSharesOutstanding",), annual_preferred=False
                , preferred_unit="shares"
            )
        if shares is not None:
            skel["shares_outstanding"] = _millions(shares)
            skel["_shares_source"] = "SEC EDGAR companyfacts"
            _stamp_edgar(skel, "shares_outstanding", shares_fact, "million shares")
        if financials:
            bv, bv_fact = _edgar_latest_fact(us, ("StockholdersEquity",), annual_preferred=False)
            if bv is not None:
                skel["book_value_equity"] = _millions(bv)
                skel["_book_value_source"] = "SEC EDGAR StockholdersEquity (CONFIRM: tangible)"
                _stamp_edgar(skel, "book_value_equity", bv_fact, "USD millions")
        else:
            rev, rev_fact = _edgar_latest_fact(us, ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"))
            if rev is not None:
                skel["base_revenue"] = _millions(rev)
                skel["_base_revenue_source"] = "SEC EDGAR Revenues"
                _stamp_edgar(skel, "base_revenue", rev_fact, "USD millions")
                skel.setdefault("_issuer_identity", {}).setdefault("reporting_currency", "USD")
            cash, cash_fact = _edgar_latest_fact(
                us, ("CashAndCashEquivalentsAtCarryingValue",), annual_preferred=False
            )
            if cash is not None:
                # Cash-equivalents alone is not the engine's cash + marketable
                # securities bridge.  Preserve it as a component and let a
                # supplemental total-cash source fill the model field.
                skel.setdefault("_bridge_components", {})["cash_and_equivalents"] = _millions(cash)
                skel.setdefault("_bridge_warnings", []).append(
                    "EDGAR cash excludes marketable securities; cash remains unresolved until reconciled."
                )
                _stamp_edgar(skel, "_bridge_components.cash_and_equivalents", cash_fact, "USD millions")
            debt, debt_fact = _edgar_latest_fact(
                us,
                ("LongTermDebtAndFinanceLeaseObligations", "LongTermDebt", "LongTermDebtNoncurrent"),
                annual_preferred=False,
            )
            if debt is not None:
                # Long-term concepts omit current maturities and/or short-term
                # borrowings for many issuers.  Do not silently map the partial
                # component into total debt.
                skel.setdefault("_bridge_components", {})["long_term_debt"] = _millions(debt)
                skel.setdefault("_bridge_warnings", []).append(
                    "EDGAR long-term debt may exclude current maturities/short-term borrowings; debt remains unresolved until reconciled."
                )
                _stamp_edgar(skel, "_bridge_components.long_term_debt", debt_fact, "USD millions")
            op_income, op_fact = _edgar_latest_fact(us, ("OperatingIncomeLoss",))
            if (
                rev not in (None, 0)
                and op_income is not None
                and rev_fact
                and op_fact
                and rev_fact.get("end") == op_fact.get("end")
            ):
                skel["base_operating_margin"] = round(float(op_income) / float(rev), 4)
                skel["_base_margin_source"] = "SEC EDGAR OperatingIncomeLoss / Revenues (pre-adjustment)"
                _stamp(
                    skel,
                    "base_operating_margin",
                    source_type="derived_from_regulatory_filing",
                    tier="T3",
                    locator="SEC EDGAR companyfacts OperatingIncomeLoss/Revenues",
                    as_of=op_fact.get("end"),
                    period=op_fact.get("fp") or op_fact.get("form"),
                    unit="decimal",
                    evidence_label="derived_calculation",
                )
        return True, "edgar"
    except Exception as e:
        return False, f"edgar error: {e}"


def _edgar_cik(ticker):
    import urllib.request
    req = urllib.request.Request(EDGAR_TICKERS, headers=UA)
    with urllib.request.urlopen(req, timeout=20) as r:
        data = json.load(r)
    for row in data.values():
        if row.get("ticker", "").upper() == ticker.upper():
            return int(row["cik_str"])
    return None


def _edgar_latest_fact(us_gaap, keys, annual_preferred=True, preferred_unit="USD"):
    """Return the latest value and filing metadata across matching concepts."""
    candidates = []
    for k in keys:
        node = us_gaap.get(k)
        if not node:
            continue
        unit_map = node.get("units", {})
        units = unit_map.get(preferred_unit, [])
        # Never reinterpret EUR/JPY/etc monetary facts as USD.  Callers that
        # need non-monetary units must request them explicitly.
        if not units:
            continue
        annual = [u for u in units if u.get("form") in ("10-K", "20-F") and u.get("fp") == "FY"]
        pool = (annual or units) if annual_preferred else units
        for item in pool:
            fact = dict(item)
            fact["concept"] = k
            fact["xbrl_unit"] = preferred_unit
            candidates.append(fact)
    if not candidates:
        return None, None
    fact = max(candidates, key=lambda u: (u.get("end", ""), u.get("filed", "")))
    return fact.get("val"), fact


def _edgar_latest(us_gaap, keys):
    """Backward-compatible value-only wrapper."""
    return _edgar_latest_fact(us_gaap, keys)[0]


def _stamp_edgar(skel, field, fact, unit):
    fact = fact or {}
    xbrl_unit = fact.get("xbrl_unit")
    if unit == "USD millions" and xbrl_unit != "USD":
        raise ValueError(f"cannot stamp {xbrl_unit!r} fact as USD")
    if unit == "million shares" and xbrl_unit != "shares":
        raise ValueError(f"cannot stamp {xbrl_unit!r} fact as shares")
    locator = "SEC EDGAR companyfacts"
    if fact.get("accn"):
        locator += f" accession {fact['accn']}"
    _stamp(
        skel,
        field,
        source_type="regulatory_filing",
        tier="T0",
        locator=locator,
        as_of=fact.get("end"),
        period=fact.get("fp") or fact.get("form"),
        unit=unit,
        evidence_label="reported",
    )


def _millions(x):
    if x is None:
        return None
    try:
        return round(float(x) / 1e6, 1)
    except (TypeError, ValueError):
        return None


def fetch_skeleton(ticker, financials=False, source="auto"):
    """Fetch a filing-first skeleton and retain every provider attempt."""
    skel = _financial_skeleton() if financials else _fcff_skeleton()
    skel["_issuer_identity"]["ticker"] = ticker.upper()
    notes = []
    used = []
    if source != "offline":
        order = {
            "auto": ("edgar", "yfinance"),
            "yfinance": ("yfinance",),
            "edgar": ("edgar",),
        }[source]
        for provider in order:
            fn = _try_yfinance if provider == "yfinance" else _try_edgar
            # Providers write transactionally: a failed attempt cannot leave
            # partially-mutated values that a later provider treats as valid.
            candidate = copy.deepcopy(skel)
            ok, message = fn(ticker, candidate, financials)
            if ok:
                attempt_status = "available"
            elif "empty" in message.lower():
                attempt_status = "empty"
            elif any(token in message.lower() for token in ("not installed", "not found", "unavailable")):
                attempt_status = "unavailable"
            else:
                attempt_status = "error"
            notes.append({"provider": provider, "status": attempt_status, "message": message})
            if ok:
                skel = candidate
                used.append(provider)

    if source == "offline":
        status = "offline"
    elif not used:
        status = "unavailable"
    else:
        required = (
            ("company", "shares_outstanding", "book_value_equity")
            if financials
            else ("company", "shares_outstanding", "base_revenue", "cash", "debt")
        )
        values_complete = all(skel.get(field) is not None for field in required)
        dated_fields = [field for field in required if field != "company"]
        provenance_complete = all(
            skel.get("_provenance", {}).get(field, {}).get("as_of")
            for field in dated_fields
        )
        status = "available" if values_complete and provenance_complete else "partial"
    skel["_fetch"] = {
        "status": status,
        "source_priority": ["edgar", "yfinance"] if source == "auto" else [source],
        "providers_used": used,
        "provider_attempts": notes,
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
    }
    return skel


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Pre-fill an assumptions skeleton for a ticker.")
    ap.add_argument("ticker")
    ap.add_argument("--financials", action="store_true",
                    help="emit a financials (bank/insurer) skeleton for financial_valuation.py")
    ap.add_argument("--source", choices=("auto", "yfinance", "edgar", "offline"), default="auto")
    ap.add_argument("--out", default=None, help="output path (default: stdout)")
    args = ap.parse_args(argv)

    skel = fetch_skeleton(args.ticker, financials=args.financials, source=args.source)
    fetch = skel["_fetch"]
    banner = (f"# fetch_status={fetch['status']} | providers={','.join(fetch['providers_used']) or 'none'} "
              f"| ticker={args.ticker}\n"
              f"# Preserve provenance, fill every _TODO, and run the assumptions and "
              f"research-package validators before valuation.\n")
    sys.stderr.write(banner)
    for attempt in fetch["provider_attempts"]:
        sys.stderr.write(
            f"#   source attempt: {attempt['provider']}={attempt['status']} ({attempt['message']})\n"
        )

    out = json.dumps(skel, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(out + "\n")
        sys.stderr.write(f"# wrote {args.out}\n")
    else:
        print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
