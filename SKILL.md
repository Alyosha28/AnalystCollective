---
name: equity-research-analyst
description: >
  Fundamental public-equity underwriting in a story-to-numbers-to-value style.
  Use for company initiation, focused valuation, report critique, valuation
  refreshes, and research packages for listed companies, including cyclical,
  financial, young-growth, holding-company, SOTP, and strategic-value cases.
---

# Equity Research Analyst

Route the request to the smallest workflow that can support the decision. The
skill produces an evidence-backed research artifact, not personalized investment
advice and not a substitute for the user's compliance process.

## Route the request

Choose one `coverage.mode` before research begins:

| Mode | Use when | Hero artifact |
|---|---|---|
| `full_initiation` | A new name needs complete underwriting | Research report |
| `focused_valuation` | The question is mainly value, expectations, or scenarios | Valuation memo/model |
| `critique` | A third-party report or thesis must be challenged | Severity-ranked critique |
| `refresh` | Prior work needs new facts, price, or assumptions | Update memo |
| `research_skeleton` | Data access is incomplete or the user wants a starting pack | Sourced research skeleton |

Also record `coverage.audience`: `long_only`, `buy_side`, `sell_side`,
`model_first`, or `general`. If the user does not specify a mode, infer the
narrowest one from the requested deliverable. Ask only when issuer/security,
as-of date, or circulation intent would materially change the result.

Do not route simple live-price retrieval, portfolio optimization, personal trade
instructions, or private-company diligence through this full workflow.

## Required contracts

Read these before running the active workflow:

- `references/publishing-contract.md` for language, T0-T4 source tiers,
  chart paths, cyclical normalization, and release checks.
- `references/research-package-contract.md` for source IDs, market snapshot,
  assumption lineage, conflicts, readiness, and disclosure modes.
- `references/loop-protocol.md` when iterative or cross-review gates are used.

If the thesis invokes national strategy, critical infrastructure, key minerals,
energy security, maritime/logistics security, domestic substitution, or another
policy bottleneck, also read `references/strategic-value.md`.

## Stage map

Stage IDs are stable; child skills should refer to IDs rather than step numbers.

| Stage ID | Sub-skill | Purpose |
|---|---|---|
| `risk-inputs` | `fetch-damodaran-data` | Current ERP, CRP, beta, WACC, and risk-free inputs |
| `classify` | `classify-archetype` | Business archetype and life-cycle phase |
| `industry` | `analyze-industry` | Cycle, structure, margins, leader rotation |
| `theme` | `analyze-theme` | TAM, value chain, demand and competitive map |
| `company` | `analyze-company` | Business model, moat, history, drawdowns, management |
| `assumptions` | `build-assumptions` | Story-to-driver translation and model inputs |
| `valuation` | `run-valuation` | DCF, reverse DCF, scenarios, comps, SOTP as applicable |
| `durability` | `durability-check` | ROIC-WACC spread, CAP, RONIC fade, moat threats |
| `triangulation` | `triangulate` | Variant perception and dispute locus |
| `charts` | `generate-charts` | Decision-useful charts from validated JSON |
| `report` | `write-report` | Investor-facing artifact |
| `pre-render-audit` | `self-audit` | Model, evidence, lint, and chart gates |
| `render` | `generate-pdf` | PDF, previews, and visual inspection |
| `post-render-audit` | `self-audit` | PDF integrity, visual review, and artifact hashes |
| `release` | `release_decision.py` | Non-waivable final posture |

Shared utilities:

- `research`: coordinate web research, source cards, and fact checks.
- `fetch-data`: create a financial-data skeleton; connector success never
  substitutes for filing verification.

Analysis skills send research briefs to `research`; avoid uncoordinated duplicate
searches that erase source identity or conflict history.

## Produce workflow

### 1. Establish identity, snapshot, and readiness

Create `TICKER_research_package.json` before a formal valuation. Record:

- company, ticker, exchange, security type, reporting currency, and ADR ratio if relevant;
- current price with timestamp and currency;
- dated risk-free rate (and ERP/CRP where applicable) with source IDs;
- diluted shares with date, cash, debt, leases/non-controlling interests where material;
- stable source IDs, source type, T0-T4 reliability tier, as-of/retrieval dates;
- `underwriting_status`: `preliminary`, `target_ready`, or `ownership_ready`;
- `circulation_status`: `internal` or `external`;
- disclosure mode and any user-verified disclosure context.

Run:

```bash
python scripts/validate_research_package.py TICKER_research_package.json
```

Missing identity, price timestamp/currency, diluted shares, or the EV bridge is a
formal-target blocker. Continue only as `preliminary`; label the output "No formal
rating or target" until the blocker is cleared.

### 2. Classify and research

Run `risk-inputs` and `classify`, then research `industry` and `theme` in parallel
when useful. Run `company` with that context. Preserve disagreements between
sources in the conflict register; do not silently choose the convenient value.

Consistency gate: industry structure, company moat, TAM/share path, capital needs,
and life-cycle classification must agree or route the issue back to its source.

For strategic sectors, distinguish a cyclical swing from a regime shift in demand,
supply security, financing, or state-aligned capital allocation.

### 3. Build and validate assumptions

Run `assumptions`. Every material engine input must have an entry in the research
package assumption register with value, unit, period/as-of date, evidence label,
source IDs, basis, and transformation. Use `_provenance_file` in assumptions JSON
only as a pointer; keep provenance in the sidecar.

Run the research-package cross-check plus the validator/engine pair for the
classified archetype. `validate_assumptions.py` is the intrinsic-DCF contract;
Financials and SOTP inputs must use their own engines and must not be forced into
that schema.

```bash
python scripts/validate_assumptions.py TICKER_assumptions.json
python scripts/validate_research_package.py TICKER_research_package.json --assumptions TICKER_assumptions.json
```

Do not capitalize a cyclical peak or trough. Normalize a full cycle, defend price
and cost decks, separate maintenance/growth capex, and test trough survival.

### 4. Value and interpret

Run `valuation`, then `durability` and `triangulation`.

Required when applicable:

- intrinsic value and terminal-value share;
- reverse DCF / price-implied expectations;
- low/base/high scenarios or Monte Carlo with reproducible parameters;
- breakeven conditions and margin-of-safety band;
- relative valuation, SOTP, or archetype-specific cross-check;
- variant perception: what the market believes, what differs, why, and what
  observation would falsify the call.

Do not average conflicting valuation lenses. Explain which lens answers which
question and locate the disagreement.

If strategic value is claimed, use `scripts/strategic_value.py` to separate:

1. shareholder-capturable benefits through cash flow, WACC, option value, or distributions;
2. strategic obligations or policy constraints as negative value; and
3. national/social externalities outside the target price.

National importance is never a blank valuation premium.

### 5. Charts, report, pre-render audit, render, and release

Run `charts` only from validated engine outputs. The path contract is flat:

```markdown
![](figs/<TICKER>_<kind>)
```

No extension and no ticker subdirectory. The renderer resolves SVG first, PNG second.

Run `report`, then:

```bash
python scripts/report_lint.py TICKER_report.md --strict
python scripts/validate_research_package.py TICKER_research_package.json --assumptions TICKER_assumptions.json
```

Run `pre-render-audit`, then `render`, then `post-render-audit`. This ordering is
mandatory: pre-render checks cannot claim that a PDF passed, and PDF generation
cannot require a post-render verdict. Inspect previews for language consistency,
CJK fonts, chart embedding, first-page posture, page numbers, and overlap.

Save an `equity-audit-state.v1` artifact only after the post-render checks and
compute the non-waivable final decision:

```bash
python scripts/release_decision.py TICKER_audit_state.json --json
```

## Release postures

- `preliminary`: may circulate internally as a clearly labelled draft; no formal
  rating, target, or ownership-ready conclusion.
- `target_ready`: identity, market snapshot, capital bridge, material input
  provenance, and conflicts pass; a formal value/rating may be stated.
- `ownership_ready`: `target_ready` plus liquidity, catalyst/revisit window,
  thesis breakers, and monitoring state. Do not infer personalized position size.

The retry budget never changes a gate result. Type-A failure, unresolved CRITICAL,
unverified external disclosures, or a readiness blocker ends in `BLOCKED` or
`DRAFT_ONLY`. It cannot be converted into publishable work by adding a caveat.

Type-B review may be marked `UNVERIFIED` when independent review is unavailable,
but only if all Type-A gates pass and the posture remains appropriate.

## Disclosure modes

- `internal_research`: factual provenance, limitations, risks, and not-advice
  disclaimer. Do not fabricate Reg AC, firm conflicts, or rating distribution.
- `publication_style_unverified`: polished format, explicitly not cleared for
  external circulation; no factual certification or negative conflict assertions.
- `verified_external_circulation`: use the full disclosures template only after
  the user supplies and verifies analyst/firm identity, conflicts, compensation
  context, rating distribution, and jurisdiction-specific requirements.

## Critique workflow

Use `critique-report`: extract thesis and key inputs, rerun what matters, score the
rubric, lead with severity-ranked findings, and state the evidence or assumption
change that would alter the verdict. Never inherit the source report's confidence.

## Refresh workflow

Use `refresh-valuation`: sweep developments since the last valid-as-of date, mark
each stable driver ID as `CONFIRMS`, `STRENGTHENS`, `WEAKENS`, or `BREAKS`, update
only affected components, and preserve prior state. Re-run the same package,
assumption, lint, readiness, and disclosure gates.

## Deliverables

Choose one hero artifact and keep companions subordinate:

- hero: report, focused valuation memo, critique, or refresh memo;
- companion: model/assumptions JSON and `TICKER_research_package.json`;
- support: valuation JSON, charts, source cards, conflict register, and PDF.

Every material number needs a stable source ID, tier, as-of date, unit/currency,
and an inspectable transformation. Bear and bull cases need comparable rigor.
