"""Valuation suite dispatcher writing deterministic JSON outputs by archetype."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from . import breakeven, comps, cyclical, dcf, financials, monte_carlo, reverse_dcf, sotp, strategic, stress
from .inputs import ValuationInputs, load_inputs, validate_assumptions


SUPPORTED_ARCHETYPES = frozenset({
    "default",
    "growth",
    "mature",
    "young",
    "cyclical",
    "financials",
    "holding",
    "sotp",
})


def _sanitize_json(obj: Any) -> Any:
    """Replace non-finite floats with None for strict RFC-8259 JSON output."""
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize_json(v) for v in obj]
    return obj


def _write_json(path: Path, payload: dict[str, Any]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(_sanitize_json(payload), indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    path.write_text(text, encoding="utf-8")
    return str(path)


def _run_dcf_suite(
    inp: ValuationInputs,
    out_dir: Path,
    *,
    price: float | None,
    trials: int,
    seed: int,
    outputs: dict[str, str],
) -> None:
    dcf_res = dcf.value(inp)
    outputs["dcf"] = _write_json(out_dir / "dcf.json", dcf.result_to_dict(dcf_res))

    values, _, metadata = monte_carlo.simulate(
        inp, trials=trials, seed=seed, return_metadata=True,
    )
    mc_payload = monte_carlo.json_summary(values, price=price, metadata=metadata)
    mc_payload["company"] = inp.company
    mc_payload["valuation_date"] = inp.valuation_date
    outputs["mc"] = _write_json(out_dir / "mc.json", mc_payload)

    be_payload = breakeven.run_breakeven(inp, price=price)
    outputs["breakeven"] = _write_json(out_dir / "breakeven.json", be_payload)

    if price is not None:
        rev_payload = reverse_dcf.solve_driver(inp, price, solve_for="terminal_revenue")
        outputs["reverse_dcf"] = _write_json(out_dir / "reverse_dcf.json", rev_payload)


def run_valuation_suite(
    assumptions_path: Path,
    out_dir: Path,
    *,
    archetype: str = "default",
    price: float | None = None,
    comps_path: Path | None = None,
    sotp_path: Path | None = None,
    strategic_path: Path | None = None,
    trials: int = 10000,
    seed: int = 42,
) -> dict:
    """Dispatch valuation models by archetype and write deterministic JSON outputs."""
    assumptions_file = Path(assumptions_path)
    target_dir = Path(out_dir)
    arch = archetype.strip().lower()

    outputs: dict[str, str] = {}
    errors: list[str] = []

    if arch not in SUPPORTED_ARCHETYPES:
        return {
            "status": "FAIL",
            "outputs": outputs,
            "errors": [f"Unsupported archetype '{archetype}'. Expected one of: {sorted(SUPPORTED_ARCHETYPES)}"],
        }

    try:
        target_dir.mkdir(parents=True, exist_ok=True)

        if arch in {"default", "growth", "mature", "young"}:
            validation = validate_assumptions(assumptions_file)
            if not validation["valid"]:
                errors.extend(f"{e['code']} [{e['path']}]: {e['message']}" for e in validation["errors"])
                return {"status": "FAIL", "outputs": outputs, "errors": errors}
            inp = load_inputs(assumptions_file)
            _run_dcf_suite(inp, target_dir, price=price, trials=trials, seed=seed, outputs=outputs)

        elif arch == "financials":
            fin_inp = financials.load_inputs(assumptions_file)
            fin_res = financials.value(fin_inp)
            effective_price = price if price is not None else fin_inp.price
            outputs["financials"] = _write_json(
                target_dir / "financials.json",
                financials.result_to_dict(fin_res, price=effective_price),
            )
            stress_payload = stress.run_stress(assumptions_file)
            outputs["stress"] = _write_json(target_dir / "stress.json", stress_payload)

        elif arch == "cyclical":
            raw = json.loads(assumptions_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and {"commodity", "cycle", "forecast"} <= set(raw):
                cyc_inp = cyclical.inputs_from_dict(raw)
                cyc_payload = cyclical._round_for_json(cyclical.run_valuation(cyc_inp))
                outputs["cyclical"] = _write_json(target_dir / "cyclical.json", cyc_payload)
                if price is not None:
                    rev_cyc = cyclical.solve_implied_normalized_price(cyc_inp, price)
                    outputs["reverse_dcf"] = _write_json(target_dir / "reverse_dcf.json", rev_cyc)
            else:
                validation = validate_assumptions(assumptions_file)
                if not validation["valid"]:
                    errors.extend(f"{e['code']} [{e['path']}]: {e['message']}" for e in validation["errors"])
                    return {"status": "FAIL", "outputs": outputs, "errors": errors}
                inp = load_inputs(assumptions_file)
                _run_dcf_suite(inp, target_dir, price=price, trials=trials, seed=seed, outputs=outputs)

        elif arch in {"holding", "sotp"}:
            if sotp_path is not None:
                sotp_inp = sotp.load_sotp(Path(sotp_path))
                sotp_res = sotp.value(sotp_inp)
                outputs["sotp"] = _write_json(target_dir / "sotp.json", sotp.result_to_dict(sotp_res))

                validation = validate_assumptions(assumptions_file)
                if not validation["valid"]:
                    errors.extend(f"{e['code']} [{e['path']}]: {e['message']}" for e in validation["errors"])
                    return {"status": "FAIL", "outputs": outputs, "errors": errors}
                inp = load_inputs(assumptions_file)
                _run_dcf_suite(inp, target_dir, price=price, trials=trials, seed=seed, outputs=outputs)
            else:
                raw = json.loads(assumptions_file.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and "valuation_currency" in raw and "fx_report_per_valuation" in raw:
                    sotp_inp = sotp.load_sotp(assumptions_file)
                    sotp_res = sotp.value(sotp_inp)
                    outputs["sotp"] = _write_json(target_dir / "sotp.json", sotp.result_to_dict(sotp_res))
                    if sotp_inp.core_assumptions_path and Path(sotp_inp.core_assumptions_path).is_file():
                        core_inp = load_inputs(sotp_inp.core_assumptions_path)
                        _run_dcf_suite(core_inp, target_dir, price=price, trials=trials, seed=seed, outputs=outputs)
                else:
                    return {
                        "status": "FAIL",
                        "outputs": outputs,
                        "errors": ["holding/sotp archetype requires sotp_path or an SOTP JSON as assumptions_path"],
                    }

        if comps_path is not None:
            comps_payload = comps.load_comps(Path(comps_path), price=price)
            outputs["comps"] = _write_json(target_dir / "comps.json", comps_payload)

        if sotp_path is not None and "sotp" not in outputs:
            sotp_inp = sotp.load_sotp(Path(sotp_path))
            outputs["sotp"] = _write_json(target_dir / "sotp.json", sotp.result_to_dict(sotp.value(sotp_inp)))

        if strategic_path is not None:
            strat_payload = strategic.load_and_calculate(Path(strategic_path))
            outputs["strategic"] = _write_json(target_dir / "strategic.json", strat_payload)

    except (OSError, json.JSONDecodeError, ValueError, TypeError, KeyError, ZeroDivisionError) as exc:
        errors.append(str(exc))
        return {"status": "FAIL", "outputs": outputs, "errors": errors}

    return {"status": "PASS", "outputs": outputs, "errors": errors}
