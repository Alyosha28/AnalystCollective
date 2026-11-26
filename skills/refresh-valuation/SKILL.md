---
name: refresh-valuation
description: >
  Mode C: Keep an existing coverage/<TICKER>/ valuation current. Archive prior
  model/report/review into history/<date>/ via `ac refresh`, fetch updated data,
  compute driver deltas (CONFIRMS/STRENGTHENS/WEAKENS/BREAKS), re-run `ac`
  pipeline when inputs change, and publish a dated update memo.
---

# Refresh Valuation (Mode C)

**Pipeline stage:** `refresh`. Updates an existing valuation with new developments without
overwriting historical artifacts (`references/live-tracking.md`).

## 1. Archive Prior State and Emit Refresh Delta

Run `ac refresh` first. This atomically moves `model/`, `report/`, and `review/` into
`coverage/<TICKER>/history/<YYYY-MM-DD>/`, recreates fresh working directories, and
writes `coverage/<TICKER>/data/refresh_delta.json` containing `prior_valuation`,
`prior_assumptions`, and `driver_deltas` skeletons:

```bash
ac refresh <TICKER> [--date YYYY-MM-DD]
ac fetch <TICKER> [--financials]
```

Never overwrite `history/<date>/` archives in place.

## 2. Targeted Dated Sweep & Driver Delta

Sweep developments since `prior_as_of` across earnings results, guidance, regulation/legal,
competitive moves, theme/demand signals, capital actions, price/multiple moves, and
consensus revisions. Assign stable `SRC-...` IDs and tiers in `data/research_package.json`.

Evaluate each stable driver ID (`DRV-revenue-growth`, `DRV-operating-margin`,
`DRV-sales-to-capital`, `DRV-cost-of-capital`) in `data/refresh_delta.json`:

| Verdict | Meaning | Mechanical Action |
|---|---|---|
| `CONFIRMS` | Data sits within model path | Keep assumption; re-run reverse-DCF at current price |
| `STRENGTHENS` | Favorable shift | Re-run full suite if input changes; else note sensitivity |
| `WEAKENS` | Unfavorable shift, thesis intact | Re-run full suite if input changes; else note sensitivity |
| `BREAKS` | Invalidates core assumption | Update `assumptions.json`, re-run full engine & reassess posture |

**Mechanical rule:** Any change to an executable input in `data/assumptions.json` requires
`ac sync-package` + full `ac run` + fresh `ac charts` + `ac render` + `ac release`. Even if
no driver breaks, always re-run `ac run <TICKER> --price <CURRENT_PRICE>` so `reverse_dcf.json`
and `mc.json` reflect the current stock price.

## 3. Publish Update Memo (Template C) and Clear Gates

Author `coverage/<TICKER>/report/report.md` using Template C (`references/output-templates.md`,
`coverage_mode: refresh`) in investor-facing prose (`references/report-voice.md`):
- Header: prior call & date -> updated call & date, price `then -> now`, new `valid-as-of` / `revisit-by`.
- Dated developments prose tagged `CONFIRMS` / `STRENGTHENS` / `WEAKENS` / `BREAKS`.
- Driver delta table (`Driver ID`, `Prior`, `Now`, `Delta`, `Source IDs`, `Verdict`).
- Revised valuation (if any driver broke) or confirmation rationale.
- Price-implied re-test (`reverse_dcf.json` at current price).
- Refreshed catalyst calendar and monitoring triggers.

Run the deterministic gates and Type-B review:

```bash
ac sync-package <TICKER>
ac review-pack <TICKER> --gate assumptions   # when assumptions changed
ac run <TICKER> --price <CURRENT_PRICE>
ac charts <TICKER>
ac render <TICKER> --verify-visual
ac review-pack <TICKER> --gate final
# Record independent Type-B verdicts (or explicit --unverified internal draft)
ac verdict record <TICKER> --gate final --in <verdict.json> --author-family <author_family>
ac release <TICKER> --json
```

## Self-Check

- [ ] Prior state archived cleanly under `history/<date>/`; `data/refresh_delta.json` completed.
- [ ] Every development is dated and source-tiered (`SRC-...`); driver delta explicit for all four drivers.
- [ ] Reverse DCF re-run at current price; any broken/modified input triggered a full `ac run`.
- [ ] Catalyst calendar and `valid-as-of` / `revisit-by` stamps refreshed; `ac release` verified.
