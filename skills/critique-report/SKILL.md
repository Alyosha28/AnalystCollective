---
name: critique-report
description: >
  Mode B: Audit a third-party equity research report. Extract thesis and inputs,
  score the critique rubric with quoted evidence, replicate and reverse-solve via
  `ac run`, write severity-tagged findings, and deliver an investor-facing critique memo.
---

# Critique Report (Mode B)

**Pipeline position:** Standalone — Mode B. Invoked to audit a third-party research report,
sell-side note, blog valuation, or external PDF.

## 1. Extract Before Judging

Pull out verbatim where stated (missing values are themselves findings):
- Recommendation, target/intrinsic value, publication date, and reference price.
- Four drivers (growth path, margin path, reinvestment/sales-to-capital, cost of capital) and horizon.
- Terminal assumptions (`terminal_growth`, terminal ROC/multiple) and valuation method(s).
- Comps set/multiples and uncertainty/scenario analysis.

## 2. Score the Rubric (`references/report-critique-rubric.md`)

Score each dimension (**Pass / Weak / Fail**) backed by quoted evidence from the source report:
1. **Structural completeness** — Top-down reasoning; possible/plausible/probable discipline.
2. **Input defensibility** — Drivers anchored to history, peers, and dated sources.
3. **Internal consistency** — Free growth, >100% TAM share, or `g_terminal > CoC` red flags.
4. **Accounting integrity** — R&D/leases capitalized, SBC treated as real dilution, one-offs stripped.
5. **Terminal-value scrutiny** — `terminal_growth <= risk_free_rate`; terminal % of value disclosed.
6. **Uncertainty handling** — Distribution/scenarios/sensitivity vs point-estimate overconfidence.
7. **Bias & independence** — Selective comps/dates, incentive alignment, bear-case rigor.
8. **Strategic value discipline** (when invoked) — Capturable channels vs externalities excluded from target.

## 3. Replicate and Reverse-Solve via `ac` CLI

Initialize an audit workspace and encode the report's stated inputs in `data/assumptions.json`:

```bash
ac init <TICKER> --company "<Company>" --underwriting-status preliminary
ac run <TICKER> --price <REPORT_PRICE> [--archetype <archetype>]
```

Inspect `coverage/<TICKER>/model/engine_outputs/`:
- **Replication (`dcf.json` / `financials.json` / `sotp.json`):** Do their inputs reproduce their stated value?
- **Reverse-solve (`reverse_dcf.json`, `breakeven.json`):** What revenue CAGR, margin, or commodity
  price must hold to justify their target or current price?

## 4. Severity Findings and Verdict

| Level | Meaning | Examples |
|---|---|---|
| `CRITICAL` | Breaks the conclusion | `terminal_growth > risk_free_rate`; >100% TAM share; double-counted cash |
| `HIGH` | Materially shifts value | Unprecedented margin target without moat; unadjusted cyclical peak; SBC omitted |
| `MEDIUM` | Weakens rigor | No uncertainty distribution; thin comps; terminal % >80% unacknowledged |
| `LOW` | Transparency/style | Inputs untabulated; missing source dates |

**Verdict rule:** Any `CRITICAL` -> **Not reliable as stated**; `HIGH` only -> **Usable with
adjustments**; `MEDIUM`/`LOW` only -> **Sound; note the caveats**.

## 5. Write Critique Memo (Template B)

Write `coverage/<TICKER>/report/report.md` following Template B (`references/output-templates.md`)
and `references/report-voice.md` (steel-man first, investor-facing prose, zero second-person,
zero emoji):
1. Header (`coverage_mode: critique`, title, firm/author, date, verdict)
2. What the report claims
3. Assessment of the reasoning (prose + quoted evidence across scored dimensions)
4. Re-run results (replication + reverse-solve outputs)
5. Severity-ranked findings
6. Verdict & what evidence/assumption change would alter it

Optionally render to PDF and verify lint:

```bash
ac render <TICKER> --no-strict --lang <en|zh> [--verify-visual]
```

## Self-Check

- [ ] Every scored dimension cites quoted evidence from the audited report.
- [ ] `ac run` replication and reverse-solve outputs are reported accurately.
- [ ] Steel-man of the original thesis precedes critique; `CRITICAL` reserved for fatal flaws.
- [ ] Verdict follows the rubric rule mechanically and memo is investor-facing prose.
