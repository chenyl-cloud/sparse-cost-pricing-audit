# Data dictionary

All market observations, costs, labels and policy parameters originate in the synthetic simulator. Files ending in `.jsonl.gz` are gzip-compressed UTF-8 JSON Lines with one object per row. CSV files use a header, comma delimiter and UTF-8 line feeds. Prices and costs use 10,000 integer ticks per model price unit. Dates and seller indices are one-based. The position of an item in a price or cost array is its period minus one.

## Identifiers

| Field | Unit and use |
| --- | --- |
| `path_id` | Independent shock-path cluster. Its matched mechanisms share exogenous inputs. |
| `policy_id` | Unique policy instance assigned to the market. |
| `market_id` | Unique two-seller trajectory within a study split. |
| `method`, `budget` | With the three IDs, identify one audit account. Budget counts periods. |
| `shock`, `speed` | Shock type and adjustment-speed stratum. The label stream uses `recovery` for the speed field. |

The same development fitting paths are reused across the two development versions. For cross-version joins, retain the study name. The two calibration sets and the holdout are independent of each other and of fitting.

## Holdout archive

| File | Row unit | Fields and interpretation |
| --- | --- | --- |
| [Public quotes](../artifacts/holdout/public/holdout.jsonl.gz) | Market | IDs and 1,000 `prices` pairs, ordered by period |
| [Selection plans](../artifacts/holdout/plans/holdout.jsonl.gz) | Market | Eligible `opportunities`, ranked `events`, gap scale in ticks, public signal and ten budgeted `requests` |
| [Cost returns](../artifacts/holdout/audit/holdout.jsonl.gz) | Budgeted account | `records` contain `[period, reason, seller_1_cost_ticks, seller_2_cost_ticks]` |
| [Underlying costs](../artifacts/holdout/private/costs.jsonl.gz) | Market | Full `costs` pairs held by the simulator |
| [Mechanism labels](../artifacts/holdout/private/labels.jsonl.gz) | Market | Mechanism, shock, speed, latent `demand_shift` in ticks, response and restoration calendar, promotions, policy parameters and seller 2 common-shock lag |
| [Price-only judgments](../artifacts/holdout/blind/price_only.csv) | Market | Public-feature score, frozen cutoff and binary alarm |
| [Budgeted judgments](../artifacts/holdout/blind/budget_scores.csv) | Budgeted account | Event count, target fraction, public and cost evidence, joint standardized score, cutoff, alarm and cost-only alarm |
| [Unblinded scores](../artifacts/holdout/results/market_scores.csv) | Market and decision rule | All twelve operating points with ground truth and within-study IDs. Reference budgets 0 and 1,000 denote price-only and full-cost. |
| [Timing diagnostics](../artifacts/holdout/results/market_timing.csv) | Budgeted account | Selected count by reason and true time segment, count strictly above the market’s 75th-percentile actual excess, sum of actual excess and mean budgeted cost evidence |
| [Matched examples](../artifacts/holdout/results/examples.json) | Market window | One pair per cell. Contains 14 two-seller quotes, full costs for those periods, public event, matching error and selected audit dates. |

The `private/` directory marks the simulator-only partition during an audit. Its contents are included here for independent reproduction. Neither the public-quote processing nor budgeted adjudication step has direct access to those full trajectories. [Stage access records](../artifacts/holdout/logs/)

A selection `request` holds a `method`, a `budget`, `target_fraction`, `random_fraction` and `points` as `[period, reason]` pairs. Reasons are `random`, `highest`, `recovery`, `reserved` and `fallback`. For example, three `reserved` dates under `mix_half` at budget 5 are planned random dates. A `fallback` date fills a slot left by an exhausted recovery ranking.

An event records the `onset`, initially lower-price `leader`, `rival_trough`, selected `recovery`, local gap and excursion, the seller-specific rebound amplitudes and bounded `strength`. The ranking metric `paired_rebound_ticks` is the smaller of the two rebounds. `persistence` comes from winsorized quote changes and `public_signal` includes the frozen correction.

## Aggregate holdout tables

| Table | Primary key | Interpretation |
| --- | --- | --- |
| [rates.csv](../artifacts/holdout/results/rates.csv) | `shock, speed, negative, method, budget` | Denominators, event counts, rates, pointwise intervals, ROC AUC and low-FPR partial AUC |
| [paired_differences.csv](../artifacts/holdout/results/paired_differences.csv) | Rate key plus `reference, reference_budget` | Rate difference and paired percentile interval, computed as method minus reference |
| [paired_pauc.csv](../artifacts/holdout/results/paired_pauc.csv) | `method, budget, reference, reference_budget` | Normalized partial ROC-area contrasts and paired intervals for the overall mixture |
| [worst.csv](../artifacts/holdout/results/worst.csv) | `method, budget, metric, shock, speed, negative` | Lowest TPR, highest single-mechanism FPR or lowest single-mechanism normalized partial AUC across the six cells, including ties |

Rates and differences are stored as fractions. Multiply by 100 for percentages or percentage points. `all` aggregates the dimension indicated. `known` pools pulse and plateau costs. `negative=mixture` equally weights both negative mechanisms by including both matched negatives for every path. A subgroup partial AUC has a point estimate. Its interval columns are empty because the intervals are computed for the overall mixture. Zero alarms in a finite subgroup may yield a zero-width bootstrap interval.

## Development archive

The two development folders contain fit and calibration quotes, plans, budgeted cost returns, evaluator streams, fitted references and frozen thresholds. Only the revised development version provides separately frozen ablation thresholds and detailed diagnostic tables. Its aggregate calibration includes 200 disjoint negative markets, and its fit diagnostics use the labeled fitting panel for the full-cost reference. [Initial development](../artifacts/development-initial/) · [Frozen development](../artifacts/development-frozen/)
