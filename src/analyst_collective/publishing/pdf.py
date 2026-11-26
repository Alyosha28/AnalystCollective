"""Render a gate-passed equity research Markdown report to PDF."""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Optional

from analyst_collective.charts.cjk_fonts import detect_cjk_fonts as _detect_cjk_structured

ASSETS_DIR = Path(__file__).resolve().parent / "assets"
DEFAULT_STYLE = "professional"
STYLE_CSS_MAP = {
    "professional": "professional.css",
    "bw": "professional-bw.css",
    "internal": "internal.css",
}
CJK_CSS = "cjk-overrides.css"

MARKDOWN_EXTENSIONS = [
    "tables",
    "fenced_code",
    "codehilite",
    "toc",
    "footnotes",
    "attr_list",
    "def_list",
]

CHART_RE = re.compile(
    r"!\[([^\]]*)\]\((?:[\w.-]+\.)?figs/(?:[\w.-]+/)?([\w.]+_\w+)(?:\.(svg|png))?\)",
    re.IGNORECASE,
)
ENGINE_CHAIN = [
    "weasyprint",
    "playwright",
    "pandoc-weasyprint",
    "chrome-headless",
    "pandoc-only",
]
CAPTION_RE = re.compile(r"^\*([^*]+)\*$")


def _ensure_macos_weasyprint_lib_path() -> None:
    """Ensure Homebrew shared libs are discoverable by WeasyPrint on macOS."""
    if sys.platform != "darwin":
        return
    for lib_dir in ("/opt/homebrew/lib", "/usr/local/lib"):
        if os.path.isdir(lib_dir):
            cur = os.environ.get("DYLD_FALLBACK_LIBRARY_PATH", "")
            parts = [p for p in cur.split(":") if p]
            if lib_dir not in parts:
                os.environ["DYLD_FALLBACK_LIBRARY_PATH"] = ":".join([lib_dir, *parts])


def _python_import_ok(module_name: str) -> bool:
    if module_name == "weasyprint":
        _ensure_macos_weasyprint_lib_path()
    try:
        __import__(module_name)
        return True
    except Exception:
        return False


def _find_chrome_binary() -> Optional[str]:
    candidates = [
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
    ]
    for cand in candidates:
        if cand and os.path.isfile(cand):
            return cand
    return None


def detect_engine() -> Optional[str]:
    """Return best available rendering engine or None."""
    has_weasy = _python_import_ok("weasyprint") or shutil.which("weasyprint") is not None
    has_playwright = _python_import_ok("playwright")
    has_pandoc = shutil.which("pandoc") is not None
    has_chrome = _find_chrome_binary() is not None

    if has_weasy:
        return "weasyprint"
    if has_playwright:
        return "playwright"
    if has_weasy and has_pandoc:
        return "pandoc-weasyprint"
    if has_chrome:
        return "chrome-headless"
    if has_pandoc:
        return "pandoc-only"
    return None


def _detect_cjk_fonts() -> list[str]:
    res = _detect_cjk_structured("zh-CN")
    return list(res.get("all_cjk_fonts", []))


def _lang_requires_cjk(lang: str | None) -> bool:
    return bool(lang) and lang.lower().startswith(("zh", "ja", "ko"))


def _has_cjk(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


def load_chart_index(chart_index_path: str | Path) -> dict:
    """Load and normalize chart-index.json or output-manifest.json."""
    path = Path(chart_index_path)
    if not path.exists():
        return {"ticker": "", "required": [], "optional": [], "valid": False}

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"ticker": "", "required": [], "optional": [], "valid": False}

    if not isinstance(data, dict):
        return {"ticker": "", "required": [], "optional": [], "valid": False}

    ticker = data.get("ticker", "")
    schema_name = data.get("$schema", "")
    coverage = data.get("coverage")
    strict_coverage = (
        schema_name in {"equity-research output-manifest v2", "equity-research chart-index v2"}
        or "coverage" in data
    )
    if strict_coverage and (
        not isinstance(coverage, dict)
        or coverage.get("complete") is not True
        or coverage.get("publication_eligible") is not True
    ):
        status = coverage.get("status", "UNCONFIGURED") if isinstance(coverage, dict) else "UNCONFIGURED"
        return {"ticker": ticker, "required": [], "optional": [], "valid": False, "coverage_status": status}

    if "chart_requests" in data:
        requests = data["chart_requests"]
        if not isinstance(requests, list):
            return {"ticker": ticker, "required": [], "optional": [], "valid": False}
        required, optional = [], []
        for cr in requests:
            if not isinstance(cr, dict):
                return {"ticker": ticker, "required": [], "optional": [], "valid": False}
            kind = cr.get("name") or cr.get("kind", "")
            priority = cr.get("priority", "required")
            if not isinstance(kind, str) or not kind or priority not in {"required", "optional"}:
                return {"ticker": ticker, "required": [], "optional": [], "valid": False}
            stem = f"{ticker}_{kind}"
            (required if priority == "required" else optional).append(stem)
        return {
            "ticker": ticker,
            "required": required,
            "optional": optional,
            "valid": True,
            "coverage_status": coverage.get("status") if isinstance(coverage, dict) else None,
        }

    required = data.get("required", [])
    optional = data.get("optional", [])
    if not isinstance(required, list) or not isinstance(optional, list):
        return {"ticker": ticker, "required": [], "optional": [], "valid": False}
    if not required and not optional and isinstance(data.get("files"), list):
        for item in data["files"]:
            if not isinstance(item, dict) or not item.get("kind"):
                continue
            stem = f"{ticker}_{item['kind']}"
            (required if item.get("priority", "required") == "required" else optional).append(stem)
    if not all(isinstance(stem, str) and stem for stem in required + optional):
        return {"ticker": ticker, "required": [], "optional": [], "valid": False}

    return {
        "ticker": ticker,
        "required": list(dict.fromkeys(required)),
        "optional": list(dict.fromkeys(optional)),
        "valid": True,
        "coverage_status": coverage.get("status") if isinstance(coverage, dict) else None,
    }


def verify_chart_coverage(chart_index: dict, document_text: str, scan_mode: str = "html") -> dict:
    """Cross-reference chart-index.json against embedded chart references."""
    required = set(chart_index.get("required", []))
    optional = set(chart_index.get("optional", []))
    all_expected = required | optional
    found_missing: set[str] = set()

    if scan_mode == "html":
        found_comments = {
            m.group(1).replace(".svg", "").replace(".png", "")
            for m in re.compile(r"<!--\s*chart:\s*([^\s>]+)", re.IGNORECASE).finditer(document_text)
        }
        found_missing = {m.group(1) for m in re.compile(r'data-chart="([^"]+)"').finditer(document_text)}
        found_img = {
            m.group(1).replace(".svg", "").replace(".png", "")
            for m in re.compile(
                r'<figure[^>]*class="chart"[^>]*>.*?<img[^>]*src="figs/([^"]+)"',
                re.DOTALL | re.IGNORECASE,
            ).finditer(document_text)
        }
        found = (found_comments | found_img) - found_missing
    else:
        found = {
            m.group(2)
            for m in re.compile(
                r"!\[([^\]]*)\]\((?:[\w.-]+\.)?figs/([^)\s]+?)(?:\.(?:svg|png))?\)", re.IGNORECASE
            ).finditer(document_text)
        }

    missing_required = sorted(required - found)
    return {
        "passed": len(missing_required) == 0,
        "missing_required": missing_required,
        "missing_optional": sorted(optional - found),
        "embedded": sorted(all_expected & found),
        "extra": sorted(found - all_expected),
        "all_expected": sorted(all_expected),
        "placeholders": sorted(found_missing) if scan_mode == "html" else [],
    }


def _img_to_data_uri(img_path: Path) -> Optional[str]:
    mime_by_ext = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".svg": "image/svg+xml",
        ".gif": "image/gif",
    }
    mime = mime_by_ext.get(img_path.suffix.lower())
    if mime is None:
        return None
    try:
        raw = img_path.read_bytes()
        if not raw:
            raise ValueError("image file is empty")
        suffix = img_path.suffix.lower()
        if suffix == ".png" and not raw.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("invalid PNG signature")
        if suffix in {".jpg", ".jpeg"} and not raw.startswith(b"\xff\xd8"):
            raise ValueError("invalid JPEG signature")
        if suffix == ".gif" and not raw.startswith((b"GIF87a", b"GIF89a")):
            raise ValueError("invalid GIF signature")
        if suffix == ".svg":
            root = ET.fromstring(raw)
            if root.tag.rsplit("}", 1)[-1].lower() != "svg":
                raise ValueError("root element is not <svg>")
        b64 = base64.b64encode(raw).decode("ascii")
        return f"data:{mime};base64,{b64}"
    except (OSError, ET.ParseError, ValueError) as exc:
        sys.stderr.write(f"[WARN] Failed to read image {img_path}: {exc}\n")
        return None


def _resolve_charts(md_text: str, figs_dir: str | Path, inline_svg: bool = True) -> str:
    figs_path = Path(figs_dir)
    is_zh = _has_cjk(md_text)

    def _replace_chart(match: re.Match) -> str:
        raw_alt = (match.group(1) or "").strip()
        alt_text = raw_alt or ("图表" if is_zh else "Chart")
        if is_zh and raw_alt and not _has_cjk(raw_alt):
            alt_text = "图表"
        stem = match.group(2)
        ext = match.group(3)

        candidates = [figs_path / f"{stem}.{ext}"] if ext else [figs_path / f"{stem}.svg", figs_path / f"{stem}.png"]
        img_path = next((c for c in candidates if c.exists()), None)

        if img_path is None:
            sys.stderr.write(f"[WARN] Chart not found: {stem} in {figs_dir}/\n")
            return (
                f'<div class="chart-missing" data-chart="{stem}" '
                f'style="border:1pt dashed red;padding:12pt;text-align:center;color:red;">'
                f"[CHART MISSING: {stem}]</div>"
            )

        if inline_svg and img_path.suffix.lower() == ".svg":
            try:
                svg_content = img_path.read_text(encoding="utf-8")
                root = ET.fromstring(svg_content)
                if root.tag.rsplit("}", 1)[-1].lower() != "svg":
                    raise ValueError("root element is not <svg>")
                svg_content = re.sub(r"<\?xml[^?]*\?>", "", svg_content, count=1)
                svg_content = re.sub(r"<!DOCTYPE[^>]*>", "", svg_content, count=1)
                svg_content = svg_content.replace("<svg", '<svg class="plot"', 1)
                return (
                    f"<!-- chart: {img_path.name} -->\n"
                    f'<figure class="chart">\n{svg_content}\n'
                    f"<figcaption>{alt_text}</figcaption>\n</figure>"
                )
            except Exception as exc:
                sys.stderr.write(f"[WARN] Failed to inline SVG {img_path}: {exc}\n")
                return (
                    f'<div class="chart-missing" data-chart="{stem}" '
                    f'style="border:1pt dashed red;padding:12pt;text-align:center;color:red;">'
                    f"[CHART EMBED FAILED: {stem}]</div>"
                )

        data_uri = _img_to_data_uri(img_path)
        if data_uri is None:
            return (
                f'<div class="chart-missing" data-chart="{stem}" '
                f'style="border:1pt dashed red;padding:12pt;text-align:center;color:red;">'
                f"[CHART EMBED FAILED: {stem}]</div>"
            )
        return (
            f"<!-- chart: {img_path.name} -->\n"
            f'<figure class="chart">\n'
            f'<img src="{data_uri}" alt="{alt_text}" />\n'
            f"<figcaption>{alt_text}</figcaption>\n</figure>"
        )

    return CHART_RE.sub(_replace_chart, md_text)


def _embed_local_img_tags(html_body: str, base_dir: Path | None) -> str:
    """Convert any remaining relative local <img src="..."> tags to base64 data URIs."""
    if base_dir is None:
        return html_body

    def _replace_src(match: re.Match) -> str:
        prefix, src, suffix = match.group(1), match.group(2), match.group(3)
        if src.startswith(("data:", "http://", "https://", "file://")):
            return match.group(0)
        cand = Path(src)
        if not cand.is_absolute():
            cand = (base_dir / cand).resolve()
        if cand.is_file():
            uri = _img_to_data_uri(cand)
            if uri:
                return f"{prefix}{uri}{suffix}"
        return match.group(0)

    return re.sub(r'(<img\b[^>]*\bsrc=")([^"]+)(")', _replace_src, html_body, flags=re.IGNORECASE)


def _wrap_figures(html_body: str) -> str:
    lines = html_body.split("\n")
    result = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if re.search(r"<img\s[^>]*>", line) and "<figure" not in line:
            caption_html = ""
            if i + 1 < len(lines):
                cap_m = CAPTION_RE.match(lines[i + 1].strip())
                if cap_m:
                    caption_html = f"\n<figcaption>{cap_m.group(1)}</figcaption>"
                    i += 1
            result.append(f'<figure class="chart">\n{line.strip()}{caption_html}\n</figure>')
        else:
            result.append(line)
        i += 1
    return "\n".join(result)


def _extract_kv(text: str, key: str) -> Optional[str]:
    patterns = [
        r"<strong>\s*" + key + r"\s*[:：]\s*([^<]+?)</strong>",
        r"<strong>\s*" + key + r"\s*[:：]?\s*</strong>\s*(.+?)(?=<strong>|<br|</p>)",
        r"\*\*\s*" + key + r"\s*[:：]?\s*\*\*\s*(.+?)(?:\s*\*\*|$|<br|</p)",
    ]
    for raw_pattern in patterns:
        m = re.search(raw_pattern, text, re.IGNORECASE | re.DOTALL)
        if m:
            value = re.sub(r"<[^>]+>", "", m.group(1).strip())
            value = re.sub(r"\*\*", "", value)
            return value.strip(" \t\r\n|")
    return None


def _extract_thesis(header_block: str) -> Optional[str]:
    paragraphs = re.findall(r"<p>(.*?)</p>", header_block, re.DOTALL)
    meta_keys = (
        "Rating", "Intrinsic", "Price", "Downside", "MoS",
        "评级", "当前价格", "每股内在价值", "上行空间", "下行空间",
        "目标区间", "估值日期", "复核时点", "主要方法",
    )
    candidates = []
    for p in paragraphs:
        clean = re.sub(r"\*\*", "", re.sub(r"<[^>]+>", "", p).strip())
        if any(k in clean for k in meta_keys):
            continue
        if len(clean) > 100:
            candidates.append(clean)
    return max(candidates, key=len) if candidates else None


def _rating_color_class(rating: str) -> str:
    rating_upper = rating.upper()
    if any(w in rating_upper for w in ("BUY", "ACCUMULATE", "OVERWEIGHT")):
        return "up"
    if any(w in rating_upper for w in ("SELL", "REDUCE", "UNDERWEIGHT")):
        return "down"
    return ""


def _style_rating_box(html_body: str) -> str:
    h2_match = re.search(r"<h2[ >]", html_body)
    if h2_match:
        cutoff = h2_match.start()
    else:
        para_matches = list(re.finditer(r"</p>", html_body))
        if len(para_matches) < 3:
            return html_body
        cutoff = para_matches[2].end()

    header_block = html_body[:cutoff]
    rest = html_body[cutoff:]
    h1_match = re.search(r"<h1[^>]*>(.*?)</h1>", header_block)
    company_name = h1_match.group(1) if h1_match else ""

    is_zh = _has_cjk(header_block)
    labels = {
        "rating": "评级" if is_zh else "Rating",
        "intrinsic": "每股内在价值" if is_zh else "Intrinsic Value",
        "price": "当前价格" if is_zh else "Price",
        "downside": "上行/目标" if is_zh else "Downside",
        "percentile": "价格分位" if is_zh else "Price %ile",
        "thesis": "投资要点" if is_zh else "Thesis",
    }

    rating = _extract_kv(header_block, "Rating") or _extract_kv(header_block, "评级")
    intrinsic = _extract_kv(header_block, "Intrinsic value") or _extract_kv(header_block, "每股内在价值")
    price = _extract_kv(header_block, "Price") or _extract_kv(header_block, "当前价格")
    downside = (
        _extract_kv(header_block, "Downside")
        or _extract_kv(header_block, "上行空间")
        or _extract_kv(header_block, "下行空间")
        or _extract_kv(header_block, "目标区间")
    )
    percentile = _extract_kv(header_block, "Price.*ile") or _extract_kv(header_block, "价格分位")

    box_parts = ['<div class="rating-box">']
    if company_name:
        box_parts.append(f'<p class="company-name">{company_name}</p>')
    box_parts.extend(['<hr class="divider">', '<div class="kv-grid">'])

    if rating:
        box_parts.append(f'<span class="kv-label">{labels["rating"]}</span>')
        box_parts.append(f'<span class="kv-value {_rating_color_class(rating)}">{rating}</span>')
    for key, val in (
        ("intrinsic", intrinsic),
        ("price", price),
        ("downside", downside),
        ("percentile", percentile),
    ):
        if val:
            box_parts.append(f'<span class="kv-label">{labels[key]}</span>')
            box_parts.append(f'<span class="kv-value">{val}</span>')

    box_parts.append("</div>")
    thesis = _extract_thesis(header_block)
    if thesis:
        box_parts.append(f'<p class="thesis-label">{labels["thesis"]}</p>')
        box_parts.append(f'<p class="thesis-text">{thesis}</p>')
    mos = _extract_kv(header_block, "MoS buy-band")
    if mos:
        box_parts.append(f'<p class="mos-band">{mos}</p>')
    box_parts.append("</div>")

    first_strong_p = re.search(r"<p><strong>\s*(?:Rating|评级).*?</strong>.*?</p>", header_block, re.DOTALL)
    if first_strong_p:
        header_block = header_block[:first_strong_p.start()] + header_block[first_strong_p.end():]

    return "\n".join(box_parts) + "\n" + header_block + rest


def _wrap_wide_tables(html_body: str) -> str:
    def _add_wide_class(match: re.Match) -> str:
        table_html = match.group(0)
        first_row = re.search(r"<tr>(.*?)</tr>", table_html, re.DOTALL)
        if first_row and len(re.findall(r"<t[dh]", first_row.group(1))) >= 4:
            return table_html.replace("<table>", '<table class="wide">', 1)
        return table_html

    return re.sub(r"<table>.*?</table>", _add_wide_class, html_body, flags=re.DOTALL)


def md_to_html(
    md_text: str,
    figs_dir: str | Path = "figs",
    inline_svg: bool = True,
    base_dir: Path | None = None,
) -> str:
    """Convert Markdown to HTML, resolving chart placeholders and base64-embedding local images."""
    import markdown

    resolved = _resolve_charts(md_text, figs_dir, inline_svg)
    html_body = markdown.markdown(resolved, extensions=MARKDOWN_EXTENSIONS)
    html_body = _embed_local_img_tags(html_body, base_dir)
    html_body = _wrap_figures(html_body)
    html_body = _style_rating_box(html_body)
    html_body = _wrap_wide_tables(html_body)
    return html_body


def _resolve_css(name: str) -> Optional[str]:
    style_key = name[:-4] if name.endswith(".css") else name
    filename = STYLE_CSS_MAP.get(style_key, f"{style_key}.css")

    if os.path.isfile(name):
        return Path(name).read_text(encoding="utf-8")
    local_path = Path("comms/templates") / filename
    if local_path.exists():
        return local_path.read_text(encoding="utf-8")
    bundled_path = ASSETS_DIR / filename
    if bundled_path.exists():
        return bundled_path.read_text(encoding="utf-8")
    return None


def load_css(style: str = DEFAULT_STYLE, cjk: bool = True, extra_css: Optional[str | Path] = None) -> str:
    """Load CSS from publishing/assets/*.css with optional CJK overrides and extra CSS."""
    css_parts = []
    main_css = _resolve_css(style)
    if main_css:
        css_parts.append(main_css)
    if cjk:
        cjk_css = _resolve_css("cjk-overrides")
        if cjk_css:
            css_parts.append(cjk_css)
    if extra_css:
        extra_path = Path(extra_css)
        if extra_path.exists():
            css_parts.append(extra_path.read_text(encoding="utf-8"))
    return "\n".join(css_parts)


def build_html_document(html_body: str, css: str, title: str = "Equity Research Report", lang: str = "en") -> str:
    lang_attr = f'lang="{lang}"' if lang else ""
    return (
        f"<!DOCTYPE html>\n<html {lang_attr}>\n<head>\n"
        f'<meta charset="utf-8">\n'
        f'<meta name="generator" content="analyst-collective/publishing">\n'
        f"<title>{title}</title>\n"
        f"<style>\n{css}\n</style>\n"
        f"</head>\n<body>\n{html_body}\n</body>\n</html>"
    )


def _inject_weasyprint_logo(html: str, logo: str | Path, logo_height_cm: float = 1.4) -> str:
    lp = Path(logo)
    if not lp.exists():
        return html
    logo_uri = _img_to_data_uri(lp)
    if logo_uri is None:
        return html
    top_margin_cm = max(2.6, logo_height_cm + 1.4)
    inject_css = (
        ".report-logo{position:running(logoRun);}"
        f"@page{{margin-top:{top_margin_cm}cm;@top-left{{content:element(logoRun);}}}}"
    )
    logo_div = f'<div class="report-logo"><img src="{logo_uri}" style="height:{logo_height_cm}cm;width:auto;"></div>'
    if "</style>" in html:
        html = html.replace("</style>", inject_css + "</style>", 1)
    if "<body>" in html:
        html = html.replace("<body>", "<body>" + logo_div, 1)
    return html


def render_weasyprint(
    html: str,
    pdf_path: str | Path,
    logo: Optional[str | Path] = None,
    logo_height_cm: float = 1.4,
) -> Optional[str]:
    """Render HTML to PDF using WeasyPrint."""
    _ensure_macos_weasyprint_lib_path()
    try:
        from weasyprint import HTML
        if logo:
            html = _inject_weasyprint_logo(html, logo, logo_height_cm)
        HTML(string=html).write_pdf(str(pdf_path))
        return str(pdf_path)
    except Exception:
        return None


def render_playwright(
    html: str,
    pdf_path: str | Path,
    logo: Optional[str | Path] = None,
    logo_height_cm: float = 1.4,
) -> Optional[str]:
    """Render HTML to PDF using Playwright headless Chromium."""
    import asyncio

    logo_uri = _img_to_data_uri(Path(logo)) if logo and Path(logo).exists() else None

    async def _render() -> Optional[str]:
        try:
            from playwright.async_api import async_playwright
        except ImportError:
            return None
        async with async_playwright() as p:
            try:
                browser = await p.chromium.launch()
            except Exception:
                return None
            page = await browser.new_page()
            await page.set_content(html, wait_until="networkidle")
            pdf_kwargs: dict = {
                "path": str(pdf_path),
                "format": "A4",
                "margin": {"top": "2.2cm", "bottom": "2.4cm", "left": "2.4cm", "right": "2.4cm"},
                "print_background": True,
                "display_header_footer": False,
            }
            if logo_uri:
                top_margin_cm = max(2.5, logo_height_cm + 1.4)
                pdf_kwargs["margin"]["top"] = f"{top_margin_cm}cm"
                pdf_kwargs["display_header_footer"] = True
                pdf_kwargs["header_template"] = (
                    '<div style="width:100%;margin:0;padding:0 0 0 1.0cm;-webkit-print-color-adjust:exact;">'
                    f'<img src="{logo_uri}" style="height:{logo_height_cm}cm;width:auto;" /></div>'
                )
                pdf_kwargs["footer_template"] = (
                    '<div style="width:100%;font-size:8px;color:#999;text-align:center;font-family:Georgia,serif;">'
                    '— <span class="pageNumber"></span> —</div>'
                )
            await page.pdf(**pdf_kwargs)
            await browser.close()
        return str(pdf_path)

    try:
        return asyncio.run(_render())
    except Exception:
        return None


def render_pandoc_weasyprint(md_path: str | Path, pdf_path: str | Path, css: str, toc: bool = False) -> Optional[str]:
    """Render Markdown to PDF via Pandoc + WeasyPrint CLI."""
    css_path = Path(str(pdf_path).replace(".pdf", "_temp.css"))
    css_path.write_text(css, encoding="utf-8")
    cmd = [
        "pandoc", str(md_path), "--pdf-engine=weasyprint",
        "-f", "markdown+pipe_tables+footnotes", "-o", str(pdf_path),
        "--css", str(css_path), "--metadata", "title=Equity Research Report",
    ]
    if toc:
        cmd.insert(2, "--toc")
    try:
        _ensure_macos_weasyprint_lib_path()
        subprocess.run(cmd, check=True, timeout=180, capture_output=True)
        return str(pdf_path)
    except Exception:
        return None
    finally:
        if css_path.exists():
            css_path.unlink()


def render_chrome_headless(html: str, pdf_path: str | Path) -> Optional[str]:
    """Render HTML to PDF using headless Chrome/Chromium binary if installed."""
    chrome = _find_chrome_binary()
    if not chrome:
        return None
    html_tmp = Path(pdf_path).with_suffix(".tmp.html")
    try:
        html_tmp.write_text(html, encoding="utf-8")
        subprocess.run(
            [
                chrome, "--headless", "--disable-gpu", "--no-sandbox",
                "--no-pdf-header-footer", f"--print-to-pdf={Path(pdf_path).resolve()}",
                html_tmp.resolve().as_uri(),
            ],
            check=True, timeout=60, capture_output=True,
        )
        return str(pdf_path) if Path(pdf_path).is_file() else None
    except Exception:
        return None
    finally:
        if html_tmp.exists():
            html_tmp.unlink()


def _render_with_fallback(
    md_path_abs: Path,
    pdf_path: str | Path,
    html_doc: str,
    css: str,
    *,
    toc: bool = False,
    start_from: Optional[str] = None,
    logo: Optional[str | Path] = None,
    logo_height_cm: float = 1.4,
) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Return (pdf_path_or_None, used_engine_or_None, fallback_html_path_or_None)."""
    chain = list(ENGINE_CHAIN)
    if start_from and start_from in chain:
        chain = chain[chain.index(start_from):]

    fallback_html: Optional[str] = None
    for engine_name in chain:
        if logo and engine_name == "pandoc-weasyprint":
            continue
        result = None
        if engine_name == "weasyprint":
            result = render_weasyprint(html_doc, pdf_path, logo=logo, logo_height_cm=logo_height_cm + 0.25)
        elif engine_name == "playwright":
            result = render_playwright(html_doc, pdf_path, logo=logo, logo_height_cm=logo_height_cm)
        elif engine_name == "pandoc-weasyprint":
            result = render_pandoc_weasyprint(md_path_abs, pdf_path, css, toc=toc)
        elif engine_name == "chrome-headless":
            result = render_chrome_headless(html_doc, pdf_path)
        elif engine_name == "pandoc-only":
            html_out_path = str(Path(pdf_path).with_suffix(".html"))
            try:
                subprocess.run(
                    ["pandoc", str(md_path_abs), "--standalone", "--embed-resources", "-o", html_out_path],
                    check=True, capture_output=True, timeout=60,
                )
                fallback_html = html_out_path
            except Exception:
                pass
        if result and verify_pdf(result)["all_checks_pass"]:
            return result, engine_name, fallback_html
    return None, None, fallback_html


def verify_pdf(pdf_path: str | Path, max_size_mb: float = 5.0) -> dict:
    """Verify PDF file existence, non-empty size, %PDF- header, and size limit."""
    p = Path(pdf_path)
    result = {
        "pdf_path": str(p),
        "exists": False,
        "nonempty": False,
        "signature_ok": False,
        "size_bytes": 0,
        "size_mb": 0.0,
        "size_ok": False,
        "all_checks_pass": False,
    }
    if not p.exists():
        return result
    size_bytes = p.stat().st_size
    size_mb = size_bytes / (1024 * 1024)
    try:
        sig_ok = p.read_bytes()[:5] == b"%PDF-"
    except OSError:
        sig_ok = False
    nonempty = size_bytes > 0
    size_ok = nonempty and size_mb <= max_size_mb
    result.update({
        "exists": True,
        "nonempty": nonempty,
        "signature_ok": sig_ok,
        "size_bytes": size_bytes,
        "size_mb": size_mb,
        "size_ok": size_ok,
        "all_checks_pass": nonempty and sig_ok and size_ok,
    })
    return result


def render_pdf_previews(
    pdf_path: str | Path,
    n_pages: int = 3,
    dpi: int = 110,
    previews_dir: Path | None = None,
) -> list[str]:
    """Render first *n_pages* of *pdf_path* to ``previews/page_*.png``."""
    try:
        import fitz  # PyMuPDF
    except ImportError:
        return []
    out_dir = previews_dir or (Path(pdf_path).parent / "previews")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_paths: list[str] = []
    try:
        doc = fitz.open(str(pdf_path))
        for i in range(min(n_pages, len(doc))):
            pix = doc[i].get_pixmap(dpi=dpi)
            out = out_dir / f"page_{i + 1}.png"
            pix.save(str(out))
            out_paths.append(str(out))
        doc.close()
    except Exception as exc:
        sys.stderr.write(f"[WARN] Preview rendering failed: {exc}\n")
    return out_paths


def _extract_title(md_text: str) -> Optional[str]:
    m = re.search(r"^#\s+(.+)$", md_text[:2000], re.MULTILINE)
    return m.group(1).strip() if m else None


def render_report_pdf(
    report_path: Path,
    out_pdf: Path,
    *,
    chart_index: Path | None = None,
    style: str = "professional",
    lang: str = "zh",
    cjk: bool = True,
    logo: Path | None = None,
    logo_height: float = 1.4,
    verify_visual: bool = False,
    figs_dir: Path | str = "figs",
    inline_svg: bool = True,
    toc: bool = False,
    html_out: Path | None = None,
    extra_css: Path | str | None = None,
    engine: str = "auto",
) -> dict:
    """Render Markdown report to PDF and return a structured status dict."""
    md_path_abs = Path(report_path).resolve()
    pdf_out = Path(out_pdf)
    if not md_path_abs.exists():
        return {
            "status": "FAIL",
            "ok": False,
            "engine": None,
            "engine_available": False,
            "pdf_path": None,
            "html_path": None,
            "previews": [],
            "chart_coverage": None,
            "verification": None,
            "error": f"Report not found: {report_path}",
        }

    figs_path = Path(figs_dir)
    if not figs_path.is_absolute():
        figs_path = (md_path_abs.parent / figs_path).resolve()
        if not figs_path.exists() and str(figs_dir) == "figs":
            # Support freeport.figs-style sibling folder when default figs/ absent
            alt = md_path_abs.parent / "freeport.figs"
            if alt.exists():
                figs_path = alt

    md_text = md_path_abs.read_text(encoding="utf-8")
    if cjk and _lang_requires_cjk(lang) and _has_cjk(md_text):
        if not _detect_cjk_fonts():
            return {
                "status": "FAIL",
                "ok": False,
                "engine": None,
                "engine_available": False,
                "pdf_path": None,
                "html_path": None,
                "previews": [],
                "chart_coverage": None,
                "verification": None,
                "error": "CJK rendering requested for CJK text, but no CJK font was detected.",
            }

    html_body = md_to_html(md_text, figs_path, inline_svg=inline_svg, base_dir=md_path_abs.parent)
    css = load_css(style, cjk=cjk, extra_css=extra_css)
    title = _extract_title(md_text) or "Equity Research Report"
    html_doc = build_html_document(html_body, css, title=title, lang=lang)

    written_html: Optional[str] = None
    if html_out is not None:
        html_out_path = Path(html_out)
        html_out_path.parent.mkdir(parents=True, exist_ok=True)
        html_out_path.write_text(html_doc, encoding="utf-8")
        written_html = str(html_out_path)

    coverage_result: Optional[dict] = None
    if chart_index is not None:
        ci = load_chart_index(chart_index)
        if not ci.get("valid") or not (ci["required"] or ci["optional"]):
            return {
                "status": "FAIL",
                "ok": False,
                "engine": None,
                "engine_available": False,
                "pdf_path": None,
                "html_path": written_html,
                "html_length": len(html_doc),
                "css_length": len(css),
                "previews": [],
                "chart_coverage": ci,
                "verification": None,
                "error": "Chart index is missing, invalid, or declares no expected charts.",
            }
        coverage_result = verify_chart_coverage(ci, html_body, scan_mode="html")
        if not coverage_result["passed"]:
            return {
                "status": "FAIL",
                "ok": False,
                "engine": None,
                "engine_available": False,
                "pdf_path": None,
                "html_path": written_html,
                "html_length": len(html_doc),
                "css_length": len(css),
                "previews": [],
                "chart_coverage": coverage_result,
                "verification": None,
                "error": f"Required charts missing: {', '.join(coverage_result['missing_required'])}",
            }

    detected = detect_engine() if engine == "auto" else engine
    if detected is None:
        return {
            "status": "ENGINE_UNAVAILABLE",
            "ok": False,
            "engine": None,
            "engine_available": False,
            "pdf_path": None,
            "html_path": written_html,
            "html_length": len(html_doc),
            "css_length": len(css),
            "previews": [],
            "chart_coverage": coverage_result,
            "verification": None,
            "error": "No PDF rendering engine available (weasyprint/playwright/chrome/pandoc missing).",
        }

    pdf_out.parent.mkdir(parents=True, exist_ok=True)
    rendered_pdf, used_engine, fallback_html = _render_with_fallback(
        md_path_abs,
        pdf_out,
        html_doc,
        css,
        toc=toc,
        start_from=None if engine == "auto" else engine,
        logo=logo,
        logo_height_cm=logo_height,
    )
    if fallback_html and written_html is None:
        written_html = fallback_html

    if not rendered_pdf:
        return {
            "status": "ENGINE_UNAVAILABLE",
            "ok": False,
            "engine": detected,
            "engine_available": False,
            "pdf_path": None,
            "html_path": written_html,
            "html_length": len(html_doc),
            "css_length": len(css),
            "previews": [],
            "chart_coverage": coverage_result,
            "verification": None,
            "error": f"PDF binary engine unavailable or failed (detected={detected}); no PDF written.",
        }

    verification = verify_pdf(rendered_pdf)
    if not verification["all_checks_pass"]:
        return {
            "status": "FAIL",
            "ok": False,
            "engine": used_engine,
            "engine_available": True,
            "pdf_path": rendered_pdf,
            "html_path": written_html,
            "html_length": len(html_doc),
            "css_length": len(css),
            "previews": [],
            "chart_coverage": coverage_result,
            "verification": verification,
            "error": "Generated PDF failed verification checks.",
        }

    previews: list[str] = []
    if verify_visual:
        previews = render_pdf_previews(rendered_pdf, n_pages=3, previews_dir=pdf_out.parent / "previews")

    return {
        "status": "PASS",
        "ok": True,
        "engine": used_engine,
        "engine_available": True,
        "pdf_path": rendered_pdf,
        "html_path": written_html,
        "html_length": len(html_doc),
        "css_length": len(css),
        "previews": previews,
        "chart_coverage": coverage_result,
        "verification": verification,
        "error": None,
    }
