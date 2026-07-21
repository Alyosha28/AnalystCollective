# Research Package Contract

`TICKER_research_package.json` is the sidecar that connects research evidence to
model assumptions, readiness, disclosures, and final artifacts. The assumptions
JSON remains a pure engine input; `_provenance_file` may point to this sidecar and
is ignored by the loader.

The portable schema is `templates/schemas/research-package.schema.json`. The
enforced gate is:

```bash
python scripts/validate_research_package.py TICKER_research_package.json \
  --assumptions TICKER_assumptions.json
```

## Stable identity and market snapshot

Record company, ticker, exchange, security type, reporting currency, and ADR
ratio where relevant. A formal target also requires current price with timestamp
and currency, diluted shares with date, cash, debt, balance-sheet date, and source
IDs. Add leases, non-controlling interests, pensions, cross-holdings, and options
when material to the equity bridge.

Never fill an unknown date with today's date. Unknown is a readiness blocker, not
an invitation to manufacture precision.

Record a dated `risk_snapshot` with `risk_free_rate`, `as_of`, and source IDs.
When a model contains `terminal_growth`, the validator checks it numerically
against this snapshot; prose assurance alone does not satisfy the gate.

## Source register

Each source has a stable `source_id` and orthogonal fields:

- `source_type`: filing, company presentation, regulatory data, market data,
  consensus provider, industry body, derived work, proxy, and so on;
- `reliability_tier`: T0-T4 from `publishing-contract.md`;
- `as_of` and `retrieved_at`;
- `freshness_status`: `current`, `stale`, or `not_applicable`;
- title, publisher, and a reproducible locator.

Connector success is not evidence quality. Provider snapshot, provider consensus,
management guidance, reported fact, derived calculation, model assumption, and
proxy are different evidence labels and must stay different. A `derived_proxy` must never
be stored or described as `provider_consensus`.

## Assumption register

Every material model input records:

- exact `input_path` matching the engine JSON;
- value, unit, and period/as-of date;
- evidence label and stable `source_ids`;
- basis and transformation;
- confidence when useful.

Derived inputs still cite the source inputs and state the calculation. Model
assumptions cite the empirical anchor and explain the judgment. Whole-file source
URLs and underscore comments do not satisfy field-level lineage.

## Conflict register

Keep competing values instead of overwriting them. Record input path, source IDs,
severity, status, working value, and resolution basis. An open high/critical
conflict blocks `target_ready` and `ownership_ready`. Preliminary work may continue
only with the conflict visible.

## Readiness

`underwriting_status` is one of:

- `preliminary`: incomplete evidence; no formal rating or target;
- `target_ready`: formal valuation prerequisites and material provenance pass;
- `ownership_ready`: target-ready plus liquidity and monitoring fields.

T4 proxies or stale material sources cannot support a formal target unless the
workflow is explicitly downgraded and the blocker is cleared with better evidence.

## Disclosure truthfulness

`disclosure.mode` is one of:

- `internal_research`;
- `publication_style_unverified`;
- `verified_external_circulation`.

External circulation requires user-verified analyst and firm identity, conflicts,
and rating-distribution context. The skill must not infer or auto-certify those
facts. Placeholder fields block release.

## Artifact lineage

When `artifacts` are registered, use paths relative to the package and SHA-256
hashes. The validator checks file existence, hashes, and report source references.
This makes the package reproducible without expanding the DCF input model.
