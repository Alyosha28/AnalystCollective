---
name: type-b-review
description: >
  Independent Type-B review protocol for the two pipeline gates (`assumptions`
  freeze and `final` report/PDF audit). Reads `review/bundles/<gate>_bundle.md`
  and `report/previews/page_*.png`, scores the 8 audit dimensions, emits a
  Verdict JSON artifact, and records it via `ac verdict record`.
---

# Type-B Review (Independent Gate Audit)

**Pipeline stage:** Type-B Quality & Correctness Gates (`assumptions` and `final`).
Type-A gates (JSON schema, package cross-check, math sanity, strict lint, PDF validity,
SHA-256 hashes) are machine-verified by `ac`. Type-B gates require independent holistic
judgment from a **different model family** (`reviewer_family != author_family`).

## Independence Rule (Non-Negotiable)

- **Cross-model review required for `READY`:** `reviewer_family` MUST differ from
  `author_family` (e.g. `openai`/`google` reviewing `anthropic`, or `anthropic`/`google`
  reviewing `openai`). `ac verdict record` hard-rejects any same-family verdict.
- **No same-model self-acquittal:** There is no "strengthened same-model" bypass. If no
  independent cross-model or human reviewer is reachable, record an explicit internal
  draft via:
  ```bash
  ac verdict record <TICKER> --gate <assumptions|final> --unverified --author-family <author_family>
  ```
  This marks the gate `UNVERIFIED` (`is_cross_model: false`) and caps `ac release` at
  `INTERNAL_UNVERIFIED` (blocked from `external` circulation).

## Gate 1: `assumptions` Freeze Review

Read `coverage/<TICKER>/review/bundles/assumptions_bundle.md` and evaluate:
1. **Package & Readiness:** No unresolved high/critical conflicts; no T4 proxies or unwaived
   stale inputs on `target_ready`/`ownership_ready`; `market_snapshot` complete and dated.
2. **Accounting Adjustments:** R&D, leases, one-offs/cycles, and SBC dilution computed numerically.
3. **Driver Defensibility:** Segment TAM x share build, peer/history margin defense, realistic
   sales-to-capital, dated Damodaran risk-free/ERP/CRP, and trust-deficit evaluation.
4. **Terminal & Archetype Sanity:** `terminal_growth <= risk_free_rate`, `terminal_roc <= current ROIC`
   (or defended), cyclical normalization (no spot-peak capitalization), young failure branch,
   financials spread-vs-fee test.

## Gate 2: `final` Report & Visual PDF Audit

Read `coverage/<TICKER>/review/bundles/final_bundle.md` AND inspect all rendered PNG
pages under `coverage/<TICKER>/report/previews/page_*.png`.

Score all **8 mandatory dimensions** (`FINAL_AUDIT_DIMENSIONS`):
1. `structural_completeness` — 10+ yr industry, leader rotation, company 10-yr + drawdowns,
   dual-path TAM x share, 7-lens triangulation without averaging, dispute locus, Numbers Ledger.
2. `input_defensibility` — Every material driver backed by `SRC-...`, tier, date, and peer/history anchor.
3. `internal_consistency` — Narrative drivers match `assumptions.json` and engine outputs;
   no >100% TAM delusion; no contradictory posture/disclosure claims.
4. `accounting_integrity` — R&D/leases/SBC/one-offs reconciled; no double-counted cash or
   circular bridge errors.
5. `terminal_value_scrutiny` — `terminal_growth <= risk_free_rate`, terminal % of value
   prominently stated and interpreted, CAP/RONIC fade defended.
6. `uncertainty_handling` — Monte Carlo / stress grid dispersion, percentile of current price,
   margin-of-safety buy-band, falsifiable variant perception, dated `revisit-by`.
7. `bias_and_independence` — Bear case matches bull case in rigor; zero second-person/emoji;
   strict `report_lang` lock; honest `preliminary` / `disclosure_mode` restraint.
8. `strategic_value_discipline` — If strategic claims exist, shareholder-capturable channels,
   obligations, and excluded externalities are cleanly separated (or `"PASS"` / N/A noted if
   no strategic claims are invoked).

**Visual inspection of `report/previews/page_*.png`:**
Verify first-page posture box language, embedded charts (no blank placeholders or clipped axes),
CJK glyph rendering (zero tofu boxes), zero logo/title overlap, page numbers, and disclosure appendix.

## Emit and Record Verdict JSON

Write the reviewer's JSON verdict file (e.g., `/tmp/<TICKER>_<gate>_verdict.json`):

```json
{
  "gate": "final",
  "type": "B",
  "reviewer_model": "gpt-5",
  "reviewer_family": "openai",
  "overall_verdict": "PASS",
  "critical_count": 0,
  "high_count": 0,
  "dimensions": {
    "structural_completeness": {"score": "PASS", "evidence": "..."},
    "input_defensibility": {"score": "PASS", "evidence": "..."},
    "internal_consistency": {"score": "PASS", "evidence": "..."},
    "accounting_integrity": {"score": "PASS", "evidence": "..."},
    "terminal_value_scrutiny": {"score": "PASS", "evidence": "..."},
    "uncertainty_handling": {"score": "PASS", "evidence": "..."},
    "bias_and_independence": {"score": "PASS", "evidence": "..."},
    "strategic_value_discipline": {"score": "PASS", "evidence": "..."}
  },
  "notes": "Concise summary of findings or clearance."
}
```

Valid `overall_verdict` values for verified recording: `PASS`, `PASS-WITH-NOTES`, `REVISE`, `BLOCK`.
Record the verdict and compute final non-waivable release posture:

```bash
ac verdict record <TICKER> --gate <assumptions|final> --in <verdict.json> --author-family <author_family>
ac release <TICKER> --json
```

`ac release` aggregates all 7 Type-A gates (`assumptions`, `research_package`, `valuation`,
`lint`, `charts`, `pdf`, `artifacts` SHA-256 hashes) plus both Type-B verdicts (`assumptions`
and `final`) into `review/audit_state.json` and emits `READY`, `INTERNAL_UNVERIFIED`,
`DRAFT_ONLY`, or `BLOCKED`.
