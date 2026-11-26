"""NYU Stern Damodaran cost-of-capital & 10Y US Treasury yield fetcher with TTL cache."""

from __future__ import annotations

import csv
import io
import json
import os
import re
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

DAMODARAN_BASE = "https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile"
IMPLIED_ERP_URL = f"{DAMODARAN_BASE}/impliedERP.html"
CTRYPREM_URL = f"{DAMODARAN_BASE}/ctryprem.html"
BETAS_URL = f"{DAMODARAN_BASE}/Betas.html"
WACC_URL = f"{DAMODARAN_BASE}/wacc.html"
RATINGS_URL = f"{DAMODARAN_BASE}/ratings.html"

FRED_DGS10_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10"
TREASURY_GOV_URL_TEMPLATE = (
    "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
    "daily-treasury-rates.csv/{year}/all?type=daily_treasury_yield_curve"
    "&field_tdr_date_value={year}&page&_format=csv"
)

DEFAULT_CACHE_DIR = Path.home() / ".cache" / "analyst_collective" / "damodaran"

SECTION_TTLS: dict[str, timedelta] = {
    "riskfree": timedelta(days=7),
    "erp": timedelta(days=60),
    "crp": timedelta(days=210),
    "betas": timedelta(days=395),
    "wacc": timedelta(days=395),
    "ratings": timedelta(days=210),
}

_DOMICILE_ALIASES: dict[str, str] = {
    "us": "united states",
    "usa": "united states",
    "u.s.": "united states",
    "u.s.a.": "united states",
    "uk": "united kingdom",
    "u.k.": "united kingdom",
    "prc": "china",
    "mainland china": "china",
    "cn": "china",
    "hk": "hong kong",
    "hong kong sar": "hong kong",
    "korea": "south korea",
    "republic of korea": "south korea",
}

_HTTP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; analyst-collective/2.0)",
}


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _http_get_text(url: str, *, timeout: int = 10) -> str:
    req = urllib.request.Request(url, headers=_HTTP_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
    return raw.decode("utf-8", errors="replace")


def _parse_number(text: Any, *, as_percent: bool = False) -> float | None:
    if text is None:
        return None
    s = str(text).strip()
    if not s or s.upper() in {"NA", "N/A", "NM", "-", "--", "."}:
        return None
    has_pct = "%" in s
    cleaned = re.sub(r"[,$%\s]", "", s)
    if cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = "-" + cleaned[1:-1]
    try:
        val = float(cleaned)
    except ValueError:
        return None
    if as_percent or has_pct:
        if abs(val) > 0.5 or has_pct:
            return round(val / 100.0, 6)
    return round(val, 6)


def _parse_int(text: Any) -> int | None:
    val = _parse_number(text, as_percent=False)
    if val is None:
        return None
    return int(round(val))


def _soup(html: str) -> BeautifulSoup:
    try:
        return BeautifulSoup(html, "lxml")
    except Exception:
        return BeautifulSoup(html, "html.parser")


def _table_rows(table: Any) -> list[list[str]]:
    rows: list[list[str]] = []
    for tr in table.find_all("tr"):
        cells = [cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"])]
        if any(c for c in cells):
            rows.append(cells)
    return rows


def _extract_date_from_text(text: str) -> str | None:
    iso_match = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", text)
    if iso_match:
        return iso_match.group(1)
    month_year = re.search(
        r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
        r"Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
        r"\s+(\d{1,2},?\s+)?(20\d{2})\b",
        text,
        re.IGNORECASE,
    )
    if month_year:
        month_str = month_year.group(1)[:3].title()
        day_raw = (month_year.group(2) or "1").replace(",", "").strip() or "1"
        year_str = month_year.group(3)
        try:
            dt = datetime.strptime(f"{month_str} {int(day_raw)} {year_str}", "%b %d %Y")
            return dt.date().isoformat()
        except ValueError:
            pass
    year_only = re.search(r"\b(20\d{2})\b", text)
    if year_only:
        return f"{year_only.group(1)}-01-01"
    return None


def parse_fred_dgs10_csv(csv_text: str) -> dict[str, Any]:
    """Parse FRED DGS10 CSV into a riskfree rate payload."""
    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    latest_date: str | None = None
    latest_rate: float | None = None
    for row in reader:
        raw_date = (row.get("DATE") or row.get("observation_date") or "").strip()
        raw_val = (row.get("DGS10") or "").strip()
        if not raw_date or not raw_val or raw_val == ".":
            continue
        try:
            rate = round(float(raw_val) / 100.0, 6)
        except ValueError:
            continue
        if latest_date is None or raw_date >= latest_date:
            latest_date = raw_date
            latest_rate = rate
    if latest_rate is None or latest_date is None:
        raise ValueError("No valid DGS10 observation found in FRED CSV")
    return {
        "us_10y_yield": latest_rate,
        "as_of_date": latest_date,
        "instrument": "US 10-year Treasury bond",
        "source_url": FRED_DGS10_URL,
    }


def parse_treasury_gov_csv(csv_text: str, source_url: str = "") -> dict[str, Any]:
    """Parse US Treasury.gov daily par yield curve CSV into a riskfree rate payload."""
    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    latest_date: str | None = None
    latest_rate: float | None = None
    for row in reader:
        raw_date = (row.get("Date") or "").strip()
        raw_val = (row.get("10 Yr") or "").strip()
        if not raw_date or not raw_val:
            continue
        iso_date: str | None = None
        for fmt in ("%m/%d/%Y", "%Y-%m-%d"):
            try:
                iso_date = datetime.strptime(raw_date, fmt).date().isoformat()
                break
            except ValueError:
                continue
        if iso_date is None:
            continue
        try:
            rate = round(float(raw_val) / 100.0, 6)
        except ValueError:
            continue
        if latest_date is None or iso_date >= latest_date:
            latest_date = iso_date
            latest_rate = rate
    if latest_rate is None or latest_date is None:
        raise ValueError("No valid 10 Yr yield found in Treasury.gov CSV")
    return {
        "us_10y_yield": latest_rate,
        "as_of_date": latest_date,
        "instrument": "US 10-year Treasury bond",
        "source_url": source_url or "https://home.treasury.gov/",
    }


def parse_implied_erp_html(html: str) -> dict[str, Any]:
    """Parse Damodaran ``impliedERP.html`` for current implied ERP and vintage date."""
    soup = _soup(html)
    page_text = soup.get_text(" ", strip=True)
    implied_erp: float | None = None
    historical_erp: float | None = None
    implied_date: str | None = None

    for table in soup.find_all("table"):
        rows = _table_rows(table)
        for idx, row in enumerate(rows):
            joined = " ".join(row).lower()
            if "implied premium" in joined and ("fcfe" in joined or "erp" in joined or len(row) >= 2):
                for cell in reversed(row[1:]):
                    val = _parse_number(cell, as_percent=True)
                    if val is not None and 0.005 < val < 0.25:
                        implied_erp = val
                        break
                if implied_erp is not None:
                    context = " ".join(rows[0] + row)
                    implied_date = _extract_date_from_text(context) or implied_date
            if "historical" in joined and ("erp" in joined or "premium" in joined or "geometric" in joined):
                for cell in reversed(row[1:]):
                    val = _parse_number(cell, as_percent=True)
                    if val is not None and 0.005 < val < 0.25:
                        historical_erp = val
                        break

        # Fallback: monthly time-series table with header containing "Implied ERP" or "Implied Premium"
        if implied_erp is None and len(rows) >= 2:
            headers = [h.lower() for h in rows[0]]
            erp_col = next(
                (i for i, h in enumerate(headers) if "implied" in h and ("erp" in h or "premium" in h)),
                None,
            )
            date_col = next(
                (i for i, h in enumerate(headers) if any(k in h for k in ("month", "date", "year"))),
                0,
            )
            if erp_col is not None:
                for row in reversed(rows[1:]):
                    if erp_col < len(row):
                        val = _parse_number(row[erp_col], as_percent=True)
                        if val is not None and 0.005 < val < 0.25:
                            implied_erp = val
                            if date_col < len(row):
                                implied_date = _extract_date_from_text(row[date_col]) or implied_date
                            break

    if implied_erp is None:
        raise ValueError("Could not extract Implied ERP from impliedERP.html")

    if implied_date is None:
        implied_date = _extract_date_from_text(page_text) or date.today().isoformat()

    return {
        "implied_erp": implied_erp,
        "implied_erp_date": implied_date,
        "historical_erp": historical_erp,
        "source_url": IMPLIED_ERP_URL,
        "data_vintage": implied_date,
    }


def parse_ctryprem_html(html: str) -> dict[str, Any]:
    """Parse Damodaran ``ctryprem.html`` for all country risk premiums and spreads."""
    soup = _soup(html)
    vintage = _extract_date_from_text(soup.get_text(" ", strip=True)) or date.today().isoformat()
    countries: list[dict[str, Any]] = []

    for table in soup.find_all("table"):
        rows = _table_rows(table)
        if len(rows) < 2:
            continue
        header_idx: int | None = None
        col_map: dict[str, int] = {}
        for i, row in enumerate(rows[:5]):
            lowered = [c.lower() for c in row]
            if any("country" in c for c in lowered) and any(
                "risk premium" in c or "default spread" in c or "crp" in c for c in lowered
            ):
                header_idx = i
                for idx, h in enumerate(lowered):
                    if "country" in h and "risk" not in h and "country" not in col_map:
                        col_map["country"] = idx
                    elif "moody" in h or "rating" in h:
                        col_map.setdefault("rating", idx)
                    elif "default spread" in h or ("adj" in h and "spread" in h):
                        col_map.setdefault("default_spread", idx)
                    elif "country risk premium" in h or h == "crp":
                        col_map.setdefault("crp", idx)
                    elif "equity risk premium" in h or "total erp" in h or h == "erp":
                        col_map.setdefault("erp", idx)
                break
        if header_idx is None or "country" not in col_map:
            continue

        for row in rows[header_idx + 1 :]:
            c_idx = col_map["country"]
            if c_idx >= len(row):
                continue
            country = row[c_idx].strip()
            if not country or country.lower() in {"country", "average", "median"}:
                continue
            rating = (
                row[col_map["rating"]].strip()
                if "rating" in col_map and col_map["rating"] < len(row)
                else None
            )
            spread = (
                _parse_number(row[col_map["default_spread"]], as_percent=True)
                if "default_spread" in col_map and col_map["default_spread"] < len(row)
                else None
            )
            crp = (
                _parse_number(row[col_map["crp"]], as_percent=True)
                if "crp" in col_map and col_map["crp"] < len(row)
                else None
            )
            erp = (
                _parse_number(row[col_map["erp"]], as_percent=True)
                if "erp" in col_map and col_map["erp"] < len(row)
                else None
            )
            if spread is None and crp is None and erp is None:
                continue
            countries.append({
                "country": country,
                "moodys_rating": rating or None,
                "default_spread": spread if spread is not None else 0.0,
                "country_risk_premium": crp if crp is not None else 0.0,
                "equity_risk_premium": erp,
            })
        if countries:
            break

    if not countries:
        raise ValueError("Could not extract country risk premiums from ctryprem.html")

    return {
        "fetched_for_all_countries": len(countries) > 1,
        "data_vintage": vintage,
        "source_url": CTRYPREM_URL,
        "countries": countries,
    }


def parse_betas_html(html: str) -> dict[str, Any]:
    """Parse Damodaran ``Betas.html`` for industry bottom-up betas."""
    soup = _soup(html)
    vintage = _extract_date_from_text(soup.get_text(" ", strip=True)) or date.today().isoformat()
    industries: list[dict[str, Any]] = []
    total_market: dict[str, Any] = {"beta": 1.0, "number_of_firms": None}

    for table in soup.find_all("table"):
        rows = _table_rows(table)
        if len(rows) < 2:
            continue
        header_idx: int | None = None
        col_map: dict[str, int] = {}
        for i, row in enumerate(rows[:5]):
            lowered = [c.lower() for c in row]
            if any("industry" in c for c in lowered) and any("beta" in c for c in lowered):
                header_idx = i
                for idx, h in enumerate(lowered):
                    if "industry" in h:
                        col_map.setdefault("industry", idx)
                    elif "number of firms" in h or "# firms" in h or h == "firms":
                        col_map.setdefault("firms", idx)
                    elif "unlevered" in h and "cash" not in h:
                        col_map.setdefault("unlevered_beta", idx)
                    elif h == "beta" or ("beta" in h and "unlevered" not in h and "corrected" not in h):
                        col_map.setdefault("beta", idx)
                    elif "d/e" in h or "debt/equity" in h:
                        col_map.setdefault("de_ratio", idx)
                break
        if header_idx is None or "industry" not in col_map:
            continue

        for row in rows[header_idx + 1 :]:
            i_idx = col_map["industry"]
            if i_idx >= len(row):
                continue
            name = row[i_idx].strip()
            if not name or name.lower() == "industry name":
                continue
            beta = _parse_number(row[col_map["beta"]]) if "beta" in col_map and col_map["beta"] < len(row) else None
            unlev = (
                _parse_number(row[col_map["unlevered_beta"]])
                if "unlevered_beta" in col_map and col_map["unlevered_beta"] < len(row)
                else None
            )
            de = (
                _parse_number(row[col_map["de_ratio"]])
                if "de_ratio" in col_map and col_map["de_ratio"] < len(row)
                else None
            )
            firms = (
                _parse_int(row[col_map["firms"]])
                if "firms" in col_map and col_map["firms"] < len(row)
                else None
            )
            if beta is None and unlev is None:
                continue
            entry = {
                "industry": name,
                "beta": beta,
                "unlevered_beta": unlev,
                "debt_to_equity": de,
                "number_of_firms": firms,
            }
            if "total market" in name.lower():
                total_market = {"beta": beta or 1.0, "number_of_firms": firms}
            else:
                industries.append(entry)
        if industries:
            break

    if not industries:
        raise ValueError("Could not extract industry betas from Betas.html")

    return {
        "data_vintage": vintage,
        "source_url": BETAS_URL,
        "total_market": total_market,
        "industries": industries,
    }


def parse_wacc_html(html: str) -> dict[str, Any]:
    """Parse Damodaran ``wacc.html`` for industry cost of equity and WACC."""
    soup = _soup(html)
    vintage = _extract_date_from_text(soup.get_text(" ", strip=True)) or date.today().isoformat()
    industries: list[dict[str, Any]] = []

    for table in soup.find_all("table"):
        rows = _table_rows(table)
        if len(rows) < 2:
            continue
        header_idx: int | None = None
        col_map: dict[str, int] = {}
        for i, row in enumerate(rows[:5]):
            lowered = [c.lower() for c in row]
            if any("industry" in c for c in lowered) and any("cost of capital" in c or "wacc" in c for c in lowered):
                header_idx = i
                for idx, h in enumerate(lowered):
                    if "industry" in h:
                        col_map.setdefault("industry", idx)
                    elif "number of firms" in h or "# firms" in h or h == "firms":
                        col_map.setdefault("firms", idx)
                    elif "cost of equity" in h:
                        col_map.setdefault("coe", idx)
                    elif "cost of capital" in h or "wacc" in h:
                        col_map.setdefault("wacc", idx)
                break
        if header_idx is None or "industry" not in col_map:
            continue

        for row in rows[header_idx + 1 :]:
            i_idx = col_map["industry"]
            if i_idx >= len(row):
                continue
            name = row[i_idx].strip()
            if not name or name.lower() == "industry name":
                continue
            coe = (
                _parse_number(row[col_map["coe"]], as_percent=True)
                if "coe" in col_map and col_map["coe"] < len(row)
                else None
            )
            coc = (
                _parse_number(row[col_map["wacc"]], as_percent=True)
                if "wacc" in col_map and col_map["wacc"] < len(row)
                else None
            )
            firms = (
                _parse_int(row[col_map["firms"]])
                if "firms" in col_map and col_map["firms"] < len(row)
                else None
            )
            if coe is None and coc is None:
                continue
            industries.append({
                "industry": name,
                "cost_of_equity": coe,
                "cost_of_capital": coc,
                "number_of_firms": firms,
            })
        if industries:
            break

    if not industries:
        raise ValueError("Could not extract industry WACC from wacc.html")

    return {
        "data_vintage": vintage,
        "source_url": WACC_URL,
        "industries": industries,
    }


def parse_ratings_html(html: str) -> dict[str, Any]:
    """Parse Damodaran ``ratings.html`` for rating-to-default-spread lookup rows."""
    soup = _soup(html)
    vintage = _extract_date_from_text(soup.get_text(" ", strip=True)) or date.today().isoformat()
    ratings: list[dict[str, Any]] = []

    for table in soup.find_all("table"):
        rows = _table_rows(table)
        if len(rows) < 2:
            continue
        header_idx: int | None = None
        col_map: dict[str, int] = {}
        for i, row in enumerate(rows[:5]):
            lowered = [c.lower() for c in row]
            if any("rating" in c for c in lowered) and any("spread" in c for c in lowered):
                header_idx = i
                for idx, h in enumerate(lowered):
                    if "rating" in h and "rating" not in col_map:
                        col_map["rating"] = idx
                    elif "spread" in h:
                        col_map.setdefault("spread", idx)
                break
        if header_idx is None or "rating" not in col_map or "spread" not in col_map:
            continue

        for row in rows[header_idx + 1 :]:
            r_idx = col_map["rating"]
            s_idx = col_map["spread"]
            if r_idx >= len(row) or s_idx >= len(row):
                continue
            rating = row[r_idx].strip()
            spread = _parse_number(row[s_idx], as_percent=True)
            if rating and spread is not None:
                ratings.append({"rating": rating, "default_spread": spread})
        if ratings:
            break

    return {
        "data_vintage": vintage,
        "source_url": RATINGS_URL,
        "ratings": ratings,
    }


def _read_cache(cache_file: Path) -> tuple[dict[str, Any] | None, datetime | None]:
    if not cache_file.exists():
        return None, None
    try:
        envelope = json.loads(cache_file.read_text(encoding="utf-8"))
        cached_at = datetime.fromisoformat(envelope["cached_at"])
        if cached_at.tzinfo is None:
            cached_at = cached_at.replace(tzinfo=timezone.utc)
        payload = envelope.get("payload")
        if isinstance(payload, dict):
            return payload, cached_at
    except Exception:
        return None, None
    return None, None


def _write_cache(cache_file: Path, payload: dict[str, Any]) -> None:
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    envelope = {
        "cached_at": _now_utc().isoformat(),
        "payload": payload,
    }
    cache_file.write_text(json.dumps(envelope, indent=2), encoding="utf-8")


def _fetch_section(
    section: str,
    fetcher: Any,
    cache_dir: Path,
    *,
    force_refresh: bool,
) -> tuple[dict[str, Any], bool, str]:
    """Fetch a section using TTL cache, falling back to stale cache when offline."""
    cache_file = cache_dir / f"{section}.json"
    ttl = SECTION_TTLS[section]
    cached_payload, cached_at = _read_cache(cache_file)

    if not force_refresh and cached_payload is not None and cached_at is not None:
        if (_now_utc() - cached_at) <= ttl:
            return dict(cached_payload), False, "cached"

    try:
        fresh_payload = fetcher()
        _write_cache(cache_file, fresh_payload)
        return dict(fresh_payload), False, "fresh"
    except Exception:
        if cached_payload is not None:
            return dict(cached_payload), True, "stale_fallback"
        return {}, True, "unavailable"


def _fetch_riskfree() -> dict[str, Any]:
    try:
        return parse_fred_dgs10_csv(_http_get_text(FRED_DGS10_URL))
    except Exception:
        year = _now_utc().year
        for candidate_year in (year, year - 1):
            url = TREASURY_GOV_URL_TEMPLATE.format(year=candidate_year)
            try:
                return parse_treasury_gov_csv(_http_get_text(url), source_url=url)
            except Exception:
                continue
        raise


def _lookup_domicile_adjustment(
    domicile: str,
    crp_data: dict[str, Any],
    ratings_data: dict[str, Any],
) -> tuple[str | None, float]:
    """Return ``(moodys_rating, sovereign_default_spread)`` for ``domicile``."""
    target = domicile.strip().lower()
    target = _DOMICILE_ALIASES.get(target, target)

    rating: str | None = None
    spread: float | None = None
    for row in crp_data.get("countries") or []:
        c_name = str(row.get("country", "")).strip().lower()
        if c_name == target:
            rating = row.get("moodys_rating")
            spread = row.get("default_spread")
            break

    if rating and rating.strip().upper() == "AAA":
        return rating, 0.0

    if spread is None and rating:
        norm_rating = rating.strip().lower()
        for row in ratings_data.get("ratings") or []:
            if str(row.get("rating", "")).strip().lower() == norm_rating:
                spread = row.get("default_spread")
                break

    if spread is None:
        spread = 0.0
    return rating, round(float(spread), 6)


def fetch_damodaran_snapshot(
    *,
    cache_dir: Path | None = None,
    force_refresh: bool = False,
    domicile: str = "United States",
) -> dict[str, Any]:
    """Fetch Damodaran ERP, CRP, industry Betas/WACC, ratings, and 10Y Treasury yield.

    Applies Damodaran's non-Aaa sovereign default spread adjustment to the riskfree rate,
    caches sections under ``~/.cache/analyst_collective/damodaran/`` with section-specific
    TTLs, and falls back to stale cache with ``_stale: true`` when offline.
    """
    resolved_cache_dir = Path(cache_dir) if cache_dir is not None else DEFAULT_CACHE_DIR
    now_iso = _now_utc().isoformat()

    rf_raw, rf_stale, rf_cache_status = _fetch_section(
        "riskfree", _fetch_riskfree, resolved_cache_dir, force_refresh=force_refresh
    )
    erp_raw, erp_stale, erp_cache_status = _fetch_section(
        "erp",
        lambda: parse_implied_erp_html(_http_get_text(IMPLIED_ERP_URL)),
        resolved_cache_dir,
        force_refresh=force_refresh,
    )
    crp_raw, crp_stale, crp_cache_status = _fetch_section(
        "crp",
        lambda: parse_ctryprem_html(_http_get_text(CTRYPREM_URL)),
        resolved_cache_dir,
        force_refresh=force_refresh,
    )
    betas_raw, betas_stale, betas_cache_status = _fetch_section(
        "betas",
        lambda: parse_betas_html(_http_get_text(BETAS_URL)),
        resolved_cache_dir,
        force_refresh=force_refresh,
    )
    wacc_raw, wacc_stale, wacc_cache_status = _fetch_section(
        "wacc",
        lambda: parse_wacc_html(_http_get_text(WACC_URL)),
        resolved_cache_dir,
        force_refresh=force_refresh,
    )
    ratings_raw, ratings_stale, ratings_cache_status = _fetch_section(
        "ratings",
        lambda: parse_ratings_html(_http_get_text(RATINGS_URL)),
        resolved_cache_dir,
        force_refresh=force_refresh,
    )

    rating, sovereign_spread = _lookup_domicile_adjustment(domicile, crp_raw, ratings_raw)
    us_10y = rf_raw.get("us_10y_yield")
    non_aaa_applied = bool(sovereign_spread > 0 and (rating or "").upper() != "AAA")
    adjusted_rf = round(float(us_10y) + sovereign_spread, 6) if us_10y is not None else None

    riskfree_section = {
        "rate": adjusted_rf,
        "us_10y_yield": us_10y,
        "instrument": rf_raw.get("instrument", "US 10-year Treasury bond"),
        "as_of_date": rf_raw.get("as_of_date"),
        "domicile": domicile,
        "sovereign_moodys_rating": rating,
        "sovereign_default_spread": sovereign_spread,
        "non_aaa_adjustment_applied": non_aaa_applied,
        "source_url": rf_raw.get("source_url", FRED_DGS10_URL),
        "non_aaa_adjustment_rule": (
            "For non-Aaa sovereigns, riskfree rate = US 10Y Treasury yield + sovereign default spread."
        ),
        "_stale": rf_stale,
    }

    erp_section = {
        **erp_raw,
        "source_url": erp_raw.get("source_url", IMPLIED_ERP_URL),
        "_stale": erp_stale,
    }
    crp_section = {
        **crp_raw,
        "source_url": crp_raw.get("source_url", CTRYPREM_URL),
        "_stale": crp_stale,
    }
    betas_section = {
        **betas_raw,
        "source_url": betas_raw.get("source_url", BETAS_URL),
        "_stale": betas_stale,
    }
    wacc_section = {
        **wacc_raw,
        "source_url": wacc_raw.get("source_url", WACC_URL),
        "_stale": wacc_stale,
    }
    ratings_section = {
        **ratings_raw,
        "source_url": ratings_raw.get("source_url", RATINGS_URL),
        "_stale": ratings_stale,
    }

    any_stale = any([rf_stale, erp_stale, crp_stale, betas_stale, wacc_stale, ratings_stale])

    return {
        "_fetched_at": now_iso,
        "_fetched_by": "analyst_collective.data.damodaran",
        "_domicile": domicile,
        "_stale": any_stale,
        "_cache_dir": str(resolved_cache_dir),
        "_cache_status": {
            "riskfree": rf_cache_status,
            "erp": erp_cache_status,
            "crp": crp_cache_status,
            "betas": betas_cache_status,
            "wacc": wacc_cache_status,
            "ratings": ratings_cache_status,
        },
        "riskfree_rate": riskfree_section,
        "equity_risk_premium": erp_section,
        "country_risk_premiums": crp_section,
        "industry_betas": betas_section,
        "industry_cost_of_capital": wacc_section,
        "sovereign_ratings": ratings_section,
    }
