---
name: write-report
description: >
  Compose the final equity research report in Damodaran-style investor-facing prose.
  Consumes all prior analyses and produces a ~3,500–5,000 word long-form document.
  Governed by ../../references/report-voice.md — no second person, no emoji, no AI-answer tells.
  Adapts rating, target, and disclosures to validated readiness and circulation mode.
---

# Write Report

**Pipeline stage:** `report`. Consumes all applicable prior stages. Produces the
final research report — the deliverable.

## Input
- Applicable outputs from `classify`, `industry`, `theme`, `company`,
  `assumptions`, `valuation`, `durability`, and `triangulation`
- Validated `TICKER_research_package.json`, including `underwriting_status`,
  `circulation_status`, and `disclosure_mode`
- Publishing contract: `../../references/publishing-contract.md`
- Output templates: `../../references/output-templates.md`
- Research package contract: `../../references/research-package-contract.md`
- Style guide: `../../references/report-voice.md`
- Strategic value guide: `../../references/strategic-value.md` when the thesis invokes
  national strategy, critical infrastructure, supply-chain security, policy
  support, key minerals, maritime security, energy security, or domestic
  substitution
- Worked example: `../../templates/report.example.md`

## Language and publishing contract

Read `../../references/publishing-contract.md` before drafting. Lock `report_lang`
first and keep the entire report in that language. For Chinese reports, translate
broker-template labels (`Rating`, `Thesis`, `Intrinsic`, `Downside`,
`MoS buy-band`, `Figure`) into Chinese; leave English only for tickers, legal
names, formulas, source titles, and quoted source snippets.

Carry the same `report_lang` into chart captions, disclosure appendix headings,
rating vocabulary, and the numbers ledger. A report that mixes Chinese body text
with English broker-template labels must be revised before self-audit.

## Register (NON-NEGOTIABLE — read `../../references/report-voice.md` first)

The report is a **document published for investors** — anonymous third parties who
never saw the conversation. It is NOT a reply to the person who asked.

- **Never address the reader as "you" / "你".** Use restrained authorial voice
  (Damodaran's "I", or institutional "this report" / "本报告" / "笔者").
- **Treat the requester's views as market hypotheses.** Attribute impersonally:
  "bulls argue…", "a popular framing is…", "看多者认为…"
- **Long-form prose, not an AI answer.** Paragraphs that develop argument → numbers
  woven into sentences → sparse, purposeful exhibits.
- **Lead with the validated posture.** `target_ready`/`ownership_ready`: rating +
  value/target + current price + thesis. `preliminary`: current price + research
  question + explicit "No formal rating or target."
- **No AI-answer tells.** Banned: bullet-fragment dumps, bold-keyword stuffing, emoji,
  "Here's…" openers, "校准命题①"-style callouts.

## Report structure (Template A)

### 1. Header + Thesis (compact block)
```
[NVIDIA Corporation (NVDA)]
coverage_mode: full_initiation
valuation_archetype: standard
underwriting_status: target_ready
disclosure_mode: internal_research
Rating: REDUCE · Intrinsic value ≈ $240 · Price $409 (10 Jun 2023) · ~40% downside
[3-5 sentence investment thesis, impersonal]
```

For `preliminary`, replace the rating/value line with an explicit no-formal-call
label and list the blockers that must be cleared.

### 2. Opening (~200 words)
The core thesis as a hook — what the prevailing market debate gets wrong, in the
author's voice. Damodaran opens with a framing, not a table.

### 3. Industry & macro (~500 words)
Lifecycle stage, profit cycles, structure, leader rotation — prose that sets the
field. Source: `industry` output.

### 4. The company (~600 words)
Business model, moat, 10-year financial trajectory, drawdowns, structural risks.
Source: `company` output.

### 5. The driver / theme (~400 words)
The big swing factor, value chain position, TAM size and growth. Source: `theme`.

### 6. Story → numbers (~500 words)
Four drivers, each justified in a sentence with basis and range → intrinsic value.
Include: % of value in terminal, accounting adjustments made.
Source: `assumptions` + `valuation`.

### 7. SOTP (holding-co only, ~300 words)
Core + portfolio + net cash → per share. Source: `valuation` SOTP output.

### 8. What the market is pricing (~400 words)
For cyclicals, explicitly state the normalized commodity, panel, memory,
freight, or chemical price implied by the stock price; compare it with the base
price deck and trough/peak band; and judge whether the market is capitalizing
peak-cycle profit.
Reverse DCF + breakeven → the growth/margin the price implies, plausibility.
Source: `valuation` reverse/breakeven.

### 9. Scenarios (~300 words)
2–4 internally-consistent futures (bull/base/bear), each a full driver set,
with value ranges. Source: `valuation` + `durability`.

### 10. Strategic value bridge (~300 words; if applicable)
Start from the commercial DCF or mid-cycle value. Then state shareholder-capturable
strategic benefits, strategic obligations/policy constraints, and national or
social externalities excluded from the target price. Every included item needs a
cash-flow, WACC, option-value, or distribution transmission channel. Cite
`TICKER_strategic_value.json` and include the `strategic_value_bridge` chart.
The section must show four distinct outputs without mixing ledgers:
commercial value, net shareholder-capturable strategic value, strategic-adjusted
shareholder value, and national/social externality shadow value. If the
externality is unquantified, say so explicitly. If it is quantified, state the
externality model type and the capture ratio; never add the externality to the
target price.

### 11. Evaluation of prevailing narratives (~300 words)
Take the bull/bear views circulating on the name (attributed impersonally) and
adjudicate each on the evidence.

### 12. Recent developments & catalysts (~300 words)
Dated prose section: what changed, driver delta (CONFIRMS/STRENGTHENS/BREAKS),
catalyst calendar, monitoring triggers. Source: `refresh-valuation` or the latest
dated research sweep.

### 13. Conclusion and posture rationale (~300 words)
For a formal-ready package, state why the rating follows from the analysis and
separate value from momentum. For `preliminary`, state what is known, what remains
blocked, and what evidence would permit a formal call. Stamp: **valid-as-of
[date] · revisit-by [catalyst].**

### 14. Limitations / what could prove this wrong (~200 words)
Self-falsification — the assumptions that carry the result, biases, data vintage.

### 15. Key risks & disclaimer
Monitorable risks + one-line not-advice disclaimer with data dates.

### 16. Mode-appropriate disclosure block

Always state `disclosure_mode`. For `internal_research`, include sources,
limitations, risks, dates, and a not-advice disclaimer. For
`publication_style_unverified`, add an explicit not-cleared-for-external-
circulation label. Do not assert analyst certification, compensation, firm
conflicts, or rating distribution as facts in either mode.

Only `verified_external_circulation`, backed by the user-verified package, uses
the full Appendix B from `../../references/output-templates.md`:
- **B.1 Analyst Certification** (Reg AC-compliant)
- **B.2 Rating Distribution table** (as of most recent quarter-end)
- **B.3 Meaning of Ratings** (with 12-month horizon definition)
- **B.4 Conflicts of Interest disclosure** (FINRA 2241 items A through I)
- **B.5 Price Target Methodology** (at least 2 methods + triangulation table)
- **B.6 Risk Factors** (at least 5 specific, driver-tied, monitorable risks)
- **B.7 General Disclaimer** (not-advice, dates, currency, valid-as-of/revisit-by)
- **B.8 Jurisdiction supplement (if applicable and verified)**

Any unresolved placeholder or missing verification blocks external release; do
not complete it with guessed "none" or "no" answers.

### Appendix: Numbers ledger
Compact table: load-bearing figures → source → as-of date. The one permitted
"wall of data."

## Depth standards (what makes a report "Damodaran-rich")

Every Mode A report must contain, developed in paragraphs:
1. Industry quantitative history (10+ yr revenue, margin cycles, leader rotation)
2. Company 10-year financial trajectory (including near-death drawdowns)
3. Segment TAM × share revenue build
4. Competitive landscape (named competitors, named battlefields)
5. Accounting adjustments with actual numbers (R&D cap, SBC dilution)
6. Historical valuation context (multiples over time)
7. For cyclicals: cycle position, price deck, cost-curve position, capital
   discipline, and a mid-cycle valuation cross-check
8. For strategic sectors: shareholder-capturable strategic value, strategic
   obligations, excluded national/social externalities, and capture ratio only
   when the externality model is quantified

## Chart references (canonical format)

Charts are placed in the report body using a **flat, ticker-prefixed naming convention**
with no file extension in the markdown reference. The PDF renderer resolves the correct
format (SVG then PNG) automatically.

### Canonical markdown syntax

```markdown
![Monte Carlo value distribution](figs/NVDA_montecarlo)
![Valuation football field](figs/NVDA_football)
![Breakeven heatmap](figs/NVDA_breakeven)
![Sensitivity tornado](figs/NVDA_tornado)
![Terminal value share](figs/NVDA_terminal)
```

**Rules:**

| Rule | Example |
|------|---------|
| Path is `figs/` (flat, no ticker subdirectory) | `figs/NVDA_montecarlo` |
| Stem is `{TICKER}_{kind}` | `NVDA_montecarlo`, `9988.HK_breakeven` |
| No file extension in the reference | `](figs/NVDA_montecarlo)` not `](figs/NVDA_montecarlo.svg)` |
| Ticker preserves dots for exchange suffixes | `BRK.A_football`, `9988.HK_montecarlo` |
| Kind is one of: `montecarlo`, `breakeven`, `football`, `tornado`, `terminal` | |

### Chart-to-section mapping

| Chart kind | Typical report section | Required? |
|-----------|----------------------|-----------|
| `montecarlo` | "The odds, not just the estimate" | Yes (Mode A) |
| `football` | "Story to numbers" or opening | Yes (Mode A) |
| `breakeven` | "What the price is pricing" | Yes (Mode A) |
| `tornado` | "Story to numbers" (sensitivity) | Optional |
| `terminal` | "Story to numbers" (terminal share) | Optional |
| `commodity_price_deck` | "Industry & macro" or "Story to numbers" | Yes for cyclicals when data exists |
| `cycle_position_dashboard` | "Industry & macro" | Yes for cyclicals when data exists |
| `midcycle_multiple_bridge` | "What the market is pricing" | Yes for cyclicals when data exists |
| `cost_curve_position` | "The company" or "Industry & macro" | Optional for cyclicals |
| `strategic_value_bridge` | "Strategic value bridge" | Yes when strategic value is claimed |

### Caption

Place an italic paragraph immediately after the chart reference to serve as the figure
caption (auto-detected by the PDF renderer):

```markdown
![Monte Carlo value distribution](figs/NVDA_montecarlo)

*Monte Carlo simulation of intrinsic value per share (n=20,000 trials). The price at
$409 falls at the 94th percentile of the value distribution.*
```

## Output

A complete research report as a Markdown file: `TICKER_report.md`, ~3,500–5,000 words.

## Adversarial Review Gate

The write-report review is the most thorough — this IS the deliverable.

### Review criteria
- [ ] **Voice — zero tolerance:** grep for "you"/"你" outside quoted market views.
  Any second-person address in body → REVISE (fix before proceeding).
- [ ] **Voice — no AI tells:** grep for emoji, "Here's…", "校准命题", "I'll back you up",
  bullet-fragment dumps. Any → REVISE.
- [ ] **Led with validated posture:** formal-ready work has rating + value/target
  + current price; preliminary work explicitly has no formal rating/target and
  names blockers. Posture mismatch → BLOCK.
- [ ] **Language lock:** Output language matches `report_lang` from
  `../../references/publishing-contract.md`; Chinese reports contain no English
  broker-template labels such as `THESIS`, `INTRINSIC`, `DOWNSIDE`, `Figure`,
  or standalone `HOLD`/`REDUCE` ratings. Any mismatch -> REVISE.
- [ ] **Depth — all 6 Damodaran elements present:** (1) industry quant history,
  (2) company 10yr trajectory + drawdowns, (3) segment TAM×share build,
  (4) competitive landscape with named players, (5) accounting adjustments
  with numbers, (6) historical valuation context. Missing any → REVISE.
- [ ] **Cyclical depth:** For cyclical archetypes, report states where the
  industry is in the cycle, the base price deck, the cost-curve/capacity
  position, mid-cycle EV/EBITDA cross-check, and the price-implied normalized
  commodity/panel price. Missing any → REVISE.
- [ ] **Strategic value discipline:** If the report invokes national strategy,
  critical infrastructure, supply-chain security, policy support, or similar
  claims, it separates shareholder-capturable value, strategic obligations, and
  externalities excluded from target price. Missing → REVISE.
- [ ] **Prose-dominant:** Body is paragraphs, not bullet lists. Exhibits are few
  and purposeful. Wall of bullets → REVISE.
- [ ] **Numbers woven in:** Numbers live in sentences, not isolated in tables.
  "Revenue compounded to $2.4bn by 2005" not a lone cell.
- [ ] **Numbers ledger appended:** Load-bearing figures → source → as-of date table
  at end of report. Missing → REVISE.
- [ ] **MoS buy-band stated when formal-ready:** Accumulate-below / fair /
  rich-above in conclusion. Preliminary work may omit it.
- [ ] **Self-falsification:** Specific assumption that carries the result + breakeven
  at which thesis flips, woven into conclusion. Missing → REVISE.
- [ ] **Disclaimer + stamps:** One-line not-advice disclaimer + valid-as-of /
  revisit-by stamps. Missing → REVISE.
- [ ] **Disclosure truthfulness:** mode is declared and matches circulation.
  Internal/unverified work contains no factual certification. Verified external
  work has user-confirmed context and a fully populated Appendix B. Any guessed
  disclosure or unresolved placeholder → BLOCK.
- [ ] **Length:** ~3,500–5,000 words. <2,000 → REVISE (too thin). >7,000 → note
  (may need trimming).

### Common failure modes
- Second-person "you" in body (most common — grep and fix)
- Bullet dumps instead of paragraphs
- Missing drawdowns (copy-paste gap from company analysis)
- No MoS buy-band (extract from valuation results)
- No numbers ledger (compile from source annotations)
- Report reads like an AI answer to a user, not a published research document
- **Disclosure overclaim** — internal/unverified work invents certification,
  conflicts, compensation, rating distribution, or jurisdictional sufficiency.
- **External verification gap** — verified external work lacks user-confirmed
  context or contains unresolved placeholders.
- **Strategic premium hand-wave** — national importance is added to the target
  without cash-flow/WACC/option/distribution transmission or obligation offsets.

### Verdict thresholds
- **PASS:** All criteria met; reads like a research report for investors.
- **REVISE:** Voice violations, missing depth elements, or thin prose.
- **BLOCK:** Fabricated numbers, completely wrong register, or structurally
  broken (missing multiple required sections).

### Style checklist (run before submitting to review)
- [ ] grep for "you"/"你" → only inside quoted market views
- [ ] grep for emoji → none
- [ ] Leads with the validated posture; preliminary work has no formal call
- [ ] Prose-dominant; exhibits are few and purposeful
- [ ] Every material number is tier-tagged (audited / guidance / consensus / aggregator / estimate)
- [ ] Report language is consistent across header, body, chart captions,
      disclosure appendix, and numbers ledger
- [ ] Numbers ledger appended
- [ ] MoS buy-band stated
- [ ] Disclaimer present with data dates
- [ ] valid-as-of / revisit-by stamped
- [ ] Disclosure mode matches circulation and contains no invented facts
- [ ] If verified external: Appendix B is user-confirmed and has no placeholders
- [ ] **If strategic value is claimed: strategic bridge present; externalities
      excluded from target price**
