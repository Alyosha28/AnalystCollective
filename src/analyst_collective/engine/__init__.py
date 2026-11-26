"""Valuation and financial math engine for AnalystCollective."""

from __future__ import annotations

from .inputs import (
    Segment,
    ValuationInputs,
    build_declining_growth,
    inputs_from_dict,
    load_inputs,
    validate_assumptions,
    validate_data,
    validate_file,
)
from .runner import run_valuation_suite

__all__ = [
    "Segment",
    "ValuationInputs",
    "build_declining_growth",
    "inputs_from_dict",
    "load_inputs",
    "validate_assumptions",
    "validate_data",
    "validate_file",
    "run_valuation_suite",
]
