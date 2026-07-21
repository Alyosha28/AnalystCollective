---
name: fetch-data
description: >
  Shared utility: fetch financial data for a company and pre-fill an assumptions
  skeleton. Prefer official filings, supplement missing fields through approved
  providers, and retain field-level provenance and provider attempt status.
---

# Fetch Data (Shared Utility)

**Pipeline position:** Shared — callable at any point when raw financial data is
needed. Typically invoked early in Mode A, or by `/build-assumptions` to ground
a number. Not a required pipeline step — skip if data is already in hand.

## Input
- Company ticker (e.g., `NVDA`, `0700.HK`, `600519.SS`)
- Optional: specific data needed (income statement, balance sheet, cash flow, segments)

## What you produce

A **data skeleton** with structured fetch status, issuer/market metadata, and
field-level provenance. It is not an engine-ready assumptions file.

## Data sources (priority order)

| Tier | Source | Access | Best for |
|------|--------|--------|----------|
| 1 | Company filings (10-K, 20-F) | EDGAR / HKEX / SSE | Audited financials |
| 2 | Wind Financial Terminal | `wind-mcp-skill` | A-shares, HK, industry data |
| 3 | yfinance | `../../scripts/fetch_financials.py` | Quick US-listed skeleton |
| 4 | Web search | web search | Segment data, recent quarters, guidance |

## Usage

### Quick skeleton (US-listed)
```bash
cd ../../scripts/
python fetch_financials.py NVDA --out nvda_skel.json
```

For US-listed names, auto mode tries SEC EDGAR first and then uses yfinance only
to supplement missing fields and the price snapshot. It records every attempt as
`available`, `partial`, `unavailable`, or `offline`; connector success is never
silently equated with complete data.

### Manual collection (A-shares, HK, unlisted)
1. Use Wind MCP if available: `wind-mcp-skill`
2. Use web search + web fetch for: latest annual report, segment breakdown,
   historical growth (5-10 years), beta, peer multiples
3. Fill the appropriate template from `../../templates/`

### Required data points

```
Company info:     name, ticker, sector
Current price:    [date] close
Shares:           basic + diluted (millions)
Income:           revenue (3-5 yrs), operating income, R&D, D&A, SBC, tax rate
Balance sheet:    cash, total debt, minority interests, invested capital
Cash flow:        capex, FCF, buybacks, dividends (3-5 yrs)
Segments:         revenue by segment (current year)
Market:           beta, historical P/E range
For financials:   book value, ROE, tier-1 capital, NIM, loan loss reserves,
                  float, combined ratio (NOT standard income statement items)
```

## Output

A JSON skeleton (e.g., `NVDA_skel.json`) with:
- All available fields populated
- `_fetch` status, priority, providers used, attempts, and retrieval time
- `_issuer_identity` and `_market_snapshot` (unknown fields remain null/absent)
- `_provenance` entries with source type, T0-T4 tier, evidence label, locator,
  as-of/period, unit, and retrieval time
- judgment fields left as explicit TODOs

## Data confidence tiers

Use the shared T0-T4 reliability tiers from
`../../references/publishing-contract.md`. Keep them separate from source type,
evidence label, freshness, and confidence. In particular, provider snapshot,
provider consensus, reported fact, derived calculation, model assumption, and
derived proxy are not interchangeable.

## Critical warnings

1. **yfinance data can be stale, wrong, or restated.** Always confirm against
   the most recent filing.
2. **Segment data is rarely in yfinance.** Manual collection required.
3. **Chinese company data from yfinance is unreliable.** Use Wind MCP or filings.
4. **For banks/insurers:** yfinance metrics are *meaningless*. You need: book value,
   ROE, tier-1 capital, NIM, loan loss reserves, float, combined ratio.
5. **This is a STARTING POINT, not the assumptions file.** Transfer verified
   evidence into `TICKER_research_package.json`, then build and validate assumptions.

## Integration
- Output feeds `build-assumptions` as a starting skeleton
- Field provenance feeds the source/assumption registers in the research package
- Not a substitute for reading actual filings
- For refreshes (Mode C): used to check if reported financials have changed

## Adversarial Review Gate

### Review criteria
- [ ] **Source annotations:** Every fetched field has structured source type,
  tier, locator, unit, as-of/period, and retrieval time.
  Missing annotation → REVISE.
- [ ] **Recency:** Data is from the most recent available filing/quarter. Data
  older than 2 years on key metrics → REVISE (flag as potentially stale).
- [ ] **Tier accuracy:** T0 only for actual filing/regulatory facts. Aggregator
  snapshots cannot be upgraded because the same number appears plausible.
- [ ] **Financials metrics correct:** If Financials archetype, the right metrics
  are collected (book value, ROE, NIM, etc.) — NOT standard P&L. Wrong metrics → REVISE.
- [ ] **Fetch state present:** `available`, `partial`, `unavailable`, and `offline`
  are distinguishable, and every provider attempt is retained.
- [ ] **JSON validity:** Output is valid JSON.

### Common failure modes
- yfinance data tagged as T0 or filing-verified
- Segment data missing (not in yfinance — must be manual)
- Financials skeleton using standard metrics instead of bank/insurance metrics
- Stale data (last fiscal year not yet filed in yfinance)
- Provider success recorded while critical fields remain empty

### Verdict thresholds
- **PASS:** Data sourced and tiered, recent, warnings present, JSON valid.
- **REVISE:** Missing annotations, wrong tier tags, stale data, wrong metrics.
- **BLOCK:** Fabricated data, completely wrong company, or no data retrieved.

### Self-check (run before submitting to review)
- [ ] All fetched fields have structured provenance
- [ ] Fetch state and provider attempts are visible in the output
- [ ] For financials: correct metrics collected (not standard P&L items)
- [ ] Skeleton is valid JSON
- [ ] Research-package sidecar is updated before valuation
