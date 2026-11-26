"""Shared utilities for chart rendering."""

from __future__ import annotations

import os
from pathlib import Path

import matplotlib.pyplot as plt

_DEFAULT_PALETTE = {
    "ink": "#1A1A1A",
    "muted": "#6B7280",
    "grid": "#D1D5DB",
    "accent": "#002D72",
    "accent_light": "#4A7AB5",
    "up": "#0E6E4D",
    "down": "#CC0000",
    "band": "#F3F4F6",
    "surface": "#FFFFFF",
}


def get_palette(theme: dict | None = None) -> dict[str, str]:
    """Return the active palette from theme, or defaults."""
    if theme is None:
        return dict(_DEFAULT_PALETTE)
    return theme.get("palette", _DEFAULT_PALETTE)


def _resolve_color(palette: dict[str, str], key: str, fallback: str | None = None) -> str:
    """Resolve a named colour from the palette dict."""
    if isinstance(key, str) and key in palette:
        return palette[key]
    return key if fallback is None else fallback


def style_ax(
    ax,
    theme: dict | None = None,
    title: str | None = None,
    xlabel: str | None = None,
    ylabel: str | None = None,
    subtitle: str | None = None,
    source: str | None = None,
) -> None:
    """Apply consistent styling to an axes."""
    palette = get_palette(theme)
    cd = (theme or {}).get("chart_defaults", {})

    title_fs = cd.get("title_fontsize", 10)
    title_fw = cd.get("title_fontweight", "bold")
    title_loc = cd.get("title_loc", "left")
    title_pad = cd.get("title_pad", 10)
    subtitle_fs = cd.get("subtitle_fontsize", 7.5)
    subtitle_c = _resolve_color(palette, cd.get("subtitle_color", palette["muted"]))
    source_fs = cd.get("source_fontsize", 6.5)

    ink = palette["ink"]
    muted = palette["muted"]
    grid = palette["grid"]

    ax.set_title(
        title, color=ink, fontsize=title_fs, fontweight=title_fw,
        loc=title_loc, pad=title_pad,
    )
    if xlabel:
        ax.set_xlabel(xlabel, color=muted, fontsize=9)
    if ylabel:
        ax.set_ylabel(ylabel, color=muted, fontsize=9)

    if subtitle:
        ax.text(
            0, 1.01, subtitle, transform=ax.transAxes,
            fontsize=subtitle_fs, color=subtitle_c, va="bottom", ha="left",
        )

    if source:
        ax.text(
            0, -0.10, source, transform=ax.transAxes,
            fontsize=source_fs, color=muted, va="top", ha="left",
        )

    ax.tick_params(colors=muted, labelsize=8)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    for spine in ("left", "bottom"):
        ax.spines[spine].set_color(grid)
        ax.spines[spine].set_linewidth(0.8)
    ax.grid(axis="both", color=grid, linewidth=0.6, alpha=0.7)
    ax.set_axisbelow(True)


def save_fig(fig, out_dir: str | Path, name: str, dpi: int | None = None) -> list[str]:
    """Save figure as SVG and PNG, then close."""
    if dpi is None:
        dpi = 300
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    svg_path = os.path.join(str(out_path), f"{name}.svg")
    png_path = os.path.join(str(out_path), f"{name}.png")
    fig.savefig(svg_path, bbox_inches="tight", facecolor="white")
    fig.savefig(png_path, dpi=dpi, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return [svg_path, png_path]


def add_source_footnote(fig, theme: dict | None = None, text: str = "Source: DCF valuation engine") -> None:
    """Add a source footnote to the figure."""
    palette = get_palette(theme)
    cd = (theme or {}).get("chart_defaults", {})
    fs = cd.get("source_fontsize", 6.5)
    fig.text(
        0.01, 0.005, text, fontsize=fs, color=palette["muted"],
        ha="left", va="bottom",
    )


def format_currency(value: float, decimals: int = 0) -> str:
    """Format a number as a human-readable currency string."""
    if abs(value) >= 1e12:
        return f"${value / 1e12:,.{decimals}f}T"
    if abs(value) >= 1e9:
        return f"${value / 1e9:,.{decimals}f}B"
    if abs(value) >= 1e6:
        return f"${value / 1e6:,.{decimals}f}M"
    return f"${value:,.{decimals}f}"
