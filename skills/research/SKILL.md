---
name: research
description: >
  Shared research agent — the single point for all web research, data gathering,
  and fact-checking in the equity-research-analyst pipeline. Invoked by any sub-skill
  that needs sourced, dated information. Maintain stable source IDs, evidence
  labels, conflict history, and field-level lineage in the research package.
---

# Research Agent (Shared Utility)

**Pipeline position:** Shared — invoked by any sub-skill that needs external data.
Centralizes all web research so analysis sub-skills stay focused on analysis.

## Why a dedicated research agent

Without this, every analysis sub-skill duplicates research instructions ("use
web search," "cite sources," "date every fact"). That leads to inconsistent
sourcing quality and makes it hard to upgrade research methodology.

This agent is the **single point** for:
- Web searching and fact-gathering
- Source annotation and tiering
- Data recency verification
- Cross-referencing claims against primary sources

## Input

The calling sub-skill provides a **research brief**:

```json
{
  "topic": "What to research (specific, not vague)",
  "depth": "standard",
  "time_range": "last 5 years",
  "required_data_points": ["list", "of", "specific", "numbers", "needed"],
  "sources_preferred": ["filings", "industry reports", "news"],
  "calling_skill": "analyze-industry"
}
```

## Research modes

| Depth | When to use | Tools | Expected output |
|-------|------------|-------|----------------|
| **quick** | Single fact check, current price, latest quarter revenue | web search × 1-2 | 1-2 sourced data points |
| **standard** | Sub-skill research (industry data, company history, TAM) | web search × 3-5 + web fetch × 1-2 | Multiple sourced data points with cross-references |
| **deep** | Material facts for valuation drivers, contested claims | deep research workflow if available + web search verification | Comprehensive, multi-source, cross-verified |

## Research workflow

### 1. Parse the brief
- What exactly is being asked? (Not "NVIDIA" but "NVIDIA's Data Center segment revenue Q1 FY2025")
- What depth is required?
- What's the acceptable data vintage?

### 2. Execute the search

**Standard path (most sub-skill research):**
```
web search × 2-3 (different angles)
    ↓
Identify primary sources (filings, earnings calls, industry reports)
    ↓
web fetch primary sources for exact numbers
    ↓
Cross-reference: do independent sources agree on the key numbers?
    ↓
If material numbers diverge: retain both in the conflict register, then state the
working value and resolution basis; never overwrite the disagreement silently
```

**Deep path (valuation-critical facts):**
```
Invoke deep research workflow if available with the specific question
    ↓
Extract the key data points + source list
    ↓
web search to independently verify the 2-3 most critical numbers
    ↓
Flag any deep research claims that can't be independently confirmed
```

### 3. Annotate every finding

Every data point returned MUST carry:
```json
{
  "source_id": "SRC-NVDA-10K-2024",
  "value": 26914,
  "unit": "USD millions",
  "period": "FY2024",
  "source_type": "exchange_filing",
  "reliability_tier": "T0",
  "evidence_label": "reported",
  "title": "NVIDIA 10-K FY2024",
  "locator": "https://...",
  "as_of": "2024-01-28",
  "retrieved_at": "2026-07-20T10:00:00+08:00",
  "freshness_status": "current",
  "cross_referenced": true,
  "cross_reference_source_ids": ["SRC-NVDA-DATA-2024"]
}
```

Use the T0-T4 reliability tiers in
`../../references/publishing-contract.md`. Keep these orthogonal:

- `source_type`: filing, regulatory data, company primary, consensus provider,
  industry body, news, aggregator, derived work, proxy, and so on;
- `reliability_tier`: T0-T4;
- `evidence_label`: reported, management guidance, provider snapshot, provider
  consensus, derived calculation, model assumption, or derived proxy;
- `freshness_status`: current, stale, or not applicable;
- confidence: high, medium, or low when useful.

Connector success, search-result snippets, and provider availability are not
evidence classes. Never relabel a calculation or proxy as provider consensus.

### 4. Flag what's NOT found

Research that finds nothing useful is still useful — it tells the analyst the
data gap exists. Always report:
- What was searched for but NOT found
- What data exists but is stale (beyond acceptable vintage)
- What data is behind paywalls (exists but inaccessible)
- Provider attempt state: available, partial, empty, unavailable, or error

## Output format

```markdown
## Research: [topic]
**Depth:** standard | **Date of search:** [today]

### Findings
| ID | Data point | Value | Unit/period | Source ID | Tier/label | As-of | Cross-ref |
|---|---|---|---|---|---|---|---|
| 1 | ... | ... | ... | ... | ... | ... | ... |

### Key narrative
[2-3 sentences synthesizing what the data says, with sources woven in]

### Data gaps
- [What was searched for but not found]
- [What exists but is stale]

### Source reliability note
[If any source has a reliability concern (biased, secondary reporting, paywalled preview), state it]

### For the calling sub-skill
[Specific implications: which numbers are solid enough for the valuation, which need
further confirmation, what low/base/high range is supported by the data]
```

Also update `TICKER_research_package.json`: source register, assumption/evidence
entries, and conflict register. A prose source list alone is not lineage.

## Which sub-skills invoke this

| Calling sub-skill | Typical research brief | Depth |
|-------------------|----------------------|-------|
| `/analyze-industry` | "Industry aggregate revenue 2015-2025, top-5 market shares each 5 years, historical EV/Revenue multiples" | deep |
| `/analyze-company` | "Company 10-year financials, historical stock price drawdowns, segment revenue breakdown, SBC dilution" | deep |
| `/analyze-theme` | "TAM estimates for [segment], competitor revenue and market share, hyperscaler capex guidance" | deep |
| `/build-assumptions` | "Current riskfree rate, industry beta, sector average cost of capital, peer margins" | standard |
| `/run-valuation` | "Current stock price, shares outstanding (latest filing), peer multiples for comps" | quick |
| `/refresh-valuation` | "Last 2 quarters: earnings, guidance changes, competitor moves, analyst revisions" | standard |
| `/critique-report` | "Verify key claims in the report being audited: are the TAM numbers real? Is the margin target plausible?" | standard |
| `/fetch-data` | "Company financials skeleton" | standard |

## Adversarial Review Gate

### Review criteria
- [ ] **Every data point annotated:** stable source ID, value, unit/period,
  source type, T0-T4 tier, evidence label, locator, as-of, and retrieval date.
  Missing annotation → REVISE.
- [ ] **Cross-referencing attempted:** At least 2 independent sources for
  valuation-critical numbers (>5% of intrinsic value sensitivity). Single-source
  critical data → REVISE (flag as single-source risk).
- [ ] **Recency:** Data is within the acceptable vintage for the brief.
  Stale data → flag prominently, do not silently use.
- [ ] **Tier accuracy:** T0 only for actual filing/regulatory facts. Aggregator
  data tagged T0 → REVISE.
- [ ] **Conflict retention:** materially different values remain inspectable with
  resolution basis. Silent overwrite → BLOCK.
- [ ] **Lineage gate:** source IDs and material assumptions pass
  `validate_research_package.py`.
- [ ] **Data gaps reported:** What was searched for but not found is stated.
  Silent omission → REVISE.
- [ ] **Source reliability:** Paywalled, biased, or secondary sources flagged.

### Common failure modes
- Numbers without sources (most common — "the AI market is $500B")
- Aggregator data passed off as T0/filing-verified
- Derived proxy passed off as provider consensus
- Stale data used without flagging
- Single-source critical numbers without cross-reference
- Search too narrow (one angle, missing the obvious counter-source)

### Verdict thresholds
- **PASS:** All data annotated, cross-referenced for critical numbers, gaps reported.
- **REVISE:** Missing annotations, stale data, no cross-reference on critical data.
- **BLOCK:** Fabricated sources, completely wrong data, or search so shallow it
  missed publicly available filings.

## Self-check (run before submitting to review)
- [ ] Every data point has stable source ID and structured provenance
- [ ] Critical numbers (>5% value sensitivity) cross-referenced with 2+ sources
- [ ] Data recency is within acceptable vintage
- [ ] Data gaps explicitly reported
- [ ] Source reliability concerns flagged
- [ ] Output explicitly states implications for the calling sub-skill
- [ ] Research package source/conflict registers are updated and validate
