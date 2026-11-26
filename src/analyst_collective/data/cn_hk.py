"""AKShare adapter for China A-shares (.SS/.SZ/.BJ/6-digit) and Hong Kong equities (.HK)."""

from __future__ import annotations

import copy
import re
from datetime import date, timedelta
from typing import Any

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

_CN_EXCHANGE_SUFFIX = re.compile(r"^(\d{6})\.(SS|SH|SZ|BJ)$", re.IGNORECASE)
_CN_BARE_CODE = re.compile(r"^(\d{6})$")
_HK_SUFFIX = re.compile(r"^(\d{1,5})\.HK$", re.IGNORECASE)

_CURRENCY_MAP: dict[str, str] = {
    "人民币": "CNY",
    "RMB": "CNY",
    "CNY": "CNY",
    "CNH": "CNY",
    "港币": "HKD",
    "港元": "HKD",
    "HKD": "HKD",
    "美元": "USD",
    "USD": "USD",
    "欧元": "EUR",
    "EUR": "EUR",
    "日元": "JPY",
    "JPY": "JPY",
}


def parse_cn_hk_ticker(ticker: str) -> dict[str, str] | None:
    """Parse an A-share or HK ticker into normalized exchange, code, and currency metadata."""
    raw = ticker.strip().upper()
    if not raw:
        return None

    hk_match = _HK_SUFFIX.match(raw)
    if hk_match:
        digits = hk_match.group(1).zfill(5)
        canonical_digits = digits[-4:] if len(digits) == 5 and digits.startswith("0") else digits
        return {
            "market": "HK",
            "exchange": "HKEX",
            "code": digits,
            "sina_symbol": digits,
            "canonical": f"{canonical_digits}.HK",
            "trading_currency": "HKD",
            "default_reporting_currency": "HKD",
        }

    cn_match = _CN_EXCHANGE_SUFFIX.match(raw)
    if cn_match:
        code, suffix = cn_match.group(1), cn_match.group(2).upper()
        if suffix == "SH":
            suffix = "SS"
        exchange_map = {"SS": ("SSE", "sh"), "SZ": ("SZSE", "sz"), "BJ": ("BSE", "bj")}
        exchange, prefix = exchange_map[suffix]
        em_suffix = "SH" if suffix == "SS" else suffix
        return {
            "market": "CN",
            "exchange": exchange,
            "code": code,
            "em_symbol": f"{code}.{em_suffix}",
            "sina_symbol": f"{prefix}{code}",
            "canonical": f"{code}.{suffix}",
            "trading_currency": "CNY",
            "default_reporting_currency": "CNY",
        }

    bare_match = _CN_BARE_CODE.match(raw)
    if bare_match:
        code = bare_match.group(1)
        if code.startswith(("6", "9")):
            suffix, exchange, prefix = "SS", "SSE", "sh"
        elif code.startswith(("4", "8", "92")):
            suffix, exchange, prefix = "BJ", "BSE", "bj"
        else:
            suffix, exchange, prefix = "SZ", "SZSE", "sz"
        em_suffix = "SH" if suffix == "SS" else suffix
        return {
            "market": "CN",
            "exchange": exchange,
            "code": code,
            "em_symbol": f"{code}.{em_suffix}",
            "sina_symbol": f"{prefix}{code}",
            "canonical": f"{code}.{suffix}",
            "trading_currency": "CNY",
            "default_reporting_currency": "CNY",
        }

    return None


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, str):
        cleaned = value.replace(",", "").strip()
        if not cleaned or cleaned in {"--", "-", "nan", "NaN", "None"}:
            return None
        value = cleaned
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num != num:
        return None
    return num


def _normalize_report_date(value: Any) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    digits = re.sub(r"[^0-9]", "", s[:10])
    if len(digits) >= 8:
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"
    if len(s) >= 10 and re.match(r"^\d{4}-\d{2}-\d{2}", s):
        return s[:10]
    return None


def _is_annual_date(iso_date: str | None) -> bool:
    if not iso_date:
        return False
    return iso_date.endswith("-12-31") or iso_date.endswith("1231")


def _normalize_currency(raw: Any, default: str) -> str:
    if not raw:
        return default
    text = str(raw).strip()
    return _CURRENCY_MAP.get(text, _CURRENCY_MAP.get(text.upper(), default))


def _first_present(row: dict[str, Any], candidates: tuple[str, ...]) -> float | None:
    for name in candidates:
        if name in row:
            val = _to_float(row.get(name))
            if val is not None:
                return val
    return None


def _is_offline_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    offline_tokens = (
        "connection",
        "timed out",
        "timeout",
        "name or service not known",
        "nodename nor servname",
        "network is unreachable",
        "remote end closed",
        "max retries exceeded",
        "proxyerror",
        "sslerror",
        "urlerror",
    )
    return any(tok in msg for tok in offline_tokens)


def _fetch_cn_ashare(
    ak: Any,
    meta: dict[str, str],
    skel: dict[str, Any],
    financials_mode: bool,
) -> tuple[bool, str, bool]:
    """Fetch China A-share statements, price, and shares via AKShare."""
    code = meta["code"]
    sina_symbol = meta["sina_symbol"]
    reporting_ccy = "CNY"
    trading_ccy = "CNY"

    identity = skel.setdefault("_issuer_identity", {})
    identity.update({
        "ticker": meta["canonical"],
        "exchange": meta["exchange"],
        "security_type": "EQUITY",
        "reporting_currency": reporting_ccy,
        "trading_currency": trading_ccy,
    })

    errors: list[str] = []
    any_data = False
    offline_seen = False

    # 1. Statements via Sina
    is_by_date: dict[str, dict[str, Any]] = {}
    bs_by_date: dict[str, dict[str, Any]] = {}
    cf_by_date: dict[str, dict[str, Any]] = {}

    for indicator, target in (
        ("利润表", is_by_date),
        ("资产负债表", bs_by_date),
        ("现金流量表", cf_by_date),
    ):
        try:
            df = ak.stock_financial_report_sina(symbol=sina_symbol, indicator=indicator)
            if df is not None and not df.empty:
                for row in df.to_dict("records"):
                    iso_d = _normalize_report_date(row.get("报告日") or row.get("REPORT_DATE"))
                    if iso_d and _is_annual_date(iso_d):
                        target[iso_d] = row
                any_data = any_data or bool(target)
        except Exception as exc:
            errors.append(f"sina {indicator}: {exc}")
            if _is_offline_error(exc):
                offline_seen = True

    all_dates = sorted(set(is_by_date) | set(bs_by_date) | set(cf_by_date))[-5:]
    annual_rows: list[dict[str, Any]] = []
    for d in all_dates:
        is_row = is_by_date.get(d, {})
        bs_row = bs_by_date.get(d, {})
        cf_row = cf_by_date.get(d, {})

        rev = _first_present(is_row, ("营业总收入", "营业收入"))
        op_inc = _first_present(is_row, ("营业利润",))
        rd = _first_present(is_row, ("研发费用",))
        ni = _first_present(is_row, ("归属于母公司所有者的净利润", "净利润"))
        cash_val = _first_present(bs_row, ("货币资金",))
        st_debt = sum(
            v for v in (
                _first_present(bs_row, ("短期借款",)),
                _first_present(bs_row, ("应付短期债券",)),
                _first_present(bs_row, ("一年内到期的非流动负债",)),
            )
            if v is not None
        )
        lt_debt = sum(
            v for v in (
                _first_present(bs_row, ("长期借款",)),
                _first_present(bs_row, ("应付债券",)),
            )
            if v is not None
        )
        lease_val = _first_present(bs_row, ("租赁负债",))
        has_debt = any(
            _first_present(bs_row, (col,)) is not None
            for col in ("短期借款", "应付短期债券", "一年内到期的非流动负债", "长期借款", "应付债券", "租赁负债")
        )
        total_debt = (st_debt + lt_debt + (lease_val or 0.0)) if has_debt else None
        equity = _first_present(
            bs_row,
            ("归属于母公司股东权益合计", "所有者权益(或股东权益)合计", "所有者权益"),
        )
        ocf = _first_present(cf_row, ("经营活动产生的现金流量净额",))
        capex = _first_present(cf_row, ("购建固定资产、无形资产和其他长期资产所支付的现金",))

        annual_rows.append({
            "fiscal_year": int(d[:4]),
            "end_date": d,
            "revenue": millions(rev),
            "operating_income": millions(op_inc),
            "rd_expense": millions(rd),
            "net_income": millions(ni),
            "cash_and_equivalents": millions(cash_val),
            "total_debt": millions(total_debt),
            "lease_liabilities": millions(lease_val),
            "stockholders_equity": millions(equity),
            "operating_cash_flow": millions(ocf),
            "capex": millions(capex),
        })

    if annual_rows:
        skel["_history"] = {
            "currency": reporting_ccy,
            "unit": "CNY millions",
            "reliability_tier": "T2",
            "source": "AKShare Sina financial statements (annual 12-31)",
            "annual": annual_rows,
        }
        latest = annual_rows[-1]
        latest_date = latest["end_date"]
        latest_bs_row = bs_by_date.get(latest_date, {})

        if financials_mode:
            if latest["stockholders_equity"] is not None:
                skel["book_value_equity"] = latest["stockholders_equity"]
                skel["_book_value_source"] = "AKShare Sina 股东权益"
                stamp_provenance(
                    skel,
                    "book_value_equity",
                    source_type="market_data_aggregator",
                    tier="T2",
                    locator=f"akshare:stock_financial_report_sina({sina_symbol},资产负债表)",
                    as_of=latest_date,
                    period="FY",
                    unit="CNY millions",
                    evidence_label="provider_snapshot",
                    publisher="AKShare / Sina Finance",
                )
            if latest["net_income"] is not None and latest["stockholders_equity"] not in (None, 0):
                skel["base_roe"] = round(latest["net_income"] / latest["stockholders_equity"], 4)
                skel["_base_roe_source"] = "AKShare Sina NetIncome / Equity"
                stamp_provenance(
                    skel,
                    "base_roe",
                    source_type="derived_from_aggregator",
                    tier="T3",
                    locator=f"akshare:stock_financial_report_sina({sina_symbol})",
                    as_of=latest_date,
                    period="FY",
                    unit="decimal",
                    evidence_label="derived_calculation",
                    publisher="AKShare / Sina Finance",
                )
        else:
            if latest["revenue"] is not None:
                skel["base_revenue"] = latest["revenue"]
                skel["_base_revenue_source"] = "AKShare Sina 营业总收入"
                stamp_provenance(
                    skel,
                    "base_revenue",
                    source_type="market_data_aggregator",
                    tier="T2",
                    locator=f"akshare:stock_financial_report_sina({sina_symbol},利润表)",
                    as_of=latest_date,
                    period="FY",
                    unit="CNY millions",
                    evidence_label="provider_snapshot",
                    publisher="AKShare / Sina Finance",
                )
            if latest["operating_income"] is not None and latest["revenue"] not in (None, 0):
                skel["base_operating_margin"] = round(
                    latest["operating_income"] / latest["revenue"], 4
                )
                skel["_base_margin_source"] = "AKShare Sina 营业利润 / 营业总收入"
                stamp_provenance(
                    skel,
                    "base_operating_margin",
                    source_type="derived_from_aggregator",
                    tier="T3",
                    locator=f"akshare:stock_financial_report_sina({sina_symbol},利润表)",
                    as_of=latest_date,
                    period="FY",
                    unit="decimal",
                    evidence_label="derived_calculation",
                    publisher="AKShare / Sina Finance",
                )
            if latest["cash_and_equivalents"] is not None:
                skel["cash"] = latest["cash_and_equivalents"]
                skel["_cash_source"] = "AKShare Sina 货币资金"
                stamp_provenance(
                    skel,
                    "cash",
                    source_type="market_data_aggregator",
                    tier="T2",
                    locator=f"akshare:stock_financial_report_sina({sina_symbol},资产负债表)",
                    as_of=latest_date,
                    period="FY",
                    unit="CNY millions",
                    evidence_label="provider_snapshot",
                    publisher="AKShare / Sina Finance",
                )
            if latest["total_debt"] is not None:
                skel["debt"] = latest["total_debt"]
                skel["_debt_source"] = "AKShare Sina short+long debt + leases"
                stamp_provenance(
                    skel,
                    "debt",
                    source_type="derived_from_aggregator",
                    tier="T3",
                    locator=f"akshare:stock_financial_report_sina({sina_symbol},资产负债表)",
                    as_of=latest_date,
                    period="FY",
                    unit="CNY millions",
                    evidence_label="derived_calculation",
                    publisher="AKShare / Sina Finance",
                )
            if latest["lease_liabilities"] is not None:
                skel.setdefault("_bridge_components", {})["lease_liabilities"] = latest["lease_liabilities"]
            if latest["rd_expense"] is not None:
                skel.setdefault("_bridge_components", {})["rd_expense"] = latest["rd_expense"]

    # 2. Total shares via stock_zh_a_gbjg_em (datacenter) -> stock_individual_info_em
    gbjg_fn = getattr(ak, "stock_zh_a_gbjg_em", None)
    if gbjg_fn is not None:
        try:
            gbjg_df = gbjg_fn(symbol=meta["em_symbol"])
            if gbjg_df is not None and not gbjg_df.empty:
                latest_gb = gbjg_df.iloc[0].to_dict()
                total_shares = _to_float(latest_gb.get("总股本"))
                gb_date = _normalize_report_date(latest_gb.get("变更日期")) or date.today().isoformat()
                if total_shares is not None and total_shares > 0:
                    skel["shares_outstanding"] = millions(total_shares)
                    skel["_shares_source"] = "AKShare Eastmoney 股本结构 总股本"
                    stamp_provenance(
                        skel,
                        "shares_outstanding",
                        source_type="market_data_aggregator",
                        tier="T2",
                        locator=f"akshare:stock_zh_a_gbjg_em({meta['em_symbol']})",
                        as_of=gb_date,
                        period="share capital snapshot",
                        unit="million shares",
                        evidence_label="provider_snapshot",
                        publisher="AKShare / Eastmoney",
                    )
                    any_data = True
        except Exception as exc:
            errors.append(f"gbjg_em: {exc}")
            if _is_offline_error(exc):
                offline_seen = True

    try:
        info_df = ak.stock_individual_info_em(symbol=code)
        if info_df is not None and not info_df.empty:
            info_map = {
                str(r.get("item")): r.get("value")
                for r in info_df.to_dict("records")
                if r.get("item")
            }
            if info_map.get("股票简称"):
                skel["company"] = str(info_map["股票简称"])
            if skel.get("shares_outstanding") is None:
                total_shares = _to_float(info_map.get("总股本"))
                if total_shares is not None and total_shares > 0:
                    skel["shares_outstanding"] = millions(total_shares)
                    skel["_shares_source"] = "AKShare Eastmoney 总股本"
                    stamp_provenance(
                        skel,
                        "shares_outstanding",
                        source_type="market_data_aggregator",
                        tier="T2",
                        locator=f"akshare:stock_individual_info_em({code})",
                        as_of=date.today().isoformat(),
                        period="provider snapshot",
                        unit="million shares",
                        evidence_label="provider_snapshot",
                        publisher="AKShare / Eastmoney",
                    )
            any_data = True
    except Exception as exc:
        errors.append(f"individual_info_em: {exc}")
        if _is_offline_error(exc):
            offline_seen = True

    # 3. Price via TX -> Sina -> EM
    start_str = (date.today() - timedelta(days=30)).strftime("%Y%m%d")
    end_str = date.today().strftime("%Y%m%d")
    price_val: float | None = None
    price_date: str | None = None
    price_locator = ""

    for fn_name, call_args in (
        ("stock_zh_a_hist_tx", {"symbol": sina_symbol, "start_date": start_str, "end_date": end_str}),
        ("stock_zh_a_hist_sina", {"symbol": sina_symbol, "period": "daily", "start_date": start_str, "end_date": end_str}),
        ("stock_zh_a_hist_em", {"symbol": code, "period": "daily", "start_date": start_str, "end_date": end_str}),
    ):
        fn = getattr(ak, fn_name, None)
        if fn is None:
            continue
        try:
            px_df = fn(**call_args)
            if px_df is not None and not px_df.empty:
                last_row = px_df.iloc[-1].to_dict()
                price_val = _first_present(last_row, ("close", "收盘"))
                price_date = _normalize_report_date(last_row.get("date") or last_row.get("日期"))
                if price_val is not None:
                    price_locator = f"akshare:{fn_name}({sina_symbol})"
                    any_data = True
                    break
        except Exception as exc:
            errors.append(f"{fn_name}: {exc}")
            if _is_offline_error(exc):
                offline_seen = True

    if price_val is not None:
        skel["_price"] = round(price_val, 4)
        skel["_market_snapshot"] = {
            "price": round(price_val, 4),
            "price_as_of": price_date,
            "currency": trading_ccy,
            "trading_currency": trading_ccy,
            "reporting_currency": reporting_ccy,
            "source": price_locator,
        }
        stamp_provenance(
            skel,
            "_price",
            source_type="market_data_aggregator",
            tier="T2",
            locator=price_locator,
            as_of=price_date,
            unit=trading_ccy,
            evidence_label="provider_snapshot",
            publisher="AKShare Market Feed",
        )

    msg = "akshare_cn" if not errors else f"akshare_cn (warnings: {'; '.join(errors[:2])})"
    return any_data, msg, offline_seen


def _pivot_hk_report(df: Any) -> tuple[dict[str, dict[str, float]], str | None]:
    """Pivot Eastmoney HK long-format report DataFrame into ``date -> {item: amount}``."""
    by_date: dict[str, dict[str, float]] = {}
    company_name: str | None = None
    if df is None or getattr(df, "empty", True):
        return by_date, company_name

    records = df.to_dict("records")
    for row in records:
        if not company_name:
            name = row.get("股票简称") or row.get("SECURITY_NAME_ABBR")
            if name:
                company_name = str(name).strip()
        iso_d = _normalize_report_date(row.get("报告期") or row.get("REPORT_DATE"))
        item_name = row.get("项目名称") or row.get("STD_ITEM_NAME")
        amount = _to_float(row.get("金额") if "金额" in row else row.get("AMOUNT"))
        if not iso_d or not item_name or amount is None:
            continue
        by_date.setdefault(iso_d, {})[str(item_name).strip()] = amount
    return by_date, company_name


def _fetch_hk_share(
    ak: Any,
    meta: dict[str, str],
    skel: dict[str, Any],
    financials_mode: bool,
) -> tuple[bool, str, bool]:
    """Fetch HKEX share statements, separated currencies, price, and shares via AKShare."""
    hk_code = meta["code"]
    trading_ccy = "HKD"
    reporting_ccy = meta["default_reporting_currency"]

    errors: list[str] = []
    any_data = False
    offline_seen = False

    # 1. Indicator endpoint gives reporting currency & per-share ratios
    ind_by_date: dict[str, dict[str, Any]] = {}
    try:
        ind_df = ak.stock_financial_hk_analysis_indicator_em(symbol=hk_code, indicator="年度")
        if ind_df is not None and not ind_df.empty:
            for row in ind_df.to_dict("records"):
                iso_d = _normalize_report_date(row.get("REPORT_DATE"))
                if iso_d:
                    ind_by_date[iso_d] = row
                if row.get("CURRENCY"):
                    reporting_ccy = _normalize_currency(row.get("CURRENCY"), reporting_ccy)
                if not skel.get("company") and row.get("SECURITY_NAME_ABBR"):
                    skel["company"] = str(row["SECURITY_NAME_ABBR"]).strip()
            any_data = any_data or bool(ind_by_date)
    except Exception as exc:
        errors.append(f"hk_indicator: {exc}")
        if _is_offline_error(exc):
            offline_seen = True

    # 2. Three statements via Eastmoney HK report
    is_by_date: dict[str, dict[str, float]] = {}
    bs_by_date: dict[str, dict[str, float]] = {}
    cf_by_date: dict[str, dict[str, float]] = {}
    for indicator, target in (
        ("利润表", is_by_date),
        ("资产负债表", bs_by_date),
        ("现金流量表", cf_by_date),
    ):
        try:
            df = ak.stock_financial_hk_report_em(symbol=hk_code, indicator=indicator, period="年度")
            pivoted, comp_name = _pivot_hk_report(df)
            target.update(pivoted)
            if comp_name and not skel.get("company"):
                skel["company"] = comp_name
            any_data = any_data or bool(pivoted)
        except Exception as exc:
            errors.append(f"hk_{indicator}: {exc}")
            if _is_offline_error(exc):
                offline_seen = True

    identity = skel.setdefault("_issuer_identity", {})
    identity.update({
        "ticker": meta["canonical"],
        "exchange": meta["exchange"],
        "security_type": "EQUITY",
        "reporting_currency": reporting_ccy,
        "trading_currency": trading_ccy,
    })

    if reporting_ccy != trading_ccy:
        skel.setdefault("_bridge_warnings", []).append(
            f"Currency separation: financials reported in {reporting_ccy}, "
            f"shares trade in {trading_ccy}. Convert FX consistently before computing multiples or target prices."
        )

    all_dates = sorted(set(is_by_date) | set(bs_by_date) | set(cf_by_date))[-5:]
    annual_rows: list[dict[str, Any]] = []
    for d in all_dates:
        is_row = is_by_date.get(d, {})
        bs_row = bs_by_date.get(d, {})
        cf_row = cf_by_date.get(d, {})
        ind_row = ind_by_date.get(d, {})

        rev = _first_present(is_row, ("营运收入", "营业额", "营业收入", "总营业收入"))
        if rev is None:
            rev = _to_float(ind_row.get("OPERATE_INCOME"))
        op_inc = _first_present(is_row, ("经营溢利", "营业利润", "除税前溢利"))
        rd = _first_present(is_row, ("研发费用", "研发开支"))
        ni = _first_present(is_row, ("股东应占溢利", "归母净利润", "净利润", "除税后溢利"))
        if ni is None:
            ni = _to_float(ind_row.get("HOLDER_PROFIT"))
        cash_val = _first_present(bs_row, ("现金及现金等价物", "现金及银行结存", "现金及等价物"))
        st_debt = _first_present(bs_row, ("短期贷款", "银行透支及短期贷款", "短期借款"))
        lt_debt = _first_present(bs_row, ("长期贷款", "长期借款", "应付债券"))
        lease_val = _first_present(bs_row, ("租赁负债",))
        if lease_val is None:
            l_cur = _first_present(bs_row, ("租赁负债(流动)", "流动租赁负债"))
            l_ncur = _first_present(bs_row, ("租赁负债(非流动)", "非流动租赁负债"))
            if l_cur is not None or l_ncur is not None:
                lease_val = (l_cur or 0.0) + (l_ncur or 0.0)
        debt_parts = [x for x in (st_debt, lt_debt, lease_val) if x is not None]
        total_debt = sum(debt_parts) if debt_parts else None
        equity = _first_present(bs_row, ("股东权益", "总权益", "归属于母公司股东权益", "资本及储备"))
        ocf = _first_present(cf_row, ("经营业务现金净额", "经营活动产生的现金流量净额"))
        capex = _first_present(cf_row, ("购建固定资产", "购买物业、厂房及设备"))

        annual_rows.append({
            "fiscal_year": int(d[:4]),
            "end_date": d,
            "revenue": millions(rev),
            "operating_income": millions(op_inc),
            "rd_expense": millions(rd),
            "net_income": millions(ni),
            "cash_and_equivalents": millions(cash_val),
            "total_debt": millions(total_debt),
            "lease_liabilities": millions(lease_val),
            "stockholders_equity": millions(equity),
            "operating_cash_flow": millions(ocf),
            "capex": millions(capex),
        })

    if annual_rows:
        skel["_history"] = {
            "currency": reporting_ccy,
            "unit": f"{reporting_ccy} millions",
            "reliability_tier": "T2",
            "source": "AKShare Eastmoney HK annual statements",
            "annual": annual_rows,
        }
        latest = annual_rows[-1]
        latest_date = latest["end_date"]
        unit_str = f"{reporting_ccy} millions"

        if financials_mode:
            if latest["stockholders_equity"] is not None:
                skel["book_value_equity"] = latest["stockholders_equity"]
                skel["_book_value_source"] = f"AKShare Eastmoney HK 股东权益 ({reporting_ccy})"
                stamp_provenance(
                    skel,
                    "book_value_equity",
                    source_type="market_data_aggregator",
                    tier="T2",
                    locator=f"akshare:stock_financial_hk_report_em({hk_code},资产负债表)",
                    as_of=latest_date,
                    period="FY",
                    unit=unit_str,
                    evidence_label="provider_snapshot",
                    publisher="AKShare / Eastmoney",
                )
            roe_pct = _to_float(ind_by_date.get(latest_date, {}).get("ROE_AVG"))
            if roe_pct is not None:
                skel["base_roe"] = round(roe_pct / 100.0, 4)
                skel["_base_roe_source"] = "AKShare Eastmoney HK ROE_AVG"
                stamp_provenance(
                    skel,
                    "base_roe",
                    source_type="market_data_aggregator",
                    tier="T2",
                    locator=f"akshare:stock_financial_hk_analysis_indicator_em({hk_code})",
                    as_of=latest_date,
                    period="FY",
                    unit="decimal",
                    evidence_label="provider_snapshot",
                    publisher="AKShare / Eastmoney",
                )
        else:
            if latest["revenue"] is not None:
                skel["base_revenue"] = latest["revenue"]
                skel["_base_revenue_source"] = f"AKShare Eastmoney HK revenue ({reporting_ccy})"
                stamp_provenance(
                    skel,
                    "base_revenue",
                    source_type="market_data_aggregator",
                    tier="T2",
                    locator=f"akshare:stock_financial_hk_report_em({hk_code},利润表)",
                    as_of=latest_date,
                    period="FY",
                    unit=unit_str,
                    evidence_label="provider_snapshot",
                    publisher="AKShare / Eastmoney",
                )
            if latest["operating_income"] is not None and latest["revenue"] not in (None, 0):
                skel["base_operating_margin"] = round(
                    latest["operating_income"] / latest["revenue"], 4
                )
                skel["_base_margin_source"] = "AKShare Eastmoney HK operating profit / revenue"
                stamp_provenance(
                    skel,
                    "base_operating_margin",
                    source_type="derived_from_aggregator",
                    tier="T3",
                    locator=f"akshare:stock_financial_hk_report_em({hk_code},利润表)",
                    as_of=latest_date,
                    period="FY",
                    unit="decimal",
                    evidence_label="derived_calculation",
                    publisher="AKShare / Eastmoney",
                )
            if latest["cash_and_equivalents"] is not None:
                skel["cash"] = latest["cash_and_equivalents"]
                skel["_cash_source"] = f"AKShare Eastmoney HK cash ({reporting_ccy})"
                stamp_provenance(
                    skel,
                    "cash",
                    source_type="market_data_aggregator",
                    tier="T2",
                    locator=f"akshare:stock_financial_hk_report_em({hk_code},资产负债表)",
                    as_of=latest_date,
                    period="FY",
                    unit=unit_str,
                    evidence_label="provider_snapshot",
                    publisher="AKShare / Eastmoney",
                )
            if latest["total_debt"] is not None:
                skel["debt"] = latest["total_debt"]
                skel["_debt_source"] = f"AKShare Eastmoney HK debt ({reporting_ccy})"
                stamp_provenance(
                    skel,
                    "debt",
                    source_type="derived_from_aggregator",
                    tier="T3",
                    locator=f"akshare:stock_financial_hk_report_em({hk_code},资产负债表)",
                    as_of=latest_date,
                    period="FY",
                    unit=unit_str,
                    evidence_label="derived_calculation",
                    publisher="AKShare / Eastmoney",
                )

    # 3. Shares from HK security profile or derived from indicator ratios
    try:
        prof = ak.stock_hk_security_profile_em(symbol=hk_code)
        if prof is not None and not prof.empty:
            rec = prof.iloc[0].to_dict()
            if not skel.get("company") and rec.get("证券简称"):
                skel["company"] = str(rec["证券简称"]).strip()
            issued = _first_present(rec, ("已发行股本", "总股本", "ISSUED_SHARES", "已发行股本(股)"))
            if issued is not None and issued > 0:
                skel["shares_outstanding"] = millions(issued)
                skel["_shares_source"] = "AKShare Eastmoney HK security profile"
                stamp_provenance(
                    skel,
                    "shares_outstanding",
                    source_type="market_data_aggregator",
                    tier="T2",
                    locator=f"akshare:stock_hk_security_profile_em({hk_code})",
                    as_of=date.today().isoformat(),
                    period="provider snapshot",
                    unit="million shares",
                    evidence_label="provider_snapshot",
                    publisher="AKShare / Eastmoney",
                )
                any_data = True
    except Exception as exc:
        errors.append(f"hk_profile: {exc}")
        if _is_offline_error(exc):
            offline_seen = True

    if skel.get("shares_outstanding") is None and ind_by_date:
        latest_ind_date = sorted(ind_by_date)[-1]
        ind_row = ind_by_date[latest_ind_date]
        op_inc_total = _to_float(ind_row.get("OPERATE_INCOME"))
        per_oi = _to_float(ind_row.get("PER_OI"))
        if op_inc_total and per_oi and per_oi > 0:
            skel["shares_outstanding"] = millions(op_inc_total / per_oi)
            skel["_shares_source"] = "AKShare HK indicator OPERATE_INCOME / PER_OI"
            stamp_provenance(
                skel,
                "shares_outstanding",
                source_type="derived_from_aggregator",
                tier="T3",
                locator=f"akshare:stock_financial_hk_analysis_indicator_em({hk_code})",
                as_of=latest_ind_date,
                period="FY",
                unit="million shares",
                evidence_label="derived_calculation",
                publisher="AKShare / Eastmoney",
            )

    if not skel.get("company"):
        skel["company"] = meta["canonical"]

    # 4. Price in HKD via Sina -> EM
    start_str = (date.today() - timedelta(days=30)).strftime("%Y%m%d")
    end_str = date.today().strftime("%Y%m%d")
    price_val: float | None = None
    price_date: str | None = None
    price_locator = ""

    for fn_name, call_args in (
        ("stock_hk_hist_sina", {"symbol": hk_code, "period": "daily", "adjust": ""}),
        ("stock_hk_hist_em", {"symbol": hk_code, "period": "daily", "start_date": start_str, "end_date": end_str}),
    ):
        fn = getattr(ak, fn_name, None)
        if fn is None:
            continue
        try:
            px_df = fn(**call_args)
            if px_df is not None and not px_df.empty:
                last_row = px_df.iloc[-1].to_dict()
                price_val = _first_present(last_row, ("close", "收盘"))
                price_date = _normalize_report_date(last_row.get("date") or last_row.get("日期"))
                if price_val is not None:
                    price_locator = f"akshare:{fn_name}({hk_code})"
                    any_data = True
                    break
        except Exception as exc:
            errors.append(f"{fn_name}: {exc}")
            if _is_offline_error(exc):
                offline_seen = True

    if price_val is not None:
        skel["_price"] = round(price_val, 4)
        skel["_market_snapshot"] = {
            "price": round(price_val, 4),
            "price_as_of": price_date,
            "currency": trading_ccy,
            "trading_currency": trading_ccy,
            "reporting_currency": reporting_ccy,
            "source": price_locator,
        }
        stamp_provenance(
            skel,
            "_price",
            source_type="market_data_aggregator",
            tier="T2",
            locator=price_locator,
            as_of=price_date,
            unit=trading_ccy,
            evidence_label="provider_snapshot",
            publisher="AKShare Market Feed",
        )

    msg = "akshare_hk" if not errors else f"akshare_hk (warnings: {'; '.join(errors[:2])})"
    return any_data, msg, offline_seen


def try_cn_hk(
    ticker: str,
    skel: dict[str, Any],
    financials_mode: bool = False,
) -> tuple[bool, str, str]:
    """Fetch CN A-share or HK share financials and price into ``skel`` via AKShare.

    Returns ``(ok, attempt_status, message)``.
    """
    meta = parse_cn_hk_ticker(ticker)
    if meta is None:
        return False, "unavailable", f"not a CN/HK ticker: {ticker}"

    # Pre-populate separated currency metadata even if offline/unavailable
    identity = skel.setdefault("_issuer_identity", {})
    identity.setdefault("ticker", meta["canonical"])
    identity.setdefault("exchange", meta["exchange"])
    identity.setdefault("trading_currency", meta["trading_currency"])
    identity.setdefault("reporting_currency", meta["default_reporting_currency"])

    try:
        import akshare as ak
    except ImportError:
        return False, "unavailable", "akshare not installed"

    try:
        if meta["market"] == "HK":
            ok, msg, offline_seen = _fetch_hk_share(ak, meta, skel, financials_mode)
        else:
            ok, msg, offline_seen = _fetch_cn_ashare(ak, meta, skel, financials_mode)
        if ok:
            return True, "available", msg
        if offline_seen:
            return False, "offline", msg
        return False, "unavailable", msg
    except Exception as exc:
        if _is_offline_error(exc):
            return False, "offline", f"akshare offline: {exc}"
        return False, "error", f"akshare error: {exc}"


class CnHkProvider(MarketDataProvider):
    """AKShare provider for Mainland China A-shares and Hong Kong equities."""

    name = "cn_hk"
    reliability_tier = "T2"

    def supports(self, ticker: str) -> bool:
        return parse_cn_hk_ticker(ticker) is not None

    def fetch_financials(
        self,
        ticker: str,
        *,
        financials_mode: bool = False,
    ) -> FinancialSkeleton:
        raw = financial_skeleton_template() if financials_mode else fcff_skeleton_template()
        meta = parse_cn_hk_ticker(ticker)
        raw.setdefault("_issuer_identity", {})["ticker"] = (
            meta["canonical"] if meta else ticker.strip().upper()
        )
        candidate = copy.deepcopy(raw)
        ok, attempt_status, message = try_cn_hk(ticker, candidate, financials_mode=financials_mode)

        if ok:
            skel_dict = candidate
        else:
            # Preserve separated currency metadata on graceful offline/unavailable skeleton
            skel_dict = raw
            if meta is not None:
                skel_dict["_issuer_identity"].update({
                    "ticker": meta["canonical"],
                    "exchange": meta["exchange"],
                    "trading_currency": meta["trading_currency"],
                    "reporting_currency": meta["default_reporting_currency"],
                })

        attempt = FetchAttempt(
            provider=self.name,
            status=attempt_status,
            message=message,
            reliability_tier=self.reliability_tier,
        )

        overall_status = attempt_status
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
            ticker=meta["canonical"] if meta else ticker,
            financials_mode=financials_mode,
            attempts=[attempt],
            status=overall_status,
        )

    def fetch_consensus(self, ticker: str) -> ConsensusData | None:
        return None
