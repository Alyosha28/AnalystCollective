# Loop Protocol — Self-Iterating Pipeline with Two Cross-Model Type-B Gates

AnalystCollective v2 enforces quality through a strict separation between
**7 deterministic Type-A gates** (executed automatically by the zero-LLM `ac` CLI)
and **2 independent Type-B gates** (`assumptions` freeze and `final` report/PDF
audit).

---

## 1. Type-A vs Type-B Gate Taxonomy

Every gate is strictly either Type-A or Type-B. No third bucket exists.

### Type-A — Deterministic Execution Gates (7 gates in `ac release`)

Machine-checkable checks computed by `analyst_collective.contracts.audit_state`
with zero LLM judgment:

| Type-A Gate | Deterministic Check | CLI Trigger |
|---|---|---|
| `assumptions` | `validate_assumptions()` schema, units, horizon bounds, SHA-256 | `ac run` / `ac release` |
| `research_package` | `validate_package()` provenance, `terminal_growth <= risk_free_rate`, readiness, conflicts, SHA-256 | `ac sync-package` / `ac release` |
| `valuation` | Positive primary valuation JSON outputs in `model/engine_outputs/`, combined SHA-256 | `ac run` / `ac release` |
| `lint` | `lint_report(strict=True)` zero FAIL/WARN (voice, language lock, ledger, disclosure, disclaimer) | `ac render` / `ac release` |
| `charts` | `report/figs/chart-index.json` or `output-manifest.json` + non-empty SVG/PNG files | `ac charts` / `ac release` |
| `pdf` | Non-empty `report/report.pdf` starting with `%PDF-` and passing `render_report_pdf()` | `ac render` / `ac release` |
| `artifacts` | Relative-path confinement, SHA-256 hash integrity, and report `SRC-...` reference check | `ac release` |

Type-A gates pass or fail deterministically by code and exit status.

### Type-B — Independent Quality & Acceptance Gates (Strictly 2 Gates)

Holistic judgment gates exported as zero-LLM bundles (`ac review-pack`) and
evaluated by `skills/type-b-review/SKILL.md`:

| Gate ID | Stage | Reviewed Artifacts | What It Judges |
|---|---|---|---|
| `assumptions` | Gate 1 (Assumptions Freeze) | `review/bundles/assumptions_bundle.md` | Accounting adjustments computed, segment TAM x share defensibility, Damodaran risk inputs, cyclical normalization, archetype fidelity, conflict resolution |
| `final` | Gate 2 (Final Report & Visual PDF Audit) | `review/bundles/final_bundle.md` + `report/previews/page_*.png` | All 8 `FINAL_AUDIT_DIMENSIONS`, 7-lens triangulation without averaging, prose voice & language lock, visual PDF layout/CJK/chart checks |

---

## 2. Cross-Model Independence Rule (No Same-Model Self-Acquittal)

Every verified Type-B verdict MUST come from a **different model family**
(`reviewer_family != author_family`, e.g., `openai` or `google` reviewing
`anthropic`, or `anthropic` reviewing `openai`).

```
Author model writes work product -> ac review-pack --gate <assumptions|final>
  -> Independent cross-model reviewer reads bundle (+ previews/page_*.png for final)
  -> Emits JSON verdict -> ac verdict record <TICKER> --gate <gate> --in <verdict.json> --author-family <family>
  -> ac release <TICKER> aggregates 7 Type-A + 2 Type-B -> READY | INTERNAL_UNVERIFIED | DRAFT_ONLY | BLOCKED
```

### Hard Enforcement in `ac verdict record`

- **Same-family rejection:** `validate_and_record_verdict()` inspects
  `reviewer_family` (or infers it from `reviewer_model`) against `author_family`.
  Any non-unverified verdict where `reviewer_family == author_family` or
  `reviewer_family` is missing/generic (`unknown`, `self`, `same-family`,
  `same_family`, `codex-primary`) raises a hard error.
- **No Tier-2 same-model workaround:** Same-model "devil's advocate" self-review
  cannot clear a Type-B gate and is removed from the protocol.
- **Explicit `--unverified` internal draft only:** When no cross-model or human
  reviewer is available, record an explicit internal draft:
  ```bash
  ac verdict record <TICKER> --gate <assumptions|final> --unverified --author-family <family>
  ```
  This writes `overall_verdict: "UNVERIFIED"`, `is_cross_model: false`, and
  `unverified: true`. `ac release` emits `INTERNAL_UNVERIFIED` and hard-blocks
  external circulation (`eligible_for_external_release: false`).

---

## 3. Verdict Artifact Schema (`review/verdicts/<gate>.json`)

`ac verdict record` stores validated verdicts at
`coverage/<TICKER>/review/verdicts/assumptions.json` and
`coverage/<TICKER>/review/verdicts/final.json`:

```json
{
  "gate": "final",
  "type": "B",
  "reviewer_model": "gpt-5",
  "reviewer_family": "openai",
  "timestamp": "2026-11-26T00:00:00+00:00",
  "overall_verdict": "PASS",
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
  "notes": "Independent review completed.",
  "is_cross_model": true,
  "critical_count": 0,
  "high_count": 0,
  "author_family": "anthropic",
  "unverified": false
}
```

Valid `overall_verdict` values for verified cross-model recording:
`PASS`, `PASS-WITH-NOTES`, `REVISE`, `BLOCK`.
For `final`, `dimensions` carries all 8 keys from `FINAL_AUDIT_DIMENSIONS`.

---

## 4. Iteration & Convergence Rules

1. **Gate 1 loop (`assumptions`):** If `assumptions` returns `REVISE` or `BLOCK`,
   fix `data/assumptions.json` / `data/research_package.json`, re-run
   `ac sync-package` + `ac review-pack --gate assumptions`, and re-submit to
   `type-b-review` before running final report authoring.
2. **Gate 2 loop (`final`):** If `final` returns `REVISE` or `BLOCK`, fix
   `report/report.md` (or re-run `ac run` / `ac charts` if inputs changed),
   re-run `ac render --verify-visual` + `ac review-pack --gate final`, and
   re-submit to `type-b-review`.
3. **Convergence cap (max 3 iterations per gate):** If the same issue recurs 3
   times, stop looping:
   - Any Type-A failure, unresolved `CRITICAL`, readiness blocker, or unverified
     external disclosure terminates as `BLOCKED` (or `DRAFT_ONLY` if `preliminary`).
   - Unresolved `HIGH` findings block `target_ready` / `ownership_ready` in
     `ac release`.
   - Never waive a blocker by adding prose caveats.

---

## 5. Non-Waivable Release Decision (`ac release`)

`ac release <TICKER>` builds `coverage/<TICKER>/review/audit_state.json`
(`equity-audit-state.v1`) and computes `decide(state)`:

| Decision | Condition | Formal Call? | External Release? |
|---|---|---|---|
| `READY` | All 7 Type-A PASS + both Type-B PASS from distinct `reviewer_family != author_family` + `critical_count == 0` + `high_count == 0` (for formal) + `underwriting_status != preliminary` | Yes | Yes iff `circulation == "external"` and `disclosure_verified_by_user == true` and `disclosure_mode == "verified_external_circulation"` |
| `INTERNAL_UNVERIFIED` | All 7 Type-A PASS + formal underwriting status + >=1 Type-B gate recorded `--unverified` (`UNVERIFIED`) | Internal only | **No** (hard-blocked) |
| `DRAFT_ONLY` | All 7 Type-A PASS + Type-B PASS/UNVERIFIED + `underwriting_status == "preliminary"` | **No** | **No** |
| `BLOCKED` | Any Type-A FAIL, missing/REVISE/BLOCK/same-family Type-B, `critical_count > 0`, `high_count > 0` on formal call, unresolved `blockers[]`, or unverified external disclosure | **No** | **No** |
