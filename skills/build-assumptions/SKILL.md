---
name: build-assumptions
description: >
  Translate the story into the four value drivers with accounting adjustments.
  Produce an engine-valid assumptions JSON and field-level provenance entries
  from industry, company, theme, and archetype research.
---

# Build Assumptions

**Pipeline stage:** `assumptions`. This is the critical translation step —
story becomes numbers. It consumes `industry`, `theme`, `company`, and `classify`.
Produces the `assumptions.json` that the engine runs on.

## Input
- Industry analysis
- Company analysis
- Theme/TAM/competitive analysis
- Archetype classification — determines which drivers are needed
- `TICKER_research_package.json` — receives field-level assumption lineage

## What you produce

1. **Accounting adjustments** — R&D capitalization, lease capitalization, one-off
   normalization, SBC treatment — computed with actual numbers, not described
2. **The four drivers** (or archetype-specific equivalents) — each with basis,
   low/base/high range, and convergence path
3. **A complete `assumptions.json` file** — written to disk, ready for engine execution
4. **An assumptions narrative** — prose that explains every material input
5. **Assumption-register entries** — exact input path, value, unit, as-of date,
   evidence label, source IDs, basis, and transformation in the research package

### Accounting adjustments (NON-NEGOTIABLE — do these FIRST)

Before forecasting, adjust the historical financials:

- **Capitalize R&D.** Add current-year R&D back to operating income; amortize prior
  years' R&D over an appropriate life (5 yrs for software/chips, 8–10 for pharma).
  Recompute operating margin and invested capital on the adjusted basis.
  *This typically raises margins by 2–5pp and changes ROIC meaningfully.*
  Output: R&D-adjusted historical margin, R&D-adjusted ROIC.
- **Capitalize operating leases** as debt (if not already under IFRS 16 / ASC 842).
- **Normalize one-offs.** Strip non-recurring items; for cyclicals, use through-cycle
  average margins, not peak or trough.
- **Treat SBC as a real cost.** Count dilution in share count; do NOT add back as
  "non-cash" and ignore. State the annual dilution rate over the past 5 years.
- **For cyclicals, build the cycle layer before the generic DCF.** Commodity,
  panel, memory, shipping, chemicals, and other price-taking businesses require
  a separate `TICKER_cyclical_inputs.json` containing the price deck, cost deck,
  volume/capacity path, utilization, capex, normalized price, trough/peak price
  band, mid-cycle EV/EBITDA multiple, and method weights. Do not hide the cycle
  call inside a single revenue-growth or target-margin assumption.

### The four drivers (Default archetype)

For each driver, produce: **current value → target value → convergence path → basis
→ low/base/high range.**

1. **Revenue growth** — from the theme step's TAM × share build
   - Segment-by-segment, declining toward riskfree rate by year 10
   - Stated as an annual growth path, not a single rate
   - Two-way reconciliation: top-down TAM×share vs bottom-up units×ASP

2. **Target operating margin** — R&D-adjusted
   - Justified against: firm's own best historical years, peer-group margins, moat
   - Convergence year stated (how fast from current to target)
   - Premium to peers requires moat justification

3. **Reinvestment efficiency (sales-to-capital)**
   - Grounded in firm's history and industry median
   - Reinvestment = ΔRevenue ÷ sales-to-capital
   - Capital-light path requires justification

4. **Cost of capital** — uses CURRENT implied ERP from Damodaran data page (never hardcoded)
   - Riskfree rate + beta x ERP + country/geography adjustments
   - Riskfree rate adjusted for sovereign default spread if sovereign is not Aaa-rated (Damodaran Jul 2025 methodology)
   - Country risk premium applied where operations warrant (fetched from ctryprem.xlsx)
   - Trust-deficit / institutional-risk overlay evaluated and documented as named, separate premium (0.25-1.00%) if active
   - Initial at sector average (from wacc.xls), glides to mature market average per life-cycle phase
   - For financials: cost of equity only (Ke)
   - For young companies: consider failure probability

### Assumptions.json structure

```json
{
  "_provenance_file": "NVDA_research_package.json",
  "_units": "money and shares in millions; rates in decimals",
  "company": "NVIDIA Corporation (NVDA)",
  "valuation_date": "2023-06-10",
  "base_revenue": 25878.0,
  "revenue_growth": [0.505, 0.453, 0.401, 0.349, 0.298, 0.246, 0.194, 0.142, 0.090, 0.039],
  "base_operating_margin": 0.32,
  "target_operating_margin": 0.40,
  "margin_convergence_year": 4,
  "sales_to_capital": 1.15,
  "tax_rate": 0.15,
  "cost_of_capital_initial": 0.1221,
  "cost_of_capital_terminal": 0.0885,
  "coc_glide_start_year": 5,
  "coc_glide_end_year": 10,
  "terminal_growth": 0.0385,
  "terminal_roc": 0.12,
  "cash": 15320.0,
  "debt": 11000.0,
  "minority_interests": 0.0,
  "nonoperating_assets": 0.0,
  "shares_outstanding": 2470.0,
  "failure_probability": 0.0,
  "failure_value_per_share": 0.0
}
```

This is the engine contract, not a loose illustration. Validate it against
`../../templates/schemas/assumptions.schema.json`. Keys beginning with `_` are
non-executable comments; never place the only copy of provenance in them.

For other archetypes, use the appropriate template from `../../templates/`:
- Financials → `../../templates/financials.example.json`
- Cyclical → `../../templates/cyclical.freeport.json`
- Young → `../../templates/young.example.json`
- Mature → `../../templates/mature.example.json`
- Holding-co → `../../templates/tencent.sotp.json`

## Output

1. Write the assumptions JSON file to disk (name it after the ticker: `TICKER_assumptions.json`)
2. For cyclical archetypes, also write `TICKER_cyclical_inputs.json` for
   `../../scripts/cyclical_valuation.py`
3. Produce an assumptions narrative (~500 words) explaining each driver's basis,
   the accounting adjustments made, and the key judgment calls
4. Update the `assumptions` register in `TICKER_research_package.json`

## Integration notes
- Feeds directly into `run-valuation`
- The input-estimation methodology is in `../../references/input-estimation.md`
- Template files in `../../templates/` show the exact JSON structure expected
- The assumptions narrative is used verbatim in the report's "Story → numbers" section

Run the lineage gate plus the applicable model gate before handing off:

```bash
python ../../scripts/validate_research_package.py TICKER_research_package.json --assumptions TICKER_model.json
```

| Archetype | Model gate |
|---|---|
| Standard / Young / Mature / Declining | `validate_assumptions.py` then `dcf_valuation.py --json` |
| Financials | `financial_valuation.py ... --json` |
| Holding-company | `sotp.py ... --json`; separately validate any referenced core DCF |
| Cyclical | `cyclical_valuation.py ... --json` plus the applicable core DCF gate |

## Adversarial Review Gate

### Review criteria
- [ ] **Accounting first:** R&D capitalization done with NUMBERS (not described),
  leases normalized, one-offs stripped, SBC quantified. Described but not computed → REVISE.
- [ ] **Revenue bottom-up:** Built by segment (TAM × share). Single growth rate → REVISE.
- [ ] **Cyclical layer:** For cyclical archetypes, `TICKER_cyclical_inputs.json`
  exists and states price deck, cost deck, volume/capacity, utilization, capex,
  normalized price, trough/peak band, and mid-cycle multiple. Missing → REVISE.
- [ ] **Driver basis:** Each of the four drivers has: current value, target value,
  convergence path, one-line justification, and low/base/high range. Missing any → REVISE.
- [ ] **Margin justification:** Target margin justified against company history AND
  peer group. Premium to peers requires moat justification explicitly stated.
- [ ] **Growth decline:** Growth explicitly declines to ≤ riskfree by terminal year.
- [ ] **Data freshness:** All market data (riskfree, ERP, CRP, betas) carries the date it was fetched. Hardcoded ERP or riskfree → REVISE.
- [ ] **Trust-deficit overlay:** Evaluated and documented (named, separate premium if applied; explicitly declined with reason if not).
- [ ] **Life-cycle phase integration:** Driver paths (margin shape, growth deceleration, CoC glide timing, terminal structure) are consistent with the assigned life-cycle phase.
- [ ] **Terminal sanity:** Terminal growth ≤ riskfree rate. Terminal ROC ≤ current
  ROIC (unless defended). Terminal-value % of total stated.
- [ ] **JSON contract:** the archetype-specific validator/engine load passes;
  `validate_assumptions.py` is required only for intrinsic-DCF inputs. Merely
  parsing JSON is not enough.
- [ ] **Lineage contract:** every material input passes the research-package
  cross-check; no dangling source IDs or derived proxy labelled as consensus.
- [ ] **Engine sanity:** Quick run of `dcf_valuation.py` (or archetype equivalent)
  produces a positive, non-absurd value. Negative or $0 value → REVISE.

### Common failure modes
- Accounting adjustments described but not computed (no adjusted margin, no adjusted ROIC)
- Margin target asserted ("40%") without peer-group or historical justification
- Growth path that never declines to riskfree
- SBC "not material" without quantification
- Terminal growth > riskfree rate (fatal but surprisingly common)
- JSON that doesn't match the engine's expected schema

### Verdict thresholds
- **PASS:** Accounting computed, drivers justified, JSON valid, engine sanity clean.
- **REVISE:** Missing adjustments, unjustified drivers, JSON errors, engine sanity fails.
- **BLOCK:** Terminal growth > riskfree, revenue >100% TAM share, or fabricated inputs.

### Self-check (run before submitting to review)
- [ ] Accounting adjustments done BEFORE forecasting (R&D, leases, one-offs, SBC)
- [ ] Revenue built bottom-up by segment, growth declines to ≤ riskfree
- [ ] Margin target justified vs history and peers
- [ ] Sales-to-capital grounded in history
- [ ] Cost of capital uses current implied ERP (fetched, dated) not hardcoded
- [ ] Riskfree rate adjusted for sovereign default spread if applicable
- [ ] Country risk premiums applied where operations warrant (fetched, dated)
- [ ] Trust-deficit overlay evaluated and documented (or explicitly declined with reason)
- [ ] Life-cycle phase informs CoC glide timing, margin path shape, terminal structure
- [ ] Every non-trivial input has a one-line basis and a low/base/high range
- [ ] JSON passes the applicable live engine-contract validator
- [ ] Research-package lineage gate passes
- [ ] Quick sanity: the applicable engine command produces valid JSON and a defensible positive value
