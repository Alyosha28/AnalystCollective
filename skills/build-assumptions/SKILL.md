---
name: build-assumptions
description: >
  Translate research into the four value drivers with quantitative accounting
  adjustments, produce coverage/<TICKER>/data/assumptions.json, sync provenance
  via `ac sync-package`, and export the Type-B assumptions freeze bundle via
  `ac review-pack --gate assumptions`.
---

# Build Assumptions

**Pipeline stage:** `assumptions` freeze (Type-B Gate 1). Consumes `underwrite-research`
outputs and `coverage/<TICKER>/data/` (`fetch_skeleton.json`, `damodaran.json`,
`research_package.json`) to produce a validated model contract ready for independent
review before running the final report.

## 1. Accounting Adjustments FIRST (Computed with Numbers)

Compute adjustments before setting forecast drivers — never merely describe them:
- **Capitalize R&D:** Add current-year R&D back to EBIT; amortize prior R&D over asset life
  (5 yrs software/semis, 8-10 yrs pharma). Output R&D-adjusted operating margin and ROIC.
- **Capitalize operating leases:** Include lease liabilities in `debt` if not already on balance sheet.
- **Normalize one-offs & cycles:** Strip non-recurring items. For `cyclical`, build the cycle
  price/cost deck (`templates/cyclical.freeport.json` or normalized mid-cycle DCF inputs) before
  forecasting; never capitalize spot peak or trough margins.
- **Treat SBC as a real cost:** Reflect full dilution in `shares_outstanding` and state the 5-yr
  annual dilution rate; never add SBC back as non-cash.

## 2. Translate Story into Model Drivers

For each material input, define **current value -> target value -> convergence path -> basis ->
low/base/high range** (`references/input-estimation.md`):

1. **Revenue growth (`revenue_growth`):** Segment TAM x share build (10-year array), declining
   monotonically toward `<= risk_free_rate` by Y10.
2. **Operating margin (`base_operating_margin` -> `target_operating_margin`):** R&D-adjusted;
   justified against company history and peer medians; premium to peers requires moat defense.
3. **Reinvestment efficiency (`sales_to_capital`):** Grounded in company history and sector median
   (`Reinvestment = delta_Revenue / sales_to_capital`).
4. **Cost of capital (`cost_of_capital_initial` -> `cost_of_capital_terminal`):** Anchored to
   live `data/damodaran.json` (dated risk-free rate adjusted for sovereign default spread if non-Aaa,
   implied ERP, country risk premium). Evaluate trust-deficit overlay explicitly (named premium or
   explicitly declined). Set `terminal_growth <= risk_free_rate` and `terminal_roc <= current ROIC`
   (unless defended).

Use the archetype-appropriate template under `templates/`:
- Default / Growth: `templates/assumptions.example.json` (contract: `templates/schemas/assumptions.schema.json`)
- Financials: `templates/financials.example.json`
- Cyclical: `templates/cyclical.freeport.json`
- Young: `templates/young.example.json` (requires `failure_probability` & `failure_value_per_share`)
- Mature: `templates/mature.example.json`
- Holding-co / SOTP: `templates/tencent.sotp.json` (+ `core_assumptions_path`)

Write `coverage/<TICKER>/data/assumptions.json` (and `sotp.json` / `comps.json` /
`strategic_value_input.json` where applicable). Keys starting with `_` are non-executable
comments only; field-level lineage belongs in `data/research_package.json`.

## 3. Sync Provenance and Freeze Assumptions (Type-B Gate 1)

Run the zero-LLM CLI gates:

```bash
ac sync-package <TICKER>
ac run <TICKER> --price <CURRENT_PRICE> [--archetype <archetype>]
ac review-pack <TICKER> --gate assumptions
```

- `ac sync-package` registers every model input in `data/research_package.json`, cross-checks
  values, verifies `terminal_growth <= risk_snapshot.risk_free_rate`, and validates source IDs,
  market snapshot, and readiness (`preliminary` vs `target_ready` vs `ownership_ready`).
- `ac review-pack --gate assumptions` exports `coverage/<TICKER>/review/bundles/assumptions_bundle.md`.
- Hand `assumptions_bundle.md` to `skills/type-b-review/SKILL.md` (independent cross-model family)
  and record the Gate 1 verdict via `ac verdict record <TICKER> --gate assumptions --in <verdict.json>`.
  If cross-model review is unavailable, record an explicit internal draft with `--unverified`.

## Self-Check Before Gate 1 Submission

- [ ] Accounting adjustments computed numerically (adjusted margin, adjusted ROIC, SBC dilution).
- [ ] Segment bottom-up revenue path glides to `<= risk_free_rate`; no single blended growth rate.
- [ ] Damodaran risk-free, ERP, CRP carry fetch dates; trust-deficit overlay evaluated.
- [ ] `terminal_growth <= risk_free_rate`; `terminal_roc` consistent with durability CAP.
- [ ] `ac sync-package <TICKER>` returns valid (`READY` for formal target) and `ac run` produces positive, non-absurd value.
- [ ] `ac review-pack <TICKER> --gate assumptions` generated cleanly.
