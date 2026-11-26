# Self-Audit & Release Gate Reference

The canonical Type-B audit protocol is [`../skills/type-b-review/SKILL.md`](../skills/type-b-review/SKILL.md),
and the executable release decision is enforced by `ac release <TICKER>`
(`analyst_collective.contracts.audit_state` + `analyst_collective.contracts.release`).

`ac release <TICKER>` builds `coverage/<TICKER>/review/audit_state.json`
(`equity-audit-state.v1`) and verifies:

- **7 Type-A gates:** `assumptions`, `research_package`, `valuation`, `lint`
  (`--strict`), `charts`, `pdf`, and `artifacts` (SHA-256 hashes + report
  `SRC-...` lineage);
- **2 Type-B gates:** `assumptions` freeze verdict and `final` 8-dimension
  verdict (`verdicts/assumptions.json` and `verdicts/final.json`), checked for
  cross-model independence (`reviewer_family != author_family`);
- **Mode-appropriate, truthful disclosures** (`internal_research`,
  `publication_style_unverified`, or user-verified `verified_external_circulation`).

Type-A failures, unresolved `CRITICAL` findings, formal-target readiness
blockers, same-family Type-B verdicts, and unverified external disclosures remain
`BLOCKED` or `DRAFT_ONLY`. A prose caveat cannot convert them into `READY`.
