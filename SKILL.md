---
name: equity-research-analyst
description: >
  Fundamental public-equity underwriting in a story-to-numbers-to-value style.
  Use for company initiation, focused valuation, report critique, valuation
  refreshes, and research packages for listed US, HK, and China A-share
  companies, including cyclical, financial, young-growth, holding-company,
  SOTP, and strategic-value cases.
---

# Equity Research Analyst (AnalystCollective v2)

Route the request to the smallest workflow that can support the decision. The
skill produces an evidence-backed research artifact, not personalized investment
advice and not a substitute for the user's compliance process.

## Route the request

Choose one `coverage.mode` before research begins:

| Mode | Use when | Hero artifact |
|---|---|---|
| `full_initiation` | A new name needs complete underwriting | Research report + PDF |
| `focused_valuation` | The question is mainly value, expectations, or scenarios | Valuation memo/model |
| `critique` | A third-party report or thesis must be challenged | Severity-ranked critique |
| `refresh` | Prior work needs new facts, price, or assumptions | Update memo |
| `research_skeleton` | Data access is incomplete or the user wants a starting pack | Sourced research skeleton |

Also record `coverage.audience`: `long_only`, `buy_side`, `sell_side`,
`model_first`, or `general`. Ask only when issuer/security, as-of date, or
circulation intent would materially change the result.

Do not route simple live-price retrieval, portfolio optimization, personal trade
instructions, or private-company diligence through this full workflow.

## Required contracts

Read these before running the active workflow:

- `references/publishing-contract.md` for language lock, T0-T4 source tiers,
  chart paths, cyclical normalization, and release checks.
- `references/research-package-contract.md` for source IDs, market snapshot,
  assumption lineage, conflicts, readiness, and disclosure modes.
- `references/loop-protocol.md` and `references/cross-model-guide.md` for the
  7 Type-A gates and 2 Type-B cross-model gates (`assumptions` and `final`).

If the thesis invokes national strategy, critical infrastructure, key minerals,
energy/maritime security, or domestic substitution, also read
`references/strategic-value.md`.

## Architecture: 6 Cognitive Skills + Zero-LLM `ac` CLI

All deterministic math, data fetching, schema validation, bundle export, chart
rendering, strict linting, PDF rendering, release gating, and workspace
archiving execute via the zero-LLM `ac` CLI (`src/analyst_collective/`).
Cognitive judgment lives in 6 focused skills under `skills/`:

| Skill | Role | Primary `ac` CLI commands |
|---|---|---|
| `skills/underwrite-research/SKILL.md` | Workspace setup, US/HK/CN + Damodaran ingestion, dual classification, industry/theme/company/durability research | `ac init`, `ac fetch`, `ac status` |
| `skills/build-assumptions/SKILL.md` | Accounting adjustments, 4 drivers, `data/assumptions.json`, provenance sync, Gate 1 bundle | `ac sync-package`, `ac review-pack --gate assumptions` |
| `skills/write-report/SKILL.md` | Valuation suite, 7-lens triangulation, chart/PDF rendering, investor prose, Gate 2 bundle | `ac run`, `ac charts`, `ac render`, `ac review-pack --gate final` |
| `skills/type-b-review/SKILL.md` | Independent cross-model audit on Gate 1 (`assumptions`) and Gate 2 (`final` + `previews/page_*.png`) | `ac verdict record`, `ac release` |
| `skills/critique-report/SKILL.md` | Mode B: audit third-party reports with quoted evidence + engine replication/reverse-solve | `ac init`, `ac run`, `ac render` |
| `skills/refresh-valuation/SKILL.md` | Mode C: archive to `history/<date>/`, compute driver deltas, re-run & re-release | `ac refresh`, `ac fetch`, `ac run`, `ac release` |

## Produce workflow (`full_initiation` / `focused_valuation`)

### 1. Initialize workspace, fetch data, and research (`underwrite-research`)

```bash
ac init <TICKER> --company "<Company Name>" --author-family <anthropic|openai|google> \
  --underwriting-status preliminary --circulation-status internal --lang <en-US|zh-CN>
ac fetch <TICKER> [--financials] [--domicile "United States"] [--offline]
```

`ac fetch` creates `coverage/<TICKER>/`, routes automatically (`edgar` ->
`yfinance` for US; `cn_hk` [AKShare] -> `yfinance` for `.SS`/`.SZ`/`.BJ`/`.HK`),
pulls Damodaran ERP/CRP/risk-free inputs into `data/damodaran.json`, and seeds
`data/research_package.json`. Verify load-bearing numbers against T0/T1 filings,
preserve disagreements in `conflicts[]`, and complete dual classification
(archetype + life-cycle phase), 10+ yr industry history + leader rotation,
dual-path TAM x share build (with Big Market Delusion check), 10-yr company
trajectory + >50% drawdowns + SBC dilution, and R&D-adjusted ROIC/CAP durability.

Missing identity, price timestamp/currency, diluted shares, or capital bridge is
a formal-target blocker. Continue only as `preliminary` ("No formal rating or
target") until cleared.

### 2. Build assumptions and clear Type-B Gate 1 (`build-assumptions` -> `type-b-review`)

Compute accounting adjustments numerically first (R&D capitalization, operating
leases, cyclical/one-off normalization, SBC dilution), then populate
`coverage/<TICKER>/data/assumptions.json` (using the archetype template under
`templates/`). Sync provenance and export the Gate 1 review bundle:

```bash
ac sync-package <TICKER>
ac run <TICKER> --price <PRICE> [--archetype <archetype>]
ac review-pack <TICKER> --gate assumptions
```

Route `coverage/<TICKER>/review/bundles/assumptions_bundle.md` to an independent
cross-model reviewer (`skills/type-b-review/SKILL.md`, `reviewer_family != author_family`)
and record the verdict:

```bash
ac verdict record <TICKER> --gate assumptions --in <verdict.json> --author-family <family>
```

If no independent cross-model reviewer is reachable, record an explicit internal
draft only (`--unverified`); never issue a same-family Type-B pass.

### 3. Value, triangulate, chart, write, and render (`write-report`)

Run the deterministic suite, build charts, write `coverage/<TICKER>/report/report.md`,
and render the PDF + page previews:

```bash
ac run <TICKER> --price <PRICE> [--archetype <archetype>] [--comps <comps.json>] [--sotp <sotp.json>] [--strategic <strategic.json>]
ac charts <TICKER> [--theme default|goldman] [--lang <en-US|zh-CN>]
ac render <TICKER> [--style professional|bw|internal] [--lang <en|zh>] --verify-visual
ac review-pack <TICKER> --gate final
```

- **Triangulation:** Compare all 7 lenses side-by-side without averaging. State
  the specific dispute locus, falsifiable variant perception, diligence
  concentration, dated `revisit-by` catalyst, and margin-of-safety buy-band.
- **Strategic value:** When applicable, pass `--strategic <strategic_input.json>`
  to `ac run`; separate shareholder-capturable benefits, obligations, and
  excluded national/social externalities.
- **Chart syntax:** Flat extensionless `![](figs/<TICKER>_<kind>)` followed by an
  italic caption paragraph.
- **Language & voice:** Lock `report_lang`; zero second-person ("you"/"你"),
  zero emoji, prose-dominant, validated posture upfront, mode-appropriate
  disclosure block, and Numbers Ledger (Appendix A).

### 4. Clear Type-B Gate 2 and compute release posture (`type-b-review` -> `ac release`)

An independent cross-model reviewer reads `review/bundles/final_bundle.md` AND
inspects `report/previews/page_*.png`, scores all 8 dimensions
(`FINAL_AUDIT_DIMENSIONS`), and records the final verdict:

```bash
ac verdict record <TICKER> --gate final --in <verdict.json> --author-family <family>
ac release <TICKER> --json
```

`ac release` aggregates all 7 Type-A gates (`assumptions`, `research_package`,
`valuation`, `lint`, `charts`, `pdf`, `artifacts` SHA-256 hashes) plus both
Type-B verdicts into `review/audit_state.json` and emits the non-waivable
decision: `READY`, `INTERNAL_UNVERIFIED`, `DRAFT_ONLY`, or `BLOCKED`.

## Release postures and disclosure modes

- **Underwriting status:** `preliminary` (draft only, no formal rating/target),
  `target_ready` (identity, market snapshot, capital bridge, provenance, and
  conflicts pass), `ownership_ready` (`target_ready` + liquidity, catalysts,
  thesis breakers, monitoring). Never infer personalized position size.
- **Disclosure modes:** `internal_research` (sources, limitations, risks, dates,
  not-advice disclaimer), `publication_style_unverified` (house style, explicitly
  not cleared for external circulation), `verified_external_circulation` (full
  Appendix B only after user confirms analyst/firm identity, conflicts, and
  rating distribution).
- No retry limit can waive a failed Type-A gate, unresolved `CRITICAL`, or
  unverified external disclosure.

## Mode B (`critique-report`) and Mode C (`refresh-valuation`)

- **Critique (`skills/critique-report/SKILL.md`):** Extract claims/inputs, score
  the rubric with quoted evidence, replicate and reverse-solve via `ac run`,
  write Template B memo, and rank findings by severity.
- **Refresh (`skills/refresh-valuation/SKILL.md`):** Run `ac refresh <TICKER>` to
  archive `model/`, `report/`, `review/` into `history/<date>/` and emit
  `data/refresh_delta.json`; run `ac fetch` + dated sweep; mark drivers
  `CONFIRMS`/`STRENGTHENS`/`WEAKENS`/`BREAKS`; re-run `ac run` at current price
  and re-clear gates.
