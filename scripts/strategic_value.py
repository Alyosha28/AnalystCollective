"""Strategic-value bridge for equity research reports.

This module keeps two ledgers separate:

1. shareholder value that can enter the share-price target; and
2. national/social externality value that can be disclosed only outside the
   target price.

Shareholder-capturable strategic value must pass through cash flow, capital
cost, option value, or shareholder distributions. National externalities can be
quantified only with a standalone avoided-loss, replacement-cost, tail-insurance,
or shadow-price model.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


Component = dict[str, Any]
EPSILON = 1e-9
EXTERNALITY_MODEL_METHODS = {
    "unquantified",
    "avoided_loss",
    "replacement_cost",
    "tail_insurance",
    "shadow_price",
    "composite",
}


def _as_float(value: Any, field: str) -> float:
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be numeric, got {value!r}") from exc


def _optional_float(mapping: dict[str, Any], key: str, default: float = 0.0) -> float:
    if key not in mapping or mapping[key] is None:
        return default
    return _as_float(mapping[key], key)


def _required_float(mapping: dict[str, Any], key: str, field: str) -> float:
    if key not in mapping or mapping[key] is None:
        raise ValueError(f"{field}.{key} is required")
    return _as_float(mapping[key], f"{field}.{key}")


def _ratio(mapping: dict[str, Any], key: str, field: str, default: float = 0.0) -> float:
    value = _optional_float(mapping, key, default)
    if not 0.0 <= value <= 1.0:
        raise ValueError(f"{field}.{key} must be between 0 and 1, got {value!r}")
    return value


def _required_ratio(mapping: dict[str, Any], key: str, field: str) -> float:
    value = _required_float(mapping, key, field)
    if not 0.0 <= value <= 1.0:
        raise ValueError(f"{field}.{key} must be between 0 and 1, got {value!r}")
    return value


def _has_any(mapping: dict[str, Any], keys: tuple[str, ...]) -> bool:
    return any(key in mapping and mapping[key] is not None for key in keys)


def _externality_model_value_m(model: dict[str, Any], field: str) -> float:
    """Return national/social externality value in millions of currency units."""
    if not isinstance(model, dict):
        raise ValueError(f"{field}.externality_model must be an object")

    method = str(model.get("method", "composite"))
    if method not in EXTERNALITY_MODEL_METHODS:
        allowed = ", ".join(sorted(EXTERNALITY_MODEL_METHODS))
        raise ValueError(f"{field}.externality_model.method must be one of: {allowed}")
    if method == "unquantified":
        return 0.0

    contribution = _ratio(model, "company_contribution_share", field, 1.0)
    discount_factor = _optional_float(model, "discount_factor", 1.0)
    if discount_factor < 0:
        raise ValueError(f"{field}.discount_factor must be non-negative")

    avoided = 0.0
    if method == "avoided_loss" or _has_any(
        model,
        ("crisis_probability_reduction", "loss_if_crisis_m", "duration_years"),
    ):
        probability = (
            _required_ratio(model, "crisis_probability_reduction", field)
            if method == "avoided_loss"
            else _ratio(model, "crisis_probability_reduction", field, 0.0)
        )
        loss = (
            _required_float(model, "loss_if_crisis_m", field)
            if method == "avoided_loss"
            else _optional_float(model, "loss_if_crisis_m", 0.0)
        )
        duration = _optional_float(model, "duration_years", 1.0)
        avoided = probability * loss * duration

    replacement = 0.0
    if method == "replacement_cost" or "replacement_cost_m" in model:
        replacement = (
            _required_float(model, "replacement_cost_m", field)
            if method == "replacement_cost"
            else _optional_float(model, "replacement_cost_m", 0.0)
        )

    tail = 0.0
    if method == "tail_insurance" or _has_any(
        model,
        ("tail_event_probability", "protected_value_m", "resilience_probability_lift"),
    ):
        probability = (
            _required_ratio(model, "tail_event_probability", field)
            if method == "tail_insurance"
            else _ratio(model, "tail_event_probability", field, 0.0)
        )
        protected_value = (
            _required_float(model, "protected_value_m", field)
            if method == "tail_insurance"
            else _optional_float(model, "protected_value_m", 0.0)
        )
        resilience_lift = (
            _required_ratio(model, "resilience_probability_lift", field)
            if method == "tail_insurance"
            else _ratio(model, "resilience_probability_lift", field, 0.0)
        )
        tail = probability * protected_value * resilience_lift

    shadow = 0.0
    if method == "shadow_price" or "shadow_value_m" in model:
        shadow = (
            _required_float(model, "shadow_value_m", field)
            if method == "shadow_price"
            else _optional_float(model, "shadow_value_m", 0.0)
        )

    public_cost = _optional_float(model, "public_cost_m", 0.0)
    hidden_cost = _optional_float(model, "hidden_cost_m", 0.0)
    gross_value = (avoided + replacement + tail + shadow) * contribution * discount_factor

    if abs(gross_value) <= EPSILON and abs(public_cost + hidden_cost) <= EPSILON:
        raise ValueError(
            f"{field}.externality_model has no quantified benefit inputs; "
            "use method='unquantified' when the externality is qualitative only"
        )

    return gross_value - public_cost - hidden_cost


def _component_value(
    component: Component,
    shares_outstanding_m: float | None,
    bucket: str,
) -> float:
    """Return value per share for one component.

    Components may provide ``value_per_share`` directly, ``equity_value_m`` plus
    top-level shares, or for externalities an ``externality_model`` that produces
    an equity-value equivalent in millions.
    """
    name = component.get("name", "<unnamed>")

    if bucket == "externality_components" and "externality_model" in component:
        model_value_m = _externality_model_value_m(
            component["externality_model"],
            f"{bucket}.{name}",
        )
        component["model_value_m"] = round(model_value_m, 6)
        component.setdefault(
            "quantification_basis",
            component["externality_model"].get("method", "composite"),
        )
        if shares_outstanding_m:
            return model_value_m / shares_outstanding_m
        if "value_per_share" in component:
            return _as_float(component["value_per_share"], f"{bucket}.value_per_share")
        raise ValueError(
            f"{bucket} component {name!r} uses externality_model and requires "
            "top-level shares_outstanding_m or value_per_share"
        )

    if "value_per_share" in component:
        value = _as_float(component["value_per_share"], f"{bucket}.value_per_share")
    elif "equity_value_m" in component:
        if not shares_outstanding_m:
            raise ValueError(
                f"{bucket}.equity_value_m requires top-level shares_outstanding_m"
            )
        value = _as_float(component["equity_value_m"], f"{bucket}.equity_value_m") / shares_outstanding_m
    else:
        raise ValueError(
            f"{bucket} component {name!r} needs value_per_share, equity_value_m, "
            "or externality_model"
        )

    if (
        bucket == "externality_components"
        and abs(value) > 0.005
        and "quantification_basis" not in component
    ):
        raise ValueError(
            f"externality component {name!r} has a per-share value but no "
            "externality_model or quantification_basis"
        )

    return value


def _normalise_components(
    components: list[Component] | None,
    shares_outstanding_m: float | None,
    bucket: str,
    sign: int | None,
) -> list[Component]:
    out: list[Component] = []
    for raw in components or []:
        item = dict(raw)
        value = _component_value(item, shares_outstanding_m, bucket)
        item["value_per_share"] = round(value if sign is None else abs(value) * sign, 6)
        item.setdefault("confidence", "T3")
        item.setdefault("transmission", "")
        item.setdefault("rationale", "")
        out.append(item)
    return out


def calculate(payload: dict[str, Any]) -> dict[str, Any]:
    base_value = _as_float(
        payload.get("base_value_per_share", payload.get("commercial_value_per_share")),
        "base_value_per_share",
    )
    shares = payload.get("shares_outstanding_m")
    shares_outstanding_m = _as_float(shares, "shares_outstanding_m") if shares is not None else None
    price = payload.get("current_price")
    current_price = _as_float(price, "current_price") if price is not None else None

    capturable = _normalise_components(
        payload.get("capturable_components"),
        shares_outstanding_m,
        "capturable_components",
        1,
    )
    obligations = _normalise_components(
        payload.get("obligation_components"),
        shares_outstanding_m,
        "obligation_components",
        -1,
    )
    externalities = _normalise_components(
        payload.get("externality_components"),
        shares_outstanding_m,
        "externality_components",
        None,
    )

    capturable_total = sum(c["value_per_share"] for c in capturable)
    obligation_total = sum(c["value_per_share"] for c in obligations)
    externality_total = sum(c["value_per_share"] for c in externalities)
    net_strategic = capturable_total + obligation_total
    adjusted = base_value + net_strategic

    national_strategic_total = (
        capturable_total + externality_total
        if externality_total > 0 and capturable_total + externality_total > 0
        else None
    )
    capture_ratio = (
        capturable_total / national_strategic_total
        if national_strategic_total is not None
        else None
    )
    net_capture_ratio = (
        net_strategic / national_strategic_total
        if national_strategic_total is not None
        else None
    )

    bridge_steps = [
        {
            "label": payload.get("base_chart_label", "Commercial value"),
            "value": round(base_value, 6),
            "delta": 0.0,
            "is_positive": True,
        }
    ]
    running = base_value
    for item in capturable + obligations:
        running += item["value_per_share"]
        bridge_steps.append(
            {
                "label": item.get("chart_label", item.get("name", "Strategic item")),
                "value": round(running, 6),
                "delta": round(item["value_per_share"], 6),
                "is_positive": item["value_per_share"] >= 0,
            }
        )
    bridge_steps.append(
        {
            "label": payload.get("target_chart_label", "Shareholder value"),
            "value": round(adjusted, 6),
            "delta": round(net_strategic, 6),
            "is_positive": net_strategic >= 0,
        }
    )

    return {
        "company": payload.get("company", ""),
        "ticker": payload.get("ticker", ""),
        "currency": payload.get("currency", "RMB"),
        "as_of": payload.get("as_of", ""),
        "base_value_per_share": round(base_value, 6),
        "commercial_value_per_share": round(base_value, 6),
        "current_price": current_price,
        "capturable_components": capturable,
        "obligation_components": obligations,
        "externality_components": externalities,
        "capturable_strategic_value_per_share": round(capturable_total, 6),
        "strategic_obligation_discount_per_share": round(obligation_total, 6),
        "net_shareholder_strategic_value_per_share": round(net_strategic, 6),
        "strategic_adjusted_value_per_share": round(adjusted, 6),
        "national_externality_shadow_value_per_share": round(externality_total, 6),
        "non_shareholder_externality_per_share_equivalent": round(externality_total, 6),
        "national_strategic_value_per_share_equivalent": (
            round(national_strategic_total, 6)
            if national_strategic_total is not None
            else None
        ),
        "externality_quantified": abs(externality_total) > 0.005,
        "shareholder_capture_ratio_of_quantified_strategic_value": (
            round(capture_ratio, 6) if capture_ratio is not None else None
        ),
        "net_shareholder_capture_ratio_after_obligations": (
            round(net_capture_ratio, 6) if net_capture_ratio is not None else None
        ),
        "capture_ratio_of_total_strategic_value": (
            round(capture_ratio, 6) if capture_ratio is not None else None
        ),
        "included_in_target": [
            c.get("name", "") for c in capturable + obligations
        ],
        "excluded_from_target": [
            c.get("name", "") for c in externalities
        ],
        "bridge_steps": bridge_steps,
        "chart": {
            "base_value": round(base_value, 6),
            "price": current_price,
            "steps": bridge_steps,
            "externality_value": round(externality_total, 6),
        },
        "method_note": (
            "Only components with explicit shareholder transmission enter the "
            "strategic-adjusted value. National externalities are disclosed "
            "outside the target price. Per-share externality values require a "
            "standalone avoided-loss, replacement-cost, tail-insurance, or "
            "shadow-price model."
        ),
    }


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build a shareholder-capturable strategic-value bridge."
    )
    parser.add_argument("input", help="strategic-value input JSON")
    parser.add_argument("--out", help="write output JSON to this path")
    parser.add_argument("--json", action="store_true", help="print machine-readable JSON")
    args = parser.parse_args(argv)

    with open(args.input, "r", encoding="utf-8-sig") as fh:
        result = calculate(json.load(fh))

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    if args.json or not args.out:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(
            f"{result['ticker'] or result['company']}: "
            f"commercial={result['base_value_per_share']:.2f}, "
            f"net strategic={result['net_shareholder_strategic_value_per_share']:+.2f}, "
            f"adjusted={result['strategic_adjusted_value_per_share']:.2f}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
