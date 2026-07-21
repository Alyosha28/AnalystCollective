---
name: self-audit
description: >
  Pre-release gate for equity research. Validate model inputs, provenance,
  readiness, disclosure truthfulness, report mechanics, reasoning quality, and
  render integrity. Hard failures block release rather than becoming caveats.
---

# Self-Audit Gate

**Pipeline stages:** `pre-render-audit` after `report`, then
`post-render-audit` after `render`, followed by `release`. This split prevents an
audit/render dependency loop. Apply only the checks relevant to the declared
coverage mode and valuation archetype.

## Inputs

- report or memo;
- assumptions/model JSON and valuation outputs;
- `TICKER_research_package.json`;
- `../../references/publishing-contract.md`;
- `../../references/research-package-contract.md`;
- `../../references/report-critique-rubric.md`.

## Gate 1 — Executable contracts (Type A)

Before rendering, run the research-package validator, report lint, chart gate,
and the applicable model validator/engine sanity check. Do not force an
intrinsic-DCF schema onto Financials or Holding-company work.

```bash
python ../../scripts/validate_research_package.py TICKER_research_package.json --assumptions TICKER_model.json
python ../../scripts/report_lint.py TICKER_report.md --strict
```

Model gate matrix:

| Archetype | Input validation / engine sanity |
|---|---|
| Standard, Young Growth, Declining, Commodity core | `validate_assumptions.py` then `dcf_valuation.py --json` |
| Financials | `financial_valuation.py ... --json` plus financial stress output |
| Holding-company / SOTP | `sotp.py ... --json`; validate any referenced core DCF separately |
| Cyclical overlay | `cyclical_valuation.py ... --json` plus the applicable core engine |

The pre-render audit verifies that valuation JSON parses and every chart required
by the explicit mode/archetype profile exists in flat `figs/`. The post-render
audit verifies a real PDF, chart embedding, size/signature checks, previews, and
registered artifact hashes. The final release decision is run only afterward.

Any Type-A failure is `BLOCKED`. Exhausting retries changes whether work stops;
it never changes the result to pass.

## Gate 2 — Readiness and evidence (Type A)

Check the package for:

- stable issuer/security identity, reporting and price currency, ADR ratio if relevant;
- price timestamp, diluted shares/date, cash, debt, and material EV-bridge items;
- every material input mapped to source IDs, unit, period/as-of, evidence label,
  basis, and transformation;
- no dangling/duplicate IDs, `SRC-UNSPECIFIED`, or derived proxy labelled consensus;
- no open high/critical conflict supporting a formal target;
- no stale or T4 material source carrying a formal target;
- disclosure mode consistent with circulation status.

Allowed outcomes:

| Status | What may be released |
|---|---|
| `preliminary` | Internal draft, explicitly no formal rating/target |
| `target_ready` | Formal value/rating after all prerequisites pass |
| `ownership_ready` | Target-ready plus liquidity and monitoring state |
| `BLOCKED` | Nothing represented as cleared or publishable |

Do not infer personalized position size.

## Gate 3 — Eight-dimension adversarial review (Type B)

Treat the draft as anonymous work and score each dimension `PASS`, `WEAK`, or
`FAIL` with quoted evidence:

1. **Structural completeness** — does the artifact answer its declared decision?
2. **Input defensibility** — are material drivers anchored and contestable?
3. **Internal consistency** — growth/reinvestment, margins/R&D, share/TAM, g/CoC?
4. **Accounting integrity** — R&D, leases, SBC, one-offs, dilution, EV bridge?
5. **Terminal-value scrutiny** — terminal share, g, ROC, fade, sensitivity?
6. **Uncertainty handling** — scenarios/distribution, breakeven, thesis breakers?
7. **Bias and decision quality** — rigorous bear case, variant perception, why now,
   falsifier, and monitorable revisit rule?
8. **Strategic-value discipline** — if invoked, are shareholder capture,
   obligations, and externalities separated? Any externality included in the
   target is a hard failure.

A loop cannot acquit its own Type-B judgment. Prefer a different-family or human
reviewer and save the verdict artifact. If independent review is unavailable,
mark the gate `UNVERIFIED`; release may continue only when all Type-A gates pass,
circulation remains internal/unverified, and the limitation is explicit.

## Gate 4 — Disclosure truthfulness

Read `disclosure_mode` from the research package and report:

- `internal_research`: require sources, limitations, risks, dates, and not-advice
  disclaimer. Reg AC, rating distribution, firm conflicts, compensation, and
  independence statements must not be invented.
- `publication_style_unverified`: require an explicit not-cleared-for-external-
  circulation label; factual certification and negative conflict assertions are forbidden.
- `verified_external_circulation`: require user-verified analyst/firm identity,
  compensation/conflicts context, rating distribution, and applicable
  jurisdiction. Then check Appendix B completely; any placeholder blocks release.

Jurisdictional templates are formatting aids, not proof that a legal requirement
applies. Do not state legal sufficiency unless the user supplies the relevant
context and a qualified reviewer confirms it.

## Severity and routing

| Severity | Release rule |
|---|---|
| `CRITICAL` | Block; fix root cause and rerun all affected gates |
| `HIGH` | Block formal target/external release; may downgrade to preliminary if truthful |
| `MEDIUM` | Disclose and assign a monitoring/revisit rule |
| `LOW` | Fix when practical |

Route to the originating stage:

| Issue | Route |
|---|---|
| Voice, posture, disclosure text | `write-report` |
| Missing or conflicting evidence | `research` / originating analysis stage |
| Assumption/lineage mismatch | `build-assumptions` |
| Engine/math/strategic capture | `run-valuation` |
| Terminal/moat durability | `durability-check` |
| Lens interpretation/variant perception | `triangulate` |
| Chart manifest, paths, or coverage | `generate-charts` |

After a fix, rerun the affected local check and every downstream gate. Never
publish "highest-quality available" when a hard blocker remains.

## Output

Save a machine-readable verdict, for example:

```json
{
  "schema_version": "equity-audit-state.v1",
  "underwriting_status": "target_ready",
  "circulation_status": "internal",
  "disclosure_mode": "internal_research",
  "disclosure_verified_by_user": false,
  "type_a": {
    "assumptions": "PASS",
    "research_package": "PASS",
    "valuation": "PASS",
    "lint": "PASS",
    "charts": "PASS",
    "pdf": "PASS",
    "artifacts": "PASS"
  },
  "type_b": {
    "review_status": "PASS",
    "reviewer_family": "different-family-or-human",
    "dimensions": 8,
    "critical_count": 0,
    "high_count": 0
  },
  "blockers": [],
  "feedback_routing": []
}
```

Validate this structure against `../../templates/schemas/audit-state.schema.json`,
then run `python ../../scripts/release_decision.py TICKER_audit_state.json --json`.
Only its returned posture may be represented to the user; callers must not
reinterpret `BLOCKED` as publishable.

Use `BLOCKED` when any Type-A failure, CRITICAL, disclosure verification gap for
external circulation, or readiness blocker remains. A risk annotation cannot
override this invariant.
