**English** | [简体中文](./README_CN.md)

<p align="center">
  <h1 align="center">AnalystCollective (v2)</h1>
  <p align="center"><em>Story → Numbers → Value &nbsp;·&nbsp; A Damodaran-method fundamental equity valuation engine</em></p>
</p>

---

**AnalystCollective** is a **transparent, reproducible equity underwriting system**.
It separates **zero-LLM deterministic execution** (`ac` CLI + `src/analyst_collective/`)
from **6 focused cognitive skills** (`skills/`), enforcing strict source lineage,
7 automated Type-A gates, and 2 independent cross-model Type-B gates (`assumptions`
freeze and `final` report/PDF audit).

---

## What's New in v2

- **Unified `ac` CLI (`src/analyst_collective/`):** Replaces legacy standalone scripts with
  a single installable Python package (`pip install -e .`) and 11 subcommands:
  `ac init`, `ac fetch`, `ac sync-package`, `ac review-pack`, `ac verdict record`,
  `ac run`, `ac charts`, `ac render`, `ac release`, `ac status`, and `ac refresh`.
- **6 Cognitive Skills (consolidated from 17):**
  `underwrite-research`, `build-assumptions`, `write-report`, `type-b-review`,
  `critique-report`, and `refresh-valuation`.
- **US, Hong Kong, and China A-Share + Damodaran Ingestion (`analyst_collective.data`):**
  Automatic routing across SEC EDGAR + `yfinance` (US) and AKShare + `yfinance`
  (`.HK`, `.SS`, `.SZ`, `.BJ`), paired with live Damodaran ERP, CRP, WACC, and
  risk-free snapshots (`data/damodaran.json`).
- **2-Gate Cross-Model Verification (`analyst_collective.contracts`):**
  Every `READY` release requires independent cross-model Type-B verdicts
  (`reviewer_family != author_family`) at `assumptions` and `final`. Same-family
  self-acquittal is rejected; offline/unreviewed runs must pass `--unverified` and
  stay capped at `INTERNAL_UNVERIFIED`.
- **Per-Ticker Workspace & Archiving (`coverage/<TICKER>/`):**
  `ac refresh` snapshots prior `model/`, `report/`, and `review/` into
  `history/<YYYY-MM-DD>/` and emits a structured `data/refresh_delta.json`.

---

## Architecture: 6 Cognitive Skills + Zero-LLM `ac` CLI

```
1. underwrite-research  → ac init / ac fetch / ac status
2. build-assumptions    → ac sync-package / ac review-pack --gate assumptions
3. type-b-review (G1)   → ac verdict record --gate assumptions
4. write-report         → ac run / ac charts / ac render --verify-visual / ac review-pack --gate final
5. type-b-review (G2)   → ac verdict record --gate final → ac release
```

Standalone modes:
- **Mode B (`critique-report`):** Audit third-party research reports with quoted evidence + `ac run` replication/reverse-solve.
- **Mode C (`refresh-valuation`):** `ac refresh` -> dated sweep -> driver delta -> re-run & re-release.

### The 6 Cognitive Skills

| Skill | Role | Core `ac` Commands |
|---|---|---|
| [`underwrite-research`](skills/underwrite-research/SKILL.md) | Workspace init, US/HK/CN + Damodaran ingestion, dual classification (archetype + life cycle), 10-yr industry/company/TAM/durability research | `ac init`, `ac fetch`, `ac status` |
| [`build-assumptions`](skills/build-assumptions/SKILL.md) | Quantitative accounting adjustments (R&D, leases, SBC, cycle normalization), 4 drivers, `data/assumptions.json`, Gate 1 freeze | `ac sync-package`, `ac review-pack` |
| [`write-report`](skills/write-report/SKILL.md) | Valuation suite, 7-lens triangulation (never averaged), charts, investor-facing prose, strict lint, PDF + PNG previews, Gate 2 bundle | `ac run`, `ac charts`, `ac render`, `ac review-pack` |
| [`type-b-review`](skills/type-b-review/SKILL.md) | Independent cross-model audit on `assumptions_bundle.md` and `final_bundle.md` + `previews/page_*.png` across 8 dimensions | `ac verdict record`, `ac release` |
| [`critique-report`](skills/critique-report/SKILL.md) | Mode B: severity-ranked audit of external reports with engine replication and reverse-DCF stress | `ac init`, `ac run`, `ac render` |
| [`refresh-valuation`](skills/refresh-valuation/SKILL.md) | Mode C: archive to `history/<date>/`, compute driver deltas (`CONFIRMS`/`STRENGTHENS`/`WEAKENS`/`BREAKS`), re-run & re-release | `ac refresh`, `ac fetch`, `ac run`, `ac release` |

---

## Quick Start

```bash
# Install editable package + optional data, charts, and PDF extras
python -m venv .venv
source .venv/bin/activate
pip install -e ".[all]"

# Initialize a coverage workspace
ac init NVDA --company "NVIDIA Corporation (NVDA)" --author-family anthropic \
  --underwriting-status target_ready

# Fetch market & Damodaran data (or seed templates/assumptions.example.json offline)
ac fetch NVDA
# ac fetch 601899.SS            # China A-share via AKShare + yfinance
# ac fetch 0700.HK              # Hong Kong equity via AKShare + yfinance

# Sync provenance and export Type-B Gate 1 (assumptions) bundle
ac sync-package NVDA
ac review-pack NVDA --gate assumptions
ac verdict record NVDA --gate assumptions --in /path/to/cross_model_verdict.json
# Or for an explicit internal-only unverified draft:
# ac verdict record NVDA --gate assumptions --unverified

# Run valuation engine, render charts, lint & render PDF with page previews
ac run NVDA --price 409 --trials 20000
ac charts NVDA --theme default --lang en-US
ac render NVDA --lang en --verify-visual

# Export Type-B Gate 2 (final) bundle, record verdict, and compute release posture
ac review-pack NVDA --gate final
ac verdict record NVDA --gate final --in /path/to/final_verdict.json
ac release NVDA --json
```

Reproducing the Damodaran NVIDIA June 2023 anchor (`templates/assumptions.example.json` at `$409`):
- Intrinsic DCF value: **`$235.73/share`**
- Price percentile in Monte Carlo distribution: **~94th percentile** (`P(undervalued) ≈ 5%`)
- Reverse DCF: `$409` implies ~$489B Y10 revenue (~83% above base case)

---

## Package Structure (`src/analyst_collective/`)

| Subpackage | Responsibility |
|---|---|
| `engine/` | Core stdlib math: `inputs`, `dcf`, `monte_carlo`, `breakeven`, `reverse_dcf`, `comps`, `sotp`, `financials`, `cyclical`, `stress`, `strategic`, `credibility`, `industry_memory`, `runner` |
| `data/` | Provider registry (`edgar`, `yfinance_adapter`, `cn_hk` AKShare) + `damodaran` ERP/CRP/risk-free fetcher |
| `charts/` | Output manifest discovery, coverage profiles, 12 chart renderers (SVG + PNG), CJK font detection, themes (`default`, `goldman`) |
| `publishing/` | Strict report linter (`lint.py`) + multi-engine PDF renderer (`pdf.py`: WeasyPrint / Playwright / Chrome / Pandoc) with base64 image embedding, logo margin calculation, and PNG previews |
| `contracts/` | `research_package`, `review_bundle`, `verdict` (dynamic `author_family != reviewer_family`), `audit_state` (7 Type-A + 2 Type-B + SHA-256 hashes), `release` (`READY` / `INTERNAL_UNVERIFIED` / `DRAFT_ONLY` / `BLOCKED`) |
| `cli.py` & `workspace.py` | Unified `ac` entry point and `coverage/<TICKER>/` + `history/<date>/` lifecycle manager |

---

## Company Archetypes & Seven Valuation Lenses

`ac run --archetype <name>` dispatches by business model (`default`, `growth`, `mature`,
`young`, `cyclical`, `financials`, `holding`/`sotp`):

| Archetype | Engine Path | Key Discipline |
|---|---|---|
| **Default / Growth** | `engine.dcf` + MC + breakeven + reverse DCF | R&D-adjusted margins, segment TAM x share, `terminal_growth <= risk_free_rate` |
| **Financials** (banks, insurers) | `engine.financials` (`RIM` ≡ `DDM`) + `engine.stress` | Excess return `(ROE - Ke) x BV`, 5 coherent macro stress regimes |
| **Cyclicals / Commodities** | `engine.cyclical` / normalized `engine.dcf` | Mid-cycle margins & price deck, cost-curve anchor, cycle-point reverse DCF |
| **Pre-profit / Young** | `engine.dcf` + failure branch | Negative-to-positive margin glide, `failure_probability`, wide MC distribution |
| **Mature / Declining** | `engine.dcf` (low/neg growth) | Working-capital release, payout funding test, near-term cash dominance |
| **Holding-Co / Multi-Segment** | `engine.sotp` + core `engine.dcf` | Core operating DCF + portfolio mark-to-market with haircuts + net cash (stub P/E check) |

All reports triangulate across **7 lenses without averaging** (Intrinsic DCF, Monte Carlo,
Breakeven, Reverse DCF, Comps, SOTP, Bear/Skeptic) to isolate the **dispute locus** and
state a falsifiable **variant perception** with a **margin-of-safety buy-band**.

---

## Repository Layout

```
AnalystCollective/
├── SKILL.md                  # Top-level orchestrator & routing rules
├── pyproject.toml            # Package metadata (`ac` entry point, optional extras)
├── skills/                   # 6 cognitive skills
│   ├── underwrite-research/SKILL.md
│   ├── build-assumptions/SKILL.md
│   ├── write-report/SKILL.md
│   ├── type-b-review/SKILL.md
│   ├── critique-report/SKILL.md
│   └── refresh-valuation/SKILL.md
├── src/analyst_collective/   # Zero-LLM engine, data, charts, publishing, contracts, CLI
├── references/               # Damodaran methodology, playbooks, contracts, loop protocol
├── templates/                # Worked JSON/MD examples & JSON schemas
├── tests/                    # Automated test suite (`pytest`)
├── evals/                    # Skill evaluation cases (`evals.json`)
├── agents/                   # Agent metadata (`openai.yaml`)
└── README.md / README_CN.md
```

---

## Guardrails

- **Analysis, not personalized investment advice.** Always state `underwriting_status`, `disclosure_mode`, and data dates.
- **Zero unverified external release:** External circulation requires `READY` (all 7 Type-A PASS + independent cross-model Type-B PASS at both gates + `disclosure_verified_by_user == true`).
- **No same-family self-acquittal:** Type-B verdicts require `reviewer_family != author_family` or explicit `--unverified` marking (`INTERNAL_UNVERIFIED`).
- **Numbers ledger & strict lint:** Every material figure needs a `SRC-...` ID, T0-T4 tier, unit, and as-of date.

## License

MIT — see [LICENSE](LICENSE).
