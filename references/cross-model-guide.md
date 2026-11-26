# Cross-Model Verdict Routing — Operational Guide

How AnalystCollective v2 obtains, validates, and records verdicts for its two
Type-B quality gates (`assumptions` freeze and `final` report/PDF audit).

---

## Overview

AnalystCollective v2 divides verification into:
- **Type-A gates (7):** Machine-checkable contracts (`assumptions`,
  `research_package`, `valuation`, `lint`, `charts`, `pdf`, `artifacts`)
  evaluated automatically by `ac release`.
- **Type-B gates (2):** Holistic quality gates (`assumptions` and `final`)
  exported via `ac review-pack --gate <assumptions|final>` and recorded via
  `ac verdict record`.

Unlike v1, **v2 has no same-model Tier 2 self-acquittal mechanism.** Every Type-B
gate takes exactly one of two explicit paths:

1. **Cross-Model Independent Review (`READY`-eligible):** A reviewer from a
   different model family (`reviewer_family != author_family`) or a human domain
   reviewer evaluates the bundle and records `PASS` / `PASS-WITH-NOTES` /
   `REVISE` / `BLOCK`.
2. **Explicit `--unverified` Internal Draft (`INTERNAL_UNVERIFIED`):** When no
   cross-model or human reviewer is reachable, the workspace explicitly records
   an `UNVERIFIED` draft verdict. The output is never eligible for `READY` or
   `external` circulation.

---

## Path 1 — Cross-Model Review Available (Required for `READY` & External Release)

**Dynamic model-family check:** The primary author's family is recorded in
`run_state.json` (`author_family`, e.g., `anthropic`, `openai`, `google`) and
enforced dynamically by `analyst_collective.contracts.verdict`:

- If the author is `anthropic` (Claude), `openai` (Codex/GPT) or `google`
  (Gemini) satisfies cross-model independence.
- If the author is `openai`, `anthropic` or `google` satisfies independence.
- Same-family verdicts (`reviewer_family == author_family`) and disallowed
  placeholders (`""`, `unknown`, `self`, `same-family`, `same_family`,
  `codex-primary`) are **rejected with an error** by `ac verdict record`.

**Workflow:**

```bash
# 1. Export zero-LLM review bundle
ac review-pack <TICKER> --gate <assumptions|final>

# 2. Cross-model reviewer reads:
#    - coverage/<TICKER>/review/bundles/<gate>_bundle.md
#    - coverage/<TICKER>/report/previews/page_*.png (for gate=final)
#    and emits a verdict JSON file (following skills/type-b-review/SKILL.md)

# 3. Validate independence & record to coverage/<TICKER>/review/verdicts/<gate>.json
ac verdict record <TICKER> --gate <assumptions|final> \
  --in <verdict.json> \
  --author-family <author_family>
```

---

## Path 2 — Cross-Model Unavailable (`--unverified` Internal Draft Only)

When an independent cross-model or human reviewer is unreachable (API offline,
quota exhausted, or local draft run):

```bash
ac verdict record <TICKER> --gate <assumptions|final> \
  --unverified \
  --author-family <author_family>
```

**What `--unverified` records:**
- `overall_verdict`: `"UNVERIFIED"`
- `is_cross_model`: `false`
- `unverified`: `true`
- For `gate="final"`, populates all 8 `FINAL_AUDIT_DIMENSIONS` keys with `"UNVERIFIED"`.

**Effect on `ac release`:**
- All 7 Type-A gates still must pass.
- `type_b.review_status` becomes `"UNVERIFIED"`.
- `release_decision` is capped at **`INTERNAL_UNVERIFIED`** (or `DRAFT_ONLY` if
  `underwriting_status == "preliminary"`).
- `eligible_for_external_release` is **`false`** — external circulation is
  hard-blocked until an independent cross-model `PASS` / `PASS-WITH-NOTES`
  replaces the `UNVERIFIED` verdict.

---

## Verdict Artifact Format (`review/verdicts/<gate>.json`)

```json
{
  "gate": "final",
  "type": "B",
  "reviewer_model": "gpt-5",
  "reviewer_family": "openai",
  "timestamp": "2026-11-26T00:00:00+00:00",
  "overall_verdict": "PASS-WITH-NOTES",
  "dimensions": {
    "structural_completeness": {"score": "PASS", "evidence": "..."},
    "input_defensibility": {"score": "PASS", "evidence": "..."},
    "internal_consistency": {"score": "PASS", "evidence": "..."},
    "accounting_integrity": {"score": "PASS", "evidence": "..."},
    "terminal_value_scrutiny": {"score": "WEAK", "evidence": "TV is 82% of total; elevate in summary"},
    "uncertainty_handling": {"score": "PASS", "evidence": "..."},
    "bias_and_independence": {"score": "PASS", "evidence": "..."},
    "strategic_value_discipline": {"score": "PASS", "evidence": "..."}
  },
  "notes": "Terminal value sensitivity should appear higher in executive summary.",
  "is_cross_model": true,
  "critical_count": 0,
  "high_count": 0,
  "author_family": "anthropic",
  "unverified": false
}
```

| `overall_verdict` | Recorded via | `ac release` Impact |
|---|---|---|
| `PASS` | `--in <verdict.json>` | Gate passes (if `reviewer_family != author_family`) |
| `PASS-WITH-NOTES` | `--in <verdict.json>` | Gate passes with notes carried forward |
| `REVISE` | `--in <verdict.json>` | `BLOCKED` until revised and re-reviewed |
| `BLOCK` | `--in <verdict.json>` | `BLOCKED` |
| `UNVERIFIED` | `--unverified` | Internal draft only (`INTERNAL_UNVERIFIED` / `DRAFT_ONLY`); blocks `external` |
