# Strategic Value Bridge

Use this reference when a company is tied to national strategy, critical
infrastructure, defense, energy security, key minerals, maritime/logistics
security, domestic substitution, AI compute infrastructure, food security, or
another policy-sensitive bottleneck.

The core discipline is simple: **national value is not automatically minority
shareholder value**. A report may argue for strategic value only after it shows
the transmission channel into cash flow, capital cost, asset access, option
value, or shareholder distributions. National/security externalities that do not
pass that test are disclosed outside the target price.

## 1. Classify the strategic claim

Place every claim into one of three buckets:

| Bucket | Goes into target price? | Examples |
|---|---:|---|
| Shareholder-capturable strategic value | Yes, if quantified | lower WACC, concessional financing, better project access, higher allowed utilization, strategic asset injection, tax benefit, higher survival odds, durable volume floor |
| Strategic obligation / policy constraint | Yes, as a negative item | mandatory supply, uneconomic capacity, price restraint, low-return capex, working-capital burden, sanctions/geopolitical compliance cost |
| National/social externality | No; disclose separately | avoided supply-chain disruption, national reserve value, military/logistics resilience, employment stability, macro insurance value |

This separation prevents the common error: adding a "strategic premium" to the
share-price target while ignoring who captures the benefit.

## 2. Convert story to valuation mechanics

Map each item to one of four valuation channels:

1. **FCFF channel:** volume floor, price floor, tax advantage, margin support,
   working-capital release, or capex subsidy.
2. **WACC channel:** lower debt spread, lower refinancing risk, lower country or
   project risk, higher survival probability.
3. **Option channel:** preferential access to licenses, reserves, shipping
   lanes, grid connections, computing quotas, or asset injections.
4. **Distribution channel:** policy-tolerated buybacks/dividends, reduced
   capital lock-up, or lower debt reserve need.

If a claim cannot be mapped to one of those channels, treat it as an externality.

Use a two-ledger structure:

```text
Strategic-adjusted shareholder value
= commercial mid-cycle value
+ shareholder-capturable strategic benefits
- strategic obligations / policy constraints

National externality shadow value
= avoided-loss value
+ replacement-system cost
+ tail-insurance value
- public or hidden costs
```

The first ledger is eligible for the share-price target. The second ledger is
not. A quantified externality can be disclosed only when the report provides a
standalone externality model.

Externality model choices:

- `avoided_loss`: crisis probability reduction x crisis loss x duration x
  company contribution share.
- `replacement_cost`: minimum cost to replicate the same strategic function
  through reserves, routes, capacity, inventories, or substitute assets.
- `tail_insurance`: tail-event probability x protected value x resilience
  probability lift x company contribution share.
- `shadow_price`: externally estimated shadow value with source and scope.
- `composite`: sum of the available avoided-loss, replacement-cost, tail-
  insurance, and shadow-price inputs, less public or hidden costs.
- `unquantified`: use when no externality model exists; the value is disclosed
  qualitatively and set to zero in the per-share field.

When a national externality is quantified, report the capture ratio:

```text
capture_ratio = shareholder-capturable strategic value
                / (shareholder-capturable strategic value
                   + quantified national externality shadow value)
```

If the national externality is unquantified, do not show a capture ratio.

## 3. Run three scenarios

Strategic companies need more than a base DCF:

- **Commercial mid-cycle:** ordinary normalized economics; no vague policy
  premium.
- **Strategic revaluation:** explicit shareholder-capturable benefits flow
  through FCFF, WACC, option value, or distributions.
- **Strategic obligation:** policy tasks, low-return capex, price restraint,
  geopolitical friction, or state-aligned capital allocation reduce value.

The report should show which scenario the market price already implies. For
cyclicals, this is an overlay on the mid-cycle deck; it is not permission to
capitalize spot prices forever.

## 4. Use the deterministic bridge

Create a JSON input matching
`templates/schemas/strategic_value.schema.json`, then run via the `ac` CLI:

```bash
ac run <TICKER> --price <PRICE> --strategic coverage/<TICKER>/data/strategic_value_input.json
ac charts <TICKER>
```

(Direct Python module API: `analyst_collective.engine.strategic.load_and_calculate` and
`analyst_collective.charts.render_single("strategic_value_bridge", ...)`.)

The output contains:

- `base_value_per_share`
- `commercial_value_per_share`
- `capturable_strategic_value_per_share`
- `strategic_obligation_discount_per_share`
- `net_shareholder_strategic_value_per_share`
- `strategic_adjusted_value_per_share`
- `national_externality_shadow_value_per_share`
- `non_shareholder_externality_per_share_equivalent`
- `national_strategic_value_per_share_equivalent`
- `shareholder_capture_ratio_of_quantified_strategic_value`
- `included_in_target` and `excluded_from_target`

Only `strategic_adjusted_value_per_share` is eligible for the target-price
discussion. Externalities belong in a separate paragraph and the numbers ledger.
Do not show a per-share externality estimate unless a standalone avoided-cost,
replacement-cost, or shadow-price model supports it. If that model does not
exist, set the externality value to zero, label it "unquantified", and state that
it is excluded from the target price.

## 5. Report wording

Use this structure:

1. State the commercial value first.
2. State the shareholder-capturable strategic value and its transmission channel.
3. State strategic obligations and policy constraints as offsets.
4. State national externalities explicitly as "not included in target price";
   quantify them only if a separate externality model exists.
5. Show the strategic value bridge chart.
6. Re-run the conclusion using both commercial and strategic-adjusted values.

Avoid:

- "strategic premium" without a channel;
- treating policy importance as a perpetual terminal-ROC moat;
- using state support to lower WACC while also adding a separate survival option
  for the same risk without explaining why there is no double count;
- ignoring the obligation side of strategic importance.

## 6. Self-check gate

Before publishing a report with strategic claims:

- [ ] The report distinguishes shareholder-capturable value, obligations, and
      externalities.
- [ ] Every included item has a transmission channel and source tier.
- [ ] Externalities are explicitly excluded from the target price.
- [ ] Any per-share externality number is backed by a separate avoided-cost,
      replacement-cost, or shadow-price model; otherwise it is unquantified.
- [ ] The strategic obligation case is as concrete as the strategic upside case.
- [ ] `ac render <TICKER>` (strict lint) passes.
