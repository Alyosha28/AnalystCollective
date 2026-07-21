"""Shareholder-capturable strategic-value bridge chart."""

from __future__ import annotations

from .chart_waterfall import render as render_waterfall


def render(data: dict, out_dir: str, *, name: str = "strategic_value_bridge",
           theme: dict | None = None, lang: str = "en-US") -> list[str]:
    """Render only the shareholder-capturable bridge from strategic-value JSON.

    ``scripts/strategic_value.py`` deliberately places national externalities
    outside ``chart.steps``. Reusing the normal waterfall renderer therefore
    preserves the separation between shareholder value and public externality.
    """
    chart_data = data.get("chart", data)
    if not isinstance(chart_data, dict) or not isinstance(
        chart_data.get("steps"), list
    ):
        raise ValueError(
            "strategic-value bridge requires a chart.steps array"
        )
    return render_waterfall(
        chart_data, out_dir, name=name, theme=theme, lang=lang
    )
