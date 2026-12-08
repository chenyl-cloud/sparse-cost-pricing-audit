# Experimental methods

## Research question

How does the timing of a small number of cost verifications affect detection of a specified reactive pricing policy? The market simulator, the auditor and the evaluator have different data access. The auditor sees the complete posted-price trajectory, a declared demand model and the cost response at each prepaid period. The evaluator has the realized demand, full cost series and known policy labels. One query reveals both sellers’ unit costs for one period.

## Markets and study design

Each simulated market has 1,000 observations. Seller $i$ faces linear demand $q_i = a + u_t - b p_i + d p_j$ with $a=8$, $b=1$ and $d=0.35$. The simulator calculates interior static Bertrand prices at the realized costs and demand shift. Quotes adjust toward policy-specific targets with noise. The competitive audit reference uses the declared demand with $u_t=0$. The realized demand shift enters only the simulation and post-unblinding diagnostics. [Model implementation](../src/development/market.py) · [Parameters](../artifacts/development-frozen/config.json)

- **Competitive pass-through** quotes toward competitive targets with scheduled promotions and no strategic response to a rival’s undercut.
- **Nonreactive high pricing** includes an ordinary markup and prebooked promotion schedules. Its policy responds to cost and its calendar.
- **Punishment and restoration** adds an observation-dependent response to a sufficiently large previous undercut. The triggered response lasts two to four periods. A six-period restoration raises both targets by 0.8 times the ordinary markup above the nonpunishment targets.

The frozen development design uses 48 paired fitting paths (144 markets) and 200 disjoint negative calibration markets (one per path). The 200 markets include 50 in each negative-mechanism × adjustment-speed cell. Earlier development used the same fitting paths and a separate calibration draw. It is included to document how the final public-price signal was selected on development data. [Development diagnostic tables](../artifacts/development-frozen/verification/) · [Development lineage](../artifacts/development-frozen/verification/lineage.json)

The holdout adds 100 independent paths in each of six shock × speed cells. Each path produces one market of each mechanism with paired exogenous inputs. Pulse and plateau shocks are familiar from development. Under the staggered plateau shock only seller 2 receives the same scheduled common-cost component four periods later. Background common innovations remain synchronous. The holdout seed is fixed at 2026120805. A sample of 100 paths per cell produces an approximate 5.9-percentage-point 95% binomial half-width for a mechanism with 10% false alarms. [Holdout configuration](../artifacts/holdout/config.json) · [Staggered shock implementation](../src/holdout/environment.py)

## Price events and cost selection

For each eligible period, form the signed two-seller price gap and subtract its preceding 20-period median. Divide by the median absolute local gap innovation for the trajectory, floored at one price tick. Detect an undercut when the standardized excursion exceeds the frozen development quantile and the lower-price seller has itself reduced its quote. Use at least 13 periods between qualifying onsets. The opposing seller must reach a sufficiently low quote within five periods. Search up to 12 periods after onset for recovery of both quotes and narrowing of the gap. Rank distinct eligible recovery dates by the smaller of the two price gains, then by earlier recovery and earlier onset. [Event and tie rules](../artifacts/development-frozen/frozen/price_rule.json)

The public-price feature sums the bounded strengths of bilateral cycles per eligible undercut opportunity. The final signal subtracts the fitted slope times centered lag-one persistence of winsorized midquote changes. The persistence proxy is clipped to its fitted negative-panel range. The order and counts of selected dates depend on public quotes, the frozen rule and a seeded random permutation. [Event implementation](../src/development/selection.py)

| Identifier | Cost-query allocation |
| --- | --- |
| `random` | Uniform sampling without replacement across all 1,000 periods |
| `highest` | Highest two-seller mean quote, with earlier period as the tie breaker |
| `recovery` | Highest-ranked eligible recovery dates, with uniform fallback for a shortfall |
| `mix_one` | Reserve one uniform random period and fill the remainder using recovery dates with fallback |
| `mix_half` | Reserve `ceil(B/2)` uniform random periods and fill the remainder using recovery dates with fallback |

The same path-level permutation is used across rules and sister policies. A market pays for exactly $B$ distinct periods. Reserved random dates cannot consume a recovery slot twice. [Published plans](../artifacts/holdout/plans/holdout.jsonl.gz) · [Cost returns](../artifacts/holdout/audit/holdout.jsonl.gz)

## Score, thresholds and evaluation

The cost feature is the mean positive quote excess over the static competitive reference plus a fitted offset. The offset comes from random ten-period queries on the 48 fit-panel competitive markets. Freeze the means and sample standard deviations from the fit-panel negative markets. The audit score is the smaller of the standardized public-price and cost features. Each rule and budget uses its own conservative upper-tail cutoff determined on the 200 independent calibration negatives. The decision is strictly `score > cutoff`. Each primary configuration achieves 10/200 false alarms on calibration. [Score definition](../artifacts/development-frozen/frozen/score_rule.json) · [Full-precision thresholds](../artifacts/development-frozen/frozen/thresholds.csv)

In the holdout, seal the public quote plans and price-only decisions before revealing costs. Return only the sealed dates. Seal the resulting budgeted decisions before joining evaluator labels. The full-cost reference averages across all 1,000 periods under the same competitive reference, then uses the frozen random-ten cutoff as a diagnostic. The price-only reference uses the separately calibrated price-feature cutoff. Both references are reported alongside the budgeted comparisons. [Selection seal](../artifacts/holdout/locks/selection.json) · [Decision seal](../artifacts/holdout/locks/decisions.json)

## Statistical analysis

Report detections among punitive markets and false alarms among competitive pass-through and nonreactive high-price markets. In the overall mixture the two negative mechanisms receive equal weight. Compute rate differences on paired outcomes using 2,000 bootstrap draws of independent paths, stratified by shock and adjustment speed. Each resampled path carries all mechanism, rule and budget observations. Report pointwise 95% percentile intervals.

Integrate the empirical ROC from false-alarm rate zero to 0.10. Group tied scores, interpolate at the upper boundary and divide the area by 0.10 to express the normalized partial AUC. Report partial-AUC point estimates by stratum and paired intervals for the overall mixture. This ranking measure and the single frozen operating points answer different questions. [Estimation implementation](../src/holdout/metrics.py) · [Paired contrasts](../artifacts/holdout/results/paired_differences.csv)
