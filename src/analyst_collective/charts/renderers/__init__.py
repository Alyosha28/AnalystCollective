"""Chart renderers registry using standard Python relative imports."""

from __future__ import annotations

import matplotlib
matplotlib.use("Agg")

from .chart_breakeven import render as render_breakeven
from .chart_capex_cycle import render as render_capex_cycle
from .chart_comps import render as render_comps
from .chart_football import render as render_football
from .chart_montecarlo import render as render_montecarlo
from .chart_price_vs_value import render as render_price_vs_value
from .chart_revenue_traj import render as render_revenue_traj
from .chart_risk_matrix import render as render_risk_matrix
from .chart_roic_spread import render as render_roic_spread
from .chart_scenarios import render as render_scenarios
from .chart_strategic_value_bridge import render as render_strategic_value_bridge
from .chart_terminal import render as render_terminal
from .chart_tornado import render as render_tornado
from .chart_waterfall import render as render_waterfall

KINDS = {
    "montecarlo": render_montecarlo,
    "football": render_football,
    "comps": render_comps,
    "breakeven": render_breakeven,
    "tornado": render_tornado,
    "terminal": render_terminal,
    "revenue_traj": render_revenue_traj,
    "roic_spread": render_roic_spread,
    "scenarios": render_scenarios,
    "price_vs_value": render_price_vs_value,
    "waterfall": render_waterfall,
    "strategic_value_bridge": render_strategic_value_bridge,
    "capex_cycle": render_capex_cycle,
    "risk_matrix": render_risk_matrix,
}

__all__ = [
    "KINDS",
    "render_montecarlo",
    "render_football",
    "render_comps",
    "render_breakeven",
    "render_tornado",
    "render_terminal",
    "render_revenue_traj",
    "render_roic_spread",
    "render_scenarios",
    "render_price_vs_value",
    "render_waterfall",
    "render_strategic_value_bridge",
    "render_capex_cycle",
    "render_risk_matrix",
]
