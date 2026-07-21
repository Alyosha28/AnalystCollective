---
name: refresh-valuation
description: >
  Mode C: Keep a valuation current. Sweep developments since last as-of date,
  compute the driver delta (CONFIRMS/STRENGTHENS/BREAKS), re-run engine if a driver
  broke, and append a dated, source-linked update without losing prior state.
---

# Refresh Valuation (Mode C)

**Pipeline stage:** `refresh`. Invoked when the user wants to update
a prior valuation with the latest developments.

## Philosophy

A valuation is a living document. Damodaran's NVIDIA went $240 → $87 → $78 as the
story moved. The discipline is not to be right once — it's to **re-value when the
story moves** and to say plainly what moved it. A refresh is cheap and frequent;
a full rebuild is expensive and rare.

## Input
- Prior report (Markdown or PDF)
- Prior `assumptions.json` (or reconstruct from the report)
- Prior `TICKER_research_package.json` and audit/release state
- Current date and timestamped stock price/currency

## State contract

Do not rewrite history in place. Preserve an append-only update record with stable
driver IDs such as `DRV-revenue-growth`, `DRV-operating-margin`,
`DRV-sales-to-capital`, and `DRV-cost-of-capital`. Each event records prior/new
value, unit, source IDs, as-of date, verdict, rationale, and affected artifacts.
Keep prior assumptions and release decisions reproducible by hash or versioned path.

## Pipeline

### Step 1 — Sweep developments since [prior as-of date]

Run a targeted research sweep using `web search` or the deep research workflow if available for
the period since the prior report's valid-as-of date:

| Dimension | What to pull (dated) | Feeds |
|-----------|---------------------|-------|
| Latest results | Most recent quarter: revenue, segment, margin, FCF | Driver delta |
| Guidance | Management's forward guidance, capex, buyback/dividend | Driver delta + catalysts |
| Regulation/legal | New rulings, fines, export controls | Risk driver |
| Competitive moves | Rivals' launches, share shifts, pricing, in-sourcing | Growth, margin, CAP |
| Theme/demand | Hyperscaler capex, TAM revisions, demand signals | Growth |
| Capital actions | Buybacks, insider, M&A, divestitures | Per-share value |
| Price/multiple move | Price change vs prior as-of date | Reverse-DCF re-test |
| Analyst revisions | Consensus changes and *why* | Sanity check |

Date every fetched fact and tier its source.

### Step 2 — Compute the driver delta

For each new data point, **re-anchor the stable driver ID**:

| Verdict | Meaning | Action |
|---------|---------|--------|
| **CONFIRMS** | Data is within the model's path | No change; note it |
| **STRENGTHENS** | Data moves a driver in a favorable direction | If a model input changes, re-run the engine; otherwise note sensitivity |
| **WEAKENS** | Data moves a driver unfavorably but doesn't break the thesis | If a model input changes, re-run the engine; otherwise note sensitivity |
| **BREAKS** | Data invalidates a core assumption | **Re-run the engine** with corrected input and reassess posture |

The mechanical rule is input-based, not verdict-based: any change to an
executable model input requires a fresh engine output and artifact hashes.

### Step 3 — If nothing broke: short update memo

```
Header: Company (ticker) · prior call & date · call CONFIRMED ·
        price then → now · new valid-as-of / revisit-by

1. What changed — dated developments in prose, each tagged CONFIRMS/STRENGTHENS
2. Price-implied re-test — re-run reverse_dcf.py at current price; has the gap
   widened or closed?
3. Refreshed catalyst calendar + monitoring triggers
4. Re-stamped valid-as-of / revisit-by
```

### Step 4 — If a driver broke: re-run + revised value

```
Header: Company (ticker) · prior call & date · call REVISED (X → Y) ·
        price then → now · new valid-as-of

1. What broke — state the specific assumption, the new evidence, the corrected
   input, and the new value. One paragraph. (The NVDA $240→$87 discipline.)
2. Re-run the engine with corrected input
3. New value, new rating, and MoS band only if readiness remains formal-ready;
   otherwise downgrade to preliminary with no formal call
4. Price-implied re-test at current price
5. Refreshed catalyst calendar + monitoring triggers
6. Self-audit (lightweight) before publishing
```

### Step 5 — Self-audit (lightweight)

Run the executable gates on the refreshed package and memo:

```bash
python ../../scripts/validate_assumptions.py TICKER_assumptions.json
python ../../scripts/validate_research_package.py TICKER_research_package.json --assumptions TICKER_assumptions.json
python ../../scripts/report_lint.py TICKER_update.md --strict
python ../../scripts/release_decision.py TICKER_audit_state.json --json
```

Then check:
- No second person
- Dated
- Driver delta explicit
- valid-as-of / revisit-by stamped

## Output format (Template C)

```markdown
# [TICKER] — Valuation Update
coverage_mode: refresh
valuation_archetype: [standard | financials | cyclical | holding-company]
underwriting_status: [preliminary | target_ready | ownership_ready]
disclosure_mode: [internal_research | publication_style_unverified | verified_external_circulation]
**Prior call:** [rating] · [value] · [date]
**Updated call:** [rating] · [value] · [date]
**Price:** $X → $Y ([+/-Z%])
**Valid as of:** [date] · **Revisit by:** [next catalyst]

## Developments since [prior date]
[Dated prose, each tagged CONFIRMS / STRENGTHENS / WEAKENS / BREAKS]

## Driver delta
| Driver ID | Driver | Prior | Now | Δ | Source IDs | Verdict |
|---|---|---|---|---|---|---|
| DRV-revenue-growth | Revenue growth | X% | Y% | Zpp | SRC-... | CONFIRMS |
| DRV-operating-margin | Op margin | X% | Y% | Zpp | SRC-... | STRENGTHENS |
| DRV-sales-to-capital | S-to-C | X | Y | Z | SRC-... | CONFIRMS |
| DRV-cost-of-capital | CoC | X% | Y% | Zpp | SRC-... | CONFIRMS |

## [If broke:] Revised valuation
- Corrected input: [what changed]
- New intrinsic value: $X/share (was $Y)
- New rating: [Z]
- New MoS buy-band: $A – $B

## Price-implied re-test
- Reverse DCF at current price $Y: implies [driver] = [value]
- Gap vs base: [same / wider / narrower] → [interpretation]

## Catalyst calendar
| Date | Event | Driver | Expected direction |
|------|-------|--------|-------------------|
| ...  |       |        |                    |

## Monitoring triggers
- [Metric 1] crosses [threshold] → [action]
- [Metric 2] crosses [threshold] → [action]

*Analysis, not investment advice. Data as of [date].*
```

## Integration
- Full procedure: `../../references/live-tracking.md`
- Currency layer methodology is the same document
- Template C in `../../references/output-templates.md`
- If the refresh reveals a structural story change → recommend a full Mode A rebuild
- Append the event and artifact hashes; never overwrite the prior valid state

## Adversarial Review Gate

### Review criteria
- [ ] **Every development dated:** Each new data point has a date and source tier.
  Undated development → REVISE.
- [ ] **Driver delta explicit:** All four drivers tagged CONFIRMS/STRENGTHENS/
  WEAKENS/BREAKS. "Looks fine" without delta → REVISE.
- [ ] **BREAKS triggers re-run:** If any driver is BREAKS, the engine was re-run
  and new value stated. Break without re-run → REVISE.
- [ ] **Reverse DCF re-test:** Reverse DCF run at CURRENT price (not old price).
  Skipped → REVISE.
- [ ] **Catalyst calendar updated:** Dated upcoming events with driver hit and
  expected direction. Stale calendar → REVISE.
- [ ] **Stamps refreshed:** valid-as-of updated to current date, revisit-by set
  to next catalyst. Missing → REVISE.

### Common failure modes
- Developments listed without dates
- Driver delta not explicit ("things look good")
- Break declared but engine not re-run
- Reverse DCF not re-run at current price
- Catalyst calendar copied from old report without updating

### Verdict thresholds
- **PASS:** Dated sweep, explicit delta, reverse re-test, updated calendar.
- **REVISE:** Missing dates, skipped reverse, stale calendar.
- **BLOCK:** Break ignored, wrong price used, fabricated developments.

### Self-check (run before submitting to review)
- [ ] Every development is dated and source-tiered
- [ ] Driver delta is explicit — CONFIRMS/STRENGTHENS/WEAKENS/BREAKS for each driver
- [ ] Reverse DCF re-run at current price
- [ ] Catalyst calendar updated
- [ ] valid-as-of / revisit-by re-stamped
- [ ] If a driver broke: engine re-run, new value stated, explanation in one paragraph
