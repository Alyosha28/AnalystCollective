---
name: write-report
description: >
  Run the deterministic valuation suite, triangulate all 7 valuation lenses
  without averaging, render charts and PDF with visual verification, compose
  the investor-facing report under coverage/<TICKER>/report/report.md, and
  export the final Type-B review bundle via `ac review-pack --gate final`.
---

# Write Report (Valuation, Triangulation, Charts, Prose, PDF)

**Pipeline stage:** `report` (Type-B Gate 2 preparation). Merges multi-lens triangulation,
chart generation, investor-facing report authoring, strict lint, and PDF/preview rendering
on top of the zero-LLM `ac` CLI.

## 1. Run Engine Suite and Charts

After Gate 1 (`assumptions`) is frozen, run the deterministic valuation and charting pipeline:

```bash
ac run <TICKER> --price <PRICE> [--archetype <archetype>] [--comps <comps.json>] [--sotp <sotp.json>] [--strategic <strategic.json>]
ac charts <TICKER> [--theme default|goldman] [--lang <en-US|zh-CN>]
```

- `ac run` validates `data/assumptions.json`, dispatches by archetype, and writes deterministic
  JSON files to `coverage/<TICKER>/model/engine_outputs/` (`dcf.json`, `mc.json`, `breakeven.json`,
  `reverse_dcf.json`, plus `financials.json`/`stress.json`/`cyclical.json`/`sotp.json`/`comps.json`/`strategic.json`
  when applicable).
- `ac charts` builds `report/output-manifest.json` and renders SVG+PNG figures plus `report/figs/chart-index.json`.

## 2. Triangulate Seven Lenses (Never Average)

Synthesize all applicable lenses side-by-side (`references/valuation-lenses.md`,
`references/analyst-playbook.md`):
1. **Intrinsic DCF / RIM** (value/share, explicit vs terminal PV %, terminal % of value)
2. **Monte Carlo / Stress Grid** (trials/scenarios, P5/P25/P50/P75/P95, price percentile, MoS buy-band)
3. **Breakeven** (joint revenue x margin combinations needed to justify current price)
4. **Reverse DCF** (price-implied revenue CAGR, margin, or commodity price vs base case)
5. **Comps / Relative** (peer median implied value vs DCF)
6. **SOTP** (if holding-co or multi-segment; stub / implied-core multiple)
7. **Bear / Skeptic** (structured break mechanisms and leading indicators)

**Required triangulation outputs:**
- **Agreement/disagreement pattern:** Never average conflicting lenses into one target.
- **Dispute locus:** Name the exact battleground (near-term execution vs terminal CAP/margin/ROC).
- **Variant perception:** One specific, falsifiable claim where our evidence differs from what price implies.
- **Diligence concentration, why-now catalyst, and falsifier:** Observable metric + threshold + dated `revisit-by`.

## 3. Compose Investor-Facing Report (`report/report.md`)

Governed by `references/publishing-contract.md`, `references/report-voice.md`,
`references/output-templates.md`, and `references/report-quality-gate.md`:

- **Language lock (`report_lang`):** Lock language first. Chinese reports (`zh-CN`) must translate
  all broker-template labels (`评级`, `内在价值`, `当前价格`, `上行/下行空间`, `核心结论`,
  `安全边际区间`, `图表 N：`) and contain zero forbidden English labels (`THESIS`, `INTRINSIC`,
  `DOWNSIDE`, `HOLD`, `REDUCE`, `Figure N:`).
- **Voice & register:** Restrained authorial/institutional voice for anonymous third-party
  investors. **Zero second-person (`you`/`your`/`你`/`您`)** in body prose, **zero emoji**,
  no AI-answer tells (`Here's...`, `校准命题①`), prose paragraphs with numbers woven into sentences.
- **Validated posture upfront:**
  - `target_ready` / `ownership_ready`: Rating + intrinsic/target value + current price + MoS buy-band.
  - `preliminary`: Explicit **"No formal rating or target"** (or `暂无正式评级或目标价`) and list blockers.
- **Contract header keys:** Declare `coverage_mode`, `valuation_archetype`, `underwriting_status`,
  and `disclosure_mode` in the compact header block.
- **Damodaran depth (~3,500-5,000 words for `full_initiation`):** Opening hook -> Industry & macro
  (10+ yr data, leader rotation) -> Company (segments, moat, 10-yr trajectory, drawdowns, SBC) ->
  Theme (TAM x share) -> Story to numbers (four drivers, accounting adjustments, TV%) ->
  SOTP (if applicable) -> What the market is pricing -> Strategic value bridge (if applicable, using
  `strategic.json` and excluding externalities from target price) -> Scenarios -> Prevailing
  narratives -> Recent developments & catalyst calendar -> Conclusion, MoS buy-band, `valid-as-of` /
  `revisit-by` -> Limitations / self-falsification -> Key risks & disclaimer -> Mode-appropriate
  disclosure block (Appendix B only when `verified_external_circulation` is user-verified) ->
  **Appendix A: Numbers Ledger** (`SRC-...`, tier, unit, as-of date).
- **Chart references:** Flat extensionless syntax `![Caption alt](figs/<TICKER>_<kind>)` followed
  by an italic caption paragraph `*Caption text.*`.

## 4. Lint, Render PDF, and Export Gate 2 Bundle

```bash
ac render <TICKER> [--style professional|bw|internal] [--lang <en|zh>] [--verify-visual]
ac review-pack <TICKER> --gate final
```

- `ac render` runs strict report lint (`lint_report(..., strict=True)`) before rendering
  `report/report.pdf` (base64-embedded figures, CJK font detection, logo margin protection) and
  generating `report/previews/page_*.png` when `--verify-visual` is passed.
- `ac review-pack --gate final` exports `coverage/<TICKER>/review/bundles/final_bundle.md`
  for `skills/type-b-review/SKILL.md` (Type-B Gate 2).

## Self-Check Before Gate 2 Submission

- [ ] `ac run`, `ac charts`, and `ac render --verify-visual` all exit 0 (`PASS`).
- [ ] Zero second-person pronouns, zero emoji, strict `report_lang` consistency.
- [ ] All 7 lenses compared without averaging; dispute locus and falsifiable variant perception stated.
- [ ] Posture and disclosure block match `research_package.json` (`preliminary` has no formal call; `verified_external_circulation` has zero placeholders).
- [ ] Numbers ledger appended with `SRC-...` IDs, tiers, units, and as-of dates.
- [ ] `review/bundles/final_bundle.md` and `report/previews/page_*.png` ready for independent review.
