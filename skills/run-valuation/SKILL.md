---
name: run-valuation
description: >
  Execute the Python valuation engine suite on the assumptions file: DCF, Monte Carlo,
  breakeven, reverse DCF, comps, and (if applicable) SOTP, financials, cyclicals,
  or strategic value bridges. Require validated assumptions, provenance, and
  market snapshot before representing a formal target.
---

# Run Valuation

**Pipeline stage:** `valuation`. Consumes the validated `assumptions` output.
Runs the full engine suite and collects all numerical outputs.

## Input
- Engine-valid `assumptions.json`
- Validated `TICKER_research_package.json` with assumption lineage and readiness
- `cyclical_inputs.json` when archetype is Cyclical
- Timestamped current stock price and currency from the market snapshot
- Archetype from `classify`
- `strategic_value_input.json` when the thesis invokes national strategy,
  critical infrastructure, supply-chain security, policy support, or other
  shareholder-capturable strategic value claims

## Engine execution matrix

| Archetype | Scripts to run | Outputs |
|-----------|---------------|---------|
| Default | `dcf_valuation.py`, `monte_carlo.py`, `breakeven.py`, `reverse_dcf.py`, `comps.py` | value/share, distribution, breakeven grid, implied expectations |
| Financials | `financial_valuation.py`, `comps.py` | RIM value, DDM cross-check, implied P/B |
| Cyclical | `dcf_valuation.py`, `monte_carlo.py`, `breakeven.py`, `reverse_dcf.py`, `cyclical_valuation.py` | normalized DCF plus explicit price-deck DCF, mid-cycle EV/EBITDA, asset NPV, and implied commodity/panel price |
| Young | `dcf_valuation.py`, `monte_carlo.py`, `breakeven.py` | value with/without failure branch |
| Mature | `dcf_valuation.py`, `breakeven.py`, `reverse_dcf.py` | near-term cash dominated value |
| Holding-co | `sotp.py`, `dcf_valuation.py` (core only), `comps.py` | SOTP bridge, stub multiple |
| Strategic overlay | `strategic_value.py` | commercial value + shareholder-capturable strategic value - strategic obligations; national externalities disclosed outside target |

## Execution commands

```bash
cd ../../scripts/

# Hard precondition for every archetype: exact model/register cross-check
python validate_research_package.py ../PATH/TICKER_research_package.json --assumptions ../PATH/TICKER_model.json

# Intrinsic-DCF archetypes only
python validate_assumptions.py ../PATH/assumptions.json
python dcf_valuation.py ../PATH/assumptions.json
python dcf_valuation.py ../PATH/assumptions.json --json > dcf_result.json

# Monte Carlo (at least 10k trials for report quality)
python monte_carlo.py ../PATH/assumptions.json --price CURRENT_PRICE --trials 20000
python monte_carlo.py ../PATH/assumptions.json --price CURRENT_PRICE --trials 20000 --json > mc.json

# Breakeven table
python breakeven.py ../PATH/assumptions.json --price CURRENT_PRICE

# Reverse DCF (what's priced in)
python reverse_dcf.py ../PATH/assumptions.json --price CURRENT_PRICE --solve-for terminal_revenue
python reverse_dcf.py ../PATH/assumptions.json --price CURRENT_PRICE --solve-for target_operating_margin

# Cyclical reverse DCF (what commodity / panel price is priced in)
python cyclical_valuation.py ../PATH/TICKER_cyclical_inputs.json --output ../PATH/TICKER_cyclical_valuation.json
python reverse_dcf.py ../PATH/assumptions.json --price CURRENT_PRICE --solve-for commodity_price --cyclical-inputs ../PATH/TICKER_cyclical_inputs.json --json > ../PATH/TICKER_reverse_commodity_price.json

# Comps
python comps.py ../PATH/comps.json

# After all applicable valuation/durability/triangulation outputs exist, the
# separate charts stage builds one explicit coverage manifest. Full initiation:
python build_manifest.py -d ../PATH/engine --ticker TICKER --company "COMPANY" --valuation-date YYYY-MM-DD --coverage-profile full_initiation -o ../PATH/output-manifest.json
# Financial/SOTP/strategic variants use --required-slots with their applicable inputs.

# Financials variant
python financial_valuation.py ../PATH/financials.json

# SOTP variant
python sotp.py ../PATH/sotp.json

# Strategic value bridge (when applicable)
python strategic_value.py ../PATH/TICKER_strategic_value_input.json --out ../PATH/TICKER_strategic_value.json
# Include strategic_value in the later manifest --required-slots profile so the
# canonical chart runner and PDF index cannot omit it.
```

## What you produce

A **valuation results package** containing:

If `underwriting_status` is `preliminary`, results remain exploratory and must not
be represented as a formal target/rating until readiness blockers clear.

1. **Intrinsic value**
   - Value per share (base case)
   - % of value in terminal
   - FCFF year-by-year schedule (summary table)

2. **Monte Carlo results**
   - Distribution statistics (mean, median, std dev, percentiles)
   - Where the current price sits in the distribution (percentile)
   - P(value > price) = probability stock is undervalued
   - **Margin-of-safety buy-band** (accumulate-below / fair / rich-above)

3. **Breakeven analysis**
   - 2-variable table: year-10 revenue × operating margin → value
   - Cells that reach the current price are marked
   - "What has to be true" narrative

4. **Reverse DCF**
   - Implied year-10 revenue at current price
   - Implied operating margin at current price
   - For cyclicals: implied normalized commodity/panel price and gap vs base deck
   - Gap vs base case (in % and absolute)
   - Plausibility assessment

5. **Comps (relative valuation)**
   - Peer median multiples
   - Implied value per share from each multiple
   - Range of comps-implied values

6. **Charts** (if generating report-quality output)
   - Monte Carlo histogram (PNG + SVG)
   - Football field chart (valuation range comparison)
   - Breakeven heatmap (optional)
   - For cyclicals: commodity price deck, cost-curve position, cycle-position dashboard, and mid-cycle valuation bridge when `TICKER_cyclical_valuation.json` exists
   - Strategic value bridge when `TICKER_strategic_value.json` exists

7. **Strategic value bridge** (if applicable)
   - Commercial value per share
   - Shareholder-capturable strategic value per share
   - Strategic obligation discount per share
   - Strategic-adjusted value per share
   - National/social externality shadow value excluded from the target price
   - Capture ratio when the externality is quantified:
     `shareholder-capturable strategic value / (shareholder-capturable strategic value + national externality shadow value)`

For national/social externalities, quantify only through the strategic-value
input schema's `externality_model`: `avoided_loss`, `replacement_cost`,
`tail_insurance`, `shadow_price`, or `composite`. If no standalone externality
model exists, use `method: "unquantified"` or `value_per_share: 0`, state that
the item is qualitative only, and do not report a capture ratio.

## Output format

```markdown
## Valuation Results: [TICKER]

### Intrinsic DCF
| Metric | Value |
|--------|-------|
| Intrinsic value/share | $X |
| Terminal value % | Y% |
| Price | $Z |
| Price / Value | A× |

### Monte Carlo (20,000 trials)
| Metric | Value |
|--------|-------|
| Median value | $X |
| Price at | Nth percentile |
| P(undervalued) | N% |
| MoS buy-below | $X |
| MoS fair range | $X – $Y |
| MoS rich-above | $Z |

### What's priced in
| Driver | Base case | Price-implied | Gap |
|--------|-----------|---------------|-----|
| Y10 revenue | $X B | $Y B | +Z% |
| Op margin | X% | Y% | +Zpp |

### Breakeven (Y10 rev × margin → value)
[Table]
```

## Troubleshooting

- If `dcf_valuation.py` produces negative value → check terminal assumptions
  (growth > CoC? Terminal ROC too low?)
- If Monte Carlo distribution is degenerate → widen the input distributions
- If `reverse_dcf.py` solves to absurd values → the price IS pricing absurdity;
  report it honestly
- If `comps.py` output is vastly different from DCF → expected for high-growth
  names; note the gap as information

## Integration notes
- All numerical outputs feed `durability-check` and `triangulate`
- The results summary feeds `write-report` under the validated release posture
- Charts are embedded in the final report and PDF
- JSON outputs are preserved for reproducibility

## Adversarial Review Gate

### Review criteria
- [ ] **All scripts executed:** Every applicable script (DCF, MC, breakeven, reverse,
  comps) ran without errors. Missing a script → REVISE.
- [ ] **MC trials sufficient:** At least 10,000 trials for report-quality output.
  <5,000 → REVISE.
- [ ] **Terminal transparency:** % of value in terminal explicitly stated in the
  results summary. Missing → REVISE.
- [ ] **Price percentile:** Where the current price sits in the MC distribution is
  stated (e.g., "94th percentile"). Missing → REVISE.
- [ ] **MoS buy-band:** Margin-of-safety band (accumulate-below / fair / rich-above)
  extracted from MC output and stated. Missing → REVISE.
- [ ] **Reverse DCF comparison:** Price-implied driver values compared to base case
  with gap in % and absolute terms. Missing comparison → REVISE.
- [ ] **Cyclical triangulation:** For cyclical archetypes, `cyclical_valuation.py`
  ran and produced price-deck DCF, mid-cycle EV/EBITDA, asset NPV if applicable,
  and implied normalized commodity/panel price. Missing → REVISE.
- [ ] **Breakeven table:** 2-variable table (Y10 rev × margin) with cells that reach
  price marked. Missing → REVISE.
- [ ] **JSON outputs saved:** For chart generation and reproducibility.
- [ ] **Strategic claims bridged:** If the thesis invokes national strategy,
  `strategic_value.py` ran and the summary separates shareholder capture,
  externalities, and obligations. Missing → REVISE.

### Common failure modes
- Monte Carlo run with too few trials (noise-dominated distribution)
- Terminal % not reported (hides the big bet)
- MoS band missing (most common — extract from MC output)
- Reverse DCF results not compared to base case (just numbers, no interpretation)
- Charts not generated (no PNG/SVG output)
- Strategic premium added directly to target price without a transmission channel

### Verdict thresholds
- **PASS:** All scripts executed, all summary stats present, charts generated.
- **REVISE:** Missing script, insufficient trials, missing stats.
- **BLOCK:** Engine errors, negative values with no explanation, fundamentally
  broken valuation.

### Self-check (run before submitting to review)
- [ ] All applicable scripts executed without errors
- [ ] Terminal value % is explicitly stated
- [ ] Price percentile in distribution is reported
- [ ] MoS buy-band is extracted from Monte Carlo output
- [ ] Reverse DCF results are compared to base case
- [ ] JSON outputs saved for chart generation
- [ ] If strategic value is claimed, strategic value bridge output is saved and
      externalities are excluded from the target price
