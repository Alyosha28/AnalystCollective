"""Tests for analyst_collective.publishing.pdf — the PDF generation pipeline."""

from __future__ import annotations

import struct
import zlib
from pathlib import Path
from unittest.mock import MagicMock, patch

from analyst_collective.charts import cjk_fonts
from analyst_collective.publishing.pdf import (
    _detect_cjk_fonts,
    _extract_kv,
    _img_to_data_uri,
    _render_with_fallback,
    _resolve_charts,
    _style_rating_box,
    build_html_document,
    md_to_html,
    verify_chart_coverage,
    verify_pdf,
)


class TestResolveCharts:
    """Chart placeholder resolution: ![](figs/stem) -> SVG / PNG / placeholder."""

    def test_svg_found_inlines_content(self, mock_chart_figs: Path):
        md_input = "![Monte Carlo](figs/MU_montecarlo)"
        result = _resolve_charts(md_input, str(mock_chart_figs), inline_svg=True)

        assert '<figure class="chart">' in result
        assert '<svg class="plot"' in result
        assert '<!-- chart: MU_montecarlo.svg -->' in result
        assert '<figcaption>Monte Carlo</figcaption>' in result
        assert '<?xml' not in result
        assert '<!DOCTYPE' not in result

    def test_png_fallback_when_svg_missing(self, tmp_path: Path):
        figs_dir = tmp_path / "figs_png_only"
        figs_dir.mkdir()

        def _chunk(t, d):
            c = t + d
            return struct.pack(">I", len(d)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

        ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
        png = (
            b"\x89PNG\r\n\x1a\n"
            + _chunk(b"IHDR", ihdr)
            + _chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00\x00"))
            + _chunk(b"IEND", b"")
        )
        (figs_dir / "TEST_fallback.png").write_bytes(png)

        md_input = "![Fallback](figs/TEST_fallback)"
        result = _resolve_charts(md_input, str(figs_dir), inline_svg=False)

        assert '<img' in result
        assert 'data:image/png;base64,' in result
        assert '<figure' in result

    def test_missing_both_returns_placeholder_with_warning(self, mock_chart_figs_empty: Path):
        md_input = "![Missing](figs/TEST_nonexistent)"
        stem = "TEST_nonexistent"

        with patch("sys.stderr.write") as mock_stderr:
            result = _resolve_charts(md_input, str(mock_chart_figs_empty), inline_svg=True)

        assert 'chart-missing' in result
        assert f'data-chart="{stem}"' in result
        assert 'CHART MISSING' in result.upper()
        mock_stderr.assert_called()
        stderr_calls = "".join(str(c[0][0]) if c[0] else "" for c in mock_stderr.call_args_list)
        assert stem in stderr_calls


class TestExtractKV:
    """Key-value extraction from report header markdown."""

    def test_simple_rating_extraction(self):
        text = "**Rating:** REDUCE / SELL"
        result = _extract_kv(text, "Rating")
        assert result is not None
        assert "REDUCE" in result.upper()
        assert "SELL" in result.upper()

    def test_multiline_header_extracts_all_keys(self):
        header = (
            "# MU Corporation\n\n"
            "**Rating:** REDUCE / SELL\n\n"
            "**Intrinsic value:** ~$632 / share\n\n"
            "**Price:** $1,134.00 (2026-06-27)\n\n"
            "**Downside:** ~44% to intrinsic value\n\n"
            "**Price %ile:** 95th\n\n"
        )
        rating = _extract_kv(header, "Rating")
        intrinsic = _extract_kv(header, "Intrinsic value")
        price = _extract_kv(header, "Price")
        downside = _extract_kv(header, "Downside")
        percentile = _extract_kv(header, "Price.*ile")

        assert rating is not None and "REDUCE" in rating.upper()
        assert intrinsic is not None and "632" in intrinsic
        assert price is not None and "1,134" in price
        assert downside is not None
        assert percentile is not None and "95" in percentile


class TestStyleRatingBox:
    """Rating box HTML structure — the styled header block on page 1."""

    def test_rating_box_contains_structural_elements(self, html_with_rating: str):
        result = _style_rating_box(html_with_rating)

        assert '<div class="rating-box">' in result
        assert 'kv-grid' in result
        assert 'MU Corporation' in result
        h2_pos = result.find('<h2>')
        rating_pos = result.find('rating-box')
        assert h2_pos >= 0 and rating_pos >= 0 and rating_pos < h2_pos


class TestCJKFontDetection:
    """CJK font availability detection for PDF rendering."""

    def test_fonts_found_via_fc_list(self):
        with patch.object(cjk_fonts, "_detect_via_matplotlib", return_value=[]), \
             patch.object(cjk_fonts, "_detect_via_filesystem", return_value=[]), \
             patch("analyst_collective.charts.cjk_fonts.subprocess.run") as mock_run:
            mock_result = MagicMock()
            mock_result.returncode = 0
            mock_result.stdout = (
                "Noto Sans CJK SC\n"
                "Noto Serif CJK SC\n"
                "Source Han Sans SC\n"
            )
            mock_result.stderr = ""
            mock_run.return_value = mock_result

            fonts = _detect_cjk_fonts()

        assert len(fonts) > 0
        assert any("Noto" in f or "CJK" in f or "Source Han" in f for f in fonts)

    def test_fonts_missing_returns_empty_list(self):
        with patch.object(cjk_fonts, "_detect_via_matplotlib", return_value=[]), \
             patch.object(cjk_fonts, "_detect_via_fc_list", return_value=[]), \
             patch.object(cjk_fonts, "_detect_via_filesystem", return_value=[]):
            fonts = _detect_cjk_fonts()

        assert fonts == []


class TestVerifyChartCoverage:
    """Cross-reference chart-index.json against embedded document references."""

    def test_all_required_present_passes(self, sample_chart_index: dict):
        html_body = (
            "<!-- chart: MU_montecarlo.svg -->\n"
            "<!-- chart: MU_football.svg -->\n"
            "<!-- chart: MU_breakeven.svg -->\n"
            "<!-- chart: MU_terminal.svg -->\n"
            '<figure class="chart">...</figure>'
        )
        result = verify_chart_coverage(sample_chart_index, html_body, scan_mode="html")

        assert result["passed"] is True
        assert result["missing_required"] == []
        assert {"MU_montecarlo", "MU_football", "MU_breakeven"} <= set(result["embedded"])
        assert "MU_tornado" in result["missing_optional"]

    def test_missing_required_returns_fail(self):
        chart_index = {
            "ticker": "NVDA",
            "required": ["NVDA_montecarlo", "NVDA_breakeven", "NVDA_terminal"],
            "optional": [],
        }
        html_body = "<!-- chart: NVDA_montecarlo.svg -->\n<p>Content.</p>"
        result = verify_chart_coverage(chart_index, html_body, scan_mode="html")

        assert result["passed"] is False
        assert "NVDA_breakeven" in result["missing_required"]
        assert "NVDA_terminal" in result["missing_required"]
        assert "NVDA_montecarlo" in result["embedded"]


class TestFallbackChain:
    """Render engine fallback chain: try engines in priority order."""

    def test_weasyprint_fails_playwright_is_tried(self, tmp_path: Path):
        md_path = tmp_path / "dummy.md"
        md_path.write_text("# Test\n\nContent.\n", encoding="utf-8")
        pdf_path = str(tmp_path / "out.pdf")
        html_doc = "<html><body>Test</body></html>"
        css = "body { font-family: serif; }"

        def _fake_playwright(html_arg, out_arg, **kwargs):
            del html_arg, kwargs
            Path(out_arg).write_bytes(b"%PDF-1.4\n%%EOF\n")
            return out_arg

        with patch("analyst_collective.publishing.pdf.render_weasyprint", return_value=None) as mock_weasy, \
             patch("analyst_collective.publishing.pdf.render_playwright", side_effect=_fake_playwright) as mock_play, \
             patch("analyst_collective.publishing.pdf.render_pandoc_weasyprint", return_value=None) as mock_pandoc, \
             patch("analyst_collective.publishing.pdf.render_chrome_headless", return_value=None):
            result, used_engine, _ = _render_with_fallback(
                md_path, pdf_path, html_doc, css, toc=False
            )

        mock_weasy.assert_called_once_with(html_doc, pdf_path, logo=None, logo_height_cm=1.65)
        mock_play.assert_called_once_with(html_doc, pdf_path, logo=None, logo_height_cm=1.4)
        mock_pandoc.assert_not_called()
        assert result == pdf_path
        assert used_engine == "playwright"

    def test_all_engines_fail_returns_none(self, tmp_path: Path):
        md_path = tmp_path / "dummy.md"
        md_path.write_text("# Test\n", encoding="utf-8")
        pdf_path = str(tmp_path / "out.pdf")

        with patch("analyst_collective.publishing.pdf.render_weasyprint", return_value=None), \
             patch("analyst_collective.publishing.pdf.render_playwright", return_value=None), \
             patch("analyst_collective.publishing.pdf.render_pandoc_weasyprint", return_value=None), \
             patch("analyst_collective.publishing.pdf.render_chrome_headless", return_value=None), \
             patch("subprocess.run", side_effect=FileNotFoundError):
            result, used_engine, fallback_html = _render_with_fallback(
                md_path, pdf_path, "<html>Test</html>", "", toc=False
            )

        assert result is None
        assert used_engine is None
        assert fallback_html is None


class TestBase64ImageEmbedding:
    """Base64 data-URI embedding and validation for local images/SVGs."""

    def test_svg_base64_embedding_when_no_inline_svg(self, mock_chart_figs: Path):
        md_input = "![Monte Carlo](figs/MU_montecarlo)"
        result = _resolve_charts(md_input, str(mock_chart_figs), inline_svg=False)
        assert "data:image/svg+xml;base64," in result
        assert "<!-- chart: MU_montecarlo.svg -->" in result

    def test_corrupt_image_returns_none_data_uri(self, tmp_path: Path):
        bad_png = tmp_path / "bad.png"
        bad_png.write_bytes(b"not a png")
        assert _img_to_data_uri(bad_png) is None


class TestIntegration:
    """End-to-end integration: markdown through to HTML generation."""

    def test_minimal_render_produces_html_body(
        self, tmp_path: Path, minimal_report_md: str, mock_chart_figs: Path,
    ):
        html_body = md_to_html(minimal_report_md, str(mock_chart_figs), inline_svg=True)

        assert len(html_body) > 0
        assert '<div class="rating-box">' in html_body
        assert '<svg class="plot"' in html_body
        assert '<figure' in html_body
        assert '<li>' in html_body
        assert '<h1' in html_body
        assert '<h2' in html_body

        html_doc = build_html_document(html_body, "body{}", title="Test")
        assert '<!DOCTYPE html>' in html_doc
        assert '<html' in html_doc
        assert '<body>' in html_doc
        assert '</body>' in html_doc
        assert '</html>' in html_doc

        pdf_path = tmp_path / "out.pdf"
        pdf_path.write_bytes(b"%PDF-1.4\n")
        assert verify_pdf(str(pdf_path))["exists"] is True
