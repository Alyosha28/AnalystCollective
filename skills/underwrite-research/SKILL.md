---
name: underwrite-research
description: >
  Deep fundamental research and classification for equity underwriting: initialize
  workspace and fetch US/HK/CN + Damodaran data via `ac`, classify business
  archetype and corporate life-cycle phase, analyze industry cycles and leader
  rotation, build dual-path segment TAM x share models, analyze company moat and
  10-year drawdowns, and underwrite terminal durability (ROIC-WACC, CAP, RONIC fade).
---

# Underwrite Research

**Pipeline stage:** `research`. Consolidates workspace initialization, data ingestion,
archetype/life-cycle classification, industry analysis, theme/TAM modeling, company
deep-dive, and terminal durability underwriting into one coherent research pack.

## 1. Initialize Workspace and Fetch Baseline Data

Run the zero-LLM CLI to create `coverage/<TICKER>/` and populate `data/fetch_skeleton.json`,
`data/damodaran.json`, and the initial `data/research_package.json`:

```bash
ac init <TICKER> --company "<Company Name>" --author-family <anthropic|openai|google> \
  --underwriting-status preliminary --lang <en-US|zh-CN>
ac fetch <TICKER> [--financials] [--domicile "United States"] [--offline]
ac status <TICKER>
```

Provider routing is automatic (`edgar` -> `yfinance` for US tickers; `cn_hk` [AKShare] ->
`yfinance` for `.SS`/`.SZ`/`.BJ`/`.HK` tickers). Connector success never substitutes for
filing verification: verify load-bearing figures against T0/T1 filings, retain competing
numbers in `research_package.json` `conflicts[]`, and assign stable `SRC-...` IDs with
orthogonal `source_type`, `reliability_tier` (T0-T4), `evidence_label`, `as_of`,
`retrieved_at`, and `freshness_status`. Never relabel a derived proxy as `provider_consensus`.

## 2. Dual Classification (Archetype + Life-Cycle Phase)

Lock both dimensions before modeling (`references/methodology-lifecycle.md`):

| Archetype | Defining trait | Engine dispatch (`ac run`) | Playbook |
|---|---|---|---|
| `default` / `growth` | Earns operating margin on goods/services | FCFF DCF + MC + breakeven + reverse DCF | `references/playbook-default.md` |
| `financials` | Balance sheet IS the product (spread/underwriting) | Residual income `(ROE - Ke) x BV` + DDM + 5-regime stress | `references/playbook-financials.md` |
| `cyclical` | Commodity/cyclical price-taker; margins cycle with macro | Normalized mid-cycle DCF + price/cost deck | `references/playbook-cyclical.md` |
| `young` | Pre-profit / pre-scale with material failure risk | FCFF + negative-to-positive margin glide + failure branch | `references/playbook-young.md` |
| `mature` | Flat-to-declining, high payout, low reinvestment | Inverted FCFF + liquidation/breakup cross-check | `references/playbook-mature.md` |
| `holding` / `sotp` | Operating core + large investment portfolio or distinct segments | SOTP + core DCF | `references/holding-company-sotp.md`, `references/segment-level-sotp.md` |

**Non-negotiable classification checks:**
- **Financials trap:** Card networks, exchanges, rating agencies, asset managers, and pure-fee
  fintechs earn fees/take-rates on others' flow, not balance-sheet spreads. Use `default`.
- **Operating-segment vs holding-co SOTP:** Hardware+software hybrids (material software >5%
  with >5pp margin or >2x capital-intensity gap) keep their operating archetype with a
  multi-segment SOTP flag; do not misclassify them as `holding`.
- **6 Life-Cycle Phases:** `Start-Up` (<$10M rev), `Young Growth` (lossmaking), `High Growth`
  (30%+ rev growth, turning profitable), `Mature Growth` (5-30% growth), `Mature Stable`
  (0-5% growth, high payout), `Decline` (shrinking market). For cyclicals, classify phase on
  through-cycle economics, not spot boom/bust.

## 3. Industry, Theme, Company, and Durability Rigor

Produce a structured research note covering four interlocking layers (every material figure
cited with `SRC-...`, tier, and date):

1. **Industry & Macro**
   - 10+ years of aggregate revenue growth and margin cycle (state current cycle position).
   - Market concentration (top-3/5/10 share) and entry barriers.
   - **Leader rotation table** (2015 / 2020 / Today top 5 players by revenue + share shifts).
   - Historical sector valuation multiples (10+ year EV/Revenue, EV/EBITDA, or P/E range).
2. **Theme, TAM & Competitive Map**
   - Identify the 1-2 decisive swing factors and ecosystem value-chain surplus capture.
   - **Dual-path segment revenue build:** (a) top-down `TAM x share` (today -> Y5 -> Y10) and
     (b) bottom-up `units x ASP` capped by physical/supply capacity. Interpret the gap.
   - **"Big Market Delusion" check:** sum implied Y10 revenues of all credible peers vs plausible
     total TAM; flag if >100%. Growth must glide to `<= risk_free_rate` by Y10.
   - Specific competitive matrix (named competitors, named battlefields, threat level).
3. **Company Deep-Dive**
   - Segment revenue decomposition (% mix, unit economics, gross margin, top-3 customer concentration).
   - **Moat decomposition:** >=4 named components (network effects, switching costs, IP, scale,
     regulatory, brand/data) with 1-5 strength, named erosion threat, and monitorable indicator.
   - **10-year financial trajectory** + **near-death drawdowns** (>50% decline episode, root cause,
     and recovery narrative).
   - Company-specific structural risks (mechanism, probability, driver impact, leading indicator).
   - Capital allocation record and **quantified 5-year SBC share dilution rate**.
4. **Durability & Terminal Underwriting**
   - **R&D-adjusted ROIC vs WACC spread** (flag prominently if ROIC < WACC, where growth destroys value).
   - **Competitive Advantage Period (CAP)** defended against moat components and industry leader rotation.
   - **RONIC fade path** (current ROIC -> Y5 -> `terminal_roc <= current ROIC`).
   - **Terminal sensitivity:** impact of CAP +/-5 years and `terminal_roc` +/-2pp.

If the thesis invokes national strategy, critical minerals, energy/maritime security, or policy
bottlenecks, read `references/strategic-value.md` and separate shareholder-capturable channels,
strategic obligations, and excluded national externalities.

## Self-Check Before Handing Off to `build-assumptions`

- [ ] `ac fetch` / `ac status` run; `data/research_package.json` populated with `SRC-...` sources and conflicts.
- [ ] Financials fee-vs-spread trap checked; archetype and life-cycle phase align.
- [ ] Industry spans 10+ years with a real leader-rotation table and historical multiples.
- [ ] Dual-path segment revenue build + Big Market Delusion check completed.
- [ ] Company moat decomposed with threats, >=1 >50% drawdown documented, and SBC dilution quantified.
- [ ] R&D-adjusted ROIC-WACC spread, CAP, RONIC fade, and terminal sensitivity documented.
