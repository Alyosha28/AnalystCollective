"""Comparable-company implied-value chart.

Consumes the JSON emitted by ``scripts/comps.py --json``. Comparable-company
point estimates are not sensitivity drivers, so they must not be presented as
a tornado chart.
"""

from __future__ import annotations

import math

import matplotlib.pyplot as plt

from .chart_utils import get_palette, save_fig, style_ax


def _numeric_implied_values(data: dict) -> list[tuple[str, float]]:
    implied = data.get("implied")
    if not isinstance(implied, dict):
        raise ValueError("comps chart requires an 'implied' object")
    values = []
    for label, raw_value in implied.items():
        if isinstance(raw_value, bool) or not isinstance(raw_value, (int, float)):
            continue
        value = float(raw_value)
        if math.isfinite(value):
            values.append((str(label), value))
    if not values:
        raise ValueError("comps chart requires at least one numeric implied value")
    return sorted(values, key=lambda item: item[1])


def render(data: dict, out_dir: str, *, name: str = "comps",
           theme: dict | None = None, lang: str = "en-US") -> list[str]:
    """Render peer-multiple implied values as a horizontal dot plot."""
    del lang  # Labels are supplied by the engine output.
    palette = get_palette(theme)
    values = _numeric_implied_values(data)
    labels = [label for label, _ in values]
    points = [value for _, value in values]
    ys = list(range(len(values)))

    dpi = (theme or {}).get("figure", {}).get("dpi", 300)
    fig_w = (theme or {}).get("figure", {}).get("default_width", 7.0)
    fig_h = max(
        (theme or {}).get("figure", {}).get("default_height", 4.2),
        1.8 + 0.45 * len(values),
    )
    fig, ax = plt.subplots(figsize=(fig_w, fig_h))

    ax.hlines(ys, 0, points, color=palette["grid"], linewidth=1.2)
    ax.scatter(points, ys, s=55, color=palette["accent"], zorder=3)
    for y, value in zip(ys, points):
        ax.annotate(
            f"{value:,.2f}", (value, y), xytext=(6, 0),
            textcoords="offset points", va="center", fontsize=8.5,
            color=palette["ink"],
        )

    price = data.get("price")
    if isinstance(price, (int, float)) and not isinstance(price, bool) \
            and math.isfinite(float(price)):
        ax.axvline(
            float(price), color=palette["down"], linewidth=1.6,
            linestyle="--", label=f"Market price {float(price):,.2f}",
        )
        ax.legend(frameon=False, fontsize=8.5, loc="lower right")

    ax.set_yticks(ys)
    ax.set_yticklabels(labels, fontsize=9, color=palette["ink"])
    ax.set_xlim(left=0)
    style_ax(
        ax, theme=theme,
        title="Comparable-Company Implied Values",
        xlabel="Implied equity value per share",
    )
    ax.grid(axis="y", visible=False)
    return save_fig(fig, out_dir, name, dpi=dpi)
