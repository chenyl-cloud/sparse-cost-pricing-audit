# Held-out evaluation

Each point below uses the cutoff calibrated on independent development negatives. The held-out sample contains 600 punitive markets and 1,200 negative markets. Estimates and intervals use the independent shock path as the sampling unit. Firm-level prices and individual periods are observations within a path. [Rate table](../artifacts/holdout/results/rates.csv) · [Statistical methods](methods.md#statistical-analysis)

## Overall performance

| Periods | Rule | Detections | False alarms, overall | False alarms, high pricing | False alarms, pass-through | Normalized pAUC [95% CI] |
| --- | --- | --- | --- | --- | --- | --- |
| 5 | Random | 332/600 (55.33%) | 58/1200 (4.83%) | 58/600 (9.67%) | 0/600 (0.00%) | 0.5107 [0.4671, 0.5574] |
| 5 | Highest mean quote | 493/600 (82.17%) | 66/1200 (5.50%) | 66/600 (11.00%) | 0/600 (0.00%) | 0.7676 [0.7275, 0.8063] |
| 5 | Recovery windows | 530/600 (88.33%) | 65/1200 (5.42%) | 65/600 (10.83%) | 0/600 (0.00%) | 0.8260 [0.7932, 0.8579] |
| 5 | Mixed, reserve one | 514/600 (85.67%) | 57/1200 (4.75%) | 57/600 (9.50%) | 0/600 (0.00%) | 0.8081 [0.7716, 0.8415] |
| 5 | Mixed, reserve half | 444/600 (74.00%) | 55/1200 (4.58%) | 55/600 (9.17%) | 0/600 (0.00%) | 0.7227 [0.6820, 0.7621] |
| 10 | Random | 311/600 (51.83%) | 50/1200 (4.17%) | 50/600 (8.33%) | 0/600 (0.00%) | 0.5281 [0.4842, 0.5742] |
| 10 | Highest mean quote | 492/600 (82.00%) | 67/1200 (5.58%) | 67/600 (11.17%) | 0/600 (0.00%) | 0.7570 [0.7168, 0.7968] |
| 10 | Recovery windows | 526/600 (87.67%) | 61/1200 (5.08%) | 61/600 (10.17%) | 0/600 (0.00%) | 0.8216 [0.7883, 0.8534] |
| 10 | Mixed, reserve one | 522/600 (87.00%) | 60/1200 (5.00%) | 60/600 (10.00%) | 0/600 (0.00%) | 0.8156 [0.7810, 0.8481] |
| 10 | Mixed, reserve half | 471/600 (78.50%) | 55/1200 (4.58%) | 55/600 (9.17%) | 0/600 (0.00%) | 0.7492 [0.7092, 0.7877] |
| 0 | Price-only reference | 421/600 (70.17%) | 76/1200 (6.33%) | 38/600 (6.33%) | 38/600 (6.33%) | 0.6318 [0.5790, 0.6869] |
| 1000 | Full-cost reference | 319/600 (53.17%) | 53/1200 (4.42%) | 53/600 (8.83%) | 0/600 (0.00%) | 0.5263 [0.4831, 0.5706] |

The two references are diagnostic operating points. The price-only reference uses its own frozen public-price cutoff. The full-cost reference summarizes evidence over all 1,000 periods and uses the frozen random-ten cutoff. The latter averages brief restorations together with other periods, so its score can rank markets differently from the window-specific scores. The five budgeted procedures share the same nominal calibration target. Their realized false-alarm rates vary on new markets.

## Performance by mechanism, adjustment speed and shock

Each cell shows **punitive detections / high-price false alarms / competitive pass-through false alarms**. Every count has a denominator of 100. The mixed false-alarm denominator within a cell is 200.

| Rule and periods | Pulse, fast | Pulse, gradual | Plateau, fast | Plateau, gradual | Staggered, fast | Staggered, gradual |
| --- | --- | --- | --- | --- | --- | --- |
| Random, 5 | 49 / 7 / 0 | 54 / 16 / 0 | 63 / 15 / 0 | 58 / 12 / 0 | 51 / 3 / 0 | 57 / 5 / 0 |
| Highest mean quote, 5 | 80 / 8 / 0 | 80 / 15 / 0 | 93 / 16 / 0 | 83 / 14 / 0 | 78 / 7 / 0 | 79 / 6 / 0 |
| Recovery windows, 5 | 88 / 8 / 0 | 91 / 17 / 0 | 95 / 14 / 0 | 88 / 10 / 0 | 84 / 6 / 0 | 84 / 10 / 0 |
| Mixed, reserve one, 5 | 85 / 7 / 0 | 87 / 16 / 0 | 94 / 12 / 0 | 82 / 10 / 0 | 83 / 4 / 0 | 83 / 8 / 0 |
| Mixed, reserve half, 5 | 73 / 8 / 0 | 72 / 15 / 0 | 84 / 12 / 0 | 73 / 10 / 0 | 69 / 4 / 0 | 73 / 6 / 0 |
| Random, 10 | 45 / 6 / 0 | 53 / 16 / 0 | 59 / 14 / 0 | 54 / 7 / 0 | 49 / 2 / 0 | 51 / 5 / 0 |
| Highest mean quote, 10 | 82 / 8 / 0 | 76 / 16 / 0 | 94 / 17 / 0 | 81 / 13 / 0 | 81 / 7 / 0 | 78 / 6 / 0 |
| Recovery windows, 10 | 88 / 8 / 0 | 90 / 17 / 0 | 95 / 13 / 0 | 86 / 11 / 0 | 84 / 4 / 0 | 83 / 8 / 0 |
| Mixed, reserve one, 10 | 88 / 7 / 0 | 89 / 17 / 0 | 95 / 13 / 0 | 83 / 11 / 0 | 84 / 4 / 0 | 83 / 8 / 0 |
| Mixed, reserve half, 10 | 81 / 7 / 0 | 74 / 16 / 0 | 87 / 11 / 0 | 74 / 10 / 0 | 78 / 4 / 0 | 77 / 7 / 0 |
| Price-only reference, 0 | 69 / 5 / 5 | 83 / 11 / 11 | 76 / 6 / 6 | 74 / 10 / 10 | 58 / 3 / 3 | 61 / 3 / 3 |
| Full-cost reference, 1000 | 48 / 7 / 0 | 56 / 15 / 0 | 58 / 14 / 0 | 48 / 8 / 0 | 55 / 3 / 0 | 54 / 6 / 0 |

Recovery sampling at ten periods achieved 89.75% detection (359/400) and 6.13% false alarms (49/800) across familiar pulse and plateau shock types, with normalized pAUC 0.8183. Under the previously unseen staggered shock it achieved 83.50% detection (167/200), 3.00% false alarms (12/400) and normalized pAUC 0.8409. The gradual staggered cell had its lowest detection (83/100). The gradual pulse cell had its highest false-alarm rate against nonreactive high pricing (17/100), and its lowest pAUC against that mechanism was 0.6820 in both the gradual pulse and gradual plateau cells. [All subgroup estimates and denominators](../artifacts/holdout/results/rates.csv) · [Extrema, including ties](../artifacts/holdout/results/worst.csv)

## Paired comparisons

Rates are in percentage points. Intervals are pointwise and based on 2,000 stratified path resamples. A dash marks a subgroup partial-AUC interval because the analysis calculates those intervals for the overall mixture.

| Population | Contrast | Detection difference, pp [95% CI] | False-alarm difference, pp [95% CI] | Normalized pAUC difference [95% CI] |
| --- | --- | --- | --- | --- |
| All paths | Recovery windows 5 − Random 5 | +33.00 [+29.00, +37.00] | +0.58 [-0.17, +1.33] | +0.3153 [+0.2819, +0.3473] |
| All paths | Recovery windows 10 − Random 10 | +35.83 [+31.83, +39.67] | +0.92 [+0.25, +1.67] | +0.2935 [+0.2619, +0.3245] |
| All paths | Recovery windows 10 − Highest mean quote 10 | +5.67 [+3.67, +7.83] | -0.50 [-1.25, +0.25] | +0.0645 [+0.0482, +0.0807] |
| All paths | Recovery windows 10 − Price-only reference 0 | +17.50 [+14.50, +20.50] | -1.25 [-3.08, +0.59] | +0.1898 [+0.1432, +0.2358] |
| All paths | Recovery windows 10 − Recovery windows 5 | -0.67 [-1.50, 0.00] | -0.33 [-0.83, +0.08] | -0.0044 [-0.0104, +0.0015] |
| Staggered | Recovery windows 10 − Random 10 | +33.50 [+26.50, +40.50] | +1.25 [+0.25, +2.50] | — |
| Staggered, gradual | Mixed, reserve one 10 − Random 10 | +32.00 [+22.00, +42.00] | +1.50 [0.00, +3.00] | — |
| Staggered, gradual | Mixed, reserve half 10 − Random 10 | +26.00 [+18.00, +34.02] | +1.00 [0.00, +2.50] | — |

Ten-period recovery sampling identifies more of the targeted policies and raises the false-alarm rate relative to random sampling at the archived working points. The paired partial-AUC improvement characterizes ranking over the full 0–10% false-alarm interval. Adding five queries to the recovery rule lowers the detection point estimate by 0.67 percentage points in this sample. Cutoffs are fixed separately by budget, and the added periods may include lower-ranked recoveries. [All 1,305 paired rate contrasts](../artifacts/holdout/results/paired_differences.csv) · [All 29 paired pAUC contrasts](../artifacts/holdout/results/paired_pauc.csv)

## Selected periods and example trajectories

Among 6,000 periods selected from punitive markets at budget ten, recovery-window sampling selects 5,603 periods with restoration premia and 5,668 periods above the trajectory’s 75th-percentile realized competitive excess. Random sampling selects 645 and 1,486 periods respectively. The corresponding numbers inside the punishment period are zero and 346. Recovery sampling falls back to a random draw for 1/6,000 slots in punitive markets and for 335/6,000 slots in each negative mechanism. [Timing by market](../artifacts/holdout/results/market_timing.csv)

Six matched pairs illustrate similar public price movements under the punitive and nonreactive policies. A pair shares its shock path, onset and initially discounting seller. In the selected gradual staggered pair both markets have an onset at period 759. The punitive market’s public recovery is at period 767 after a strategic response. The nonreactive market reaches its recovery at period 770 after a prebooked discount. The 14-period quote-change RMSE is 0.2155 price units, and neither market alarms at the recovery-ten cutoff. For exactly identical quotes under contrasting mechanisms, see the separate constructed control. [Matched observations and costs](../artifacts/holdout/results/examples.json) · [Identical-quote fixture](validation.md#counterfactual-fixtures)

## Scope and limitations

1. **Restoration settings.** The six-period price restoration adds 0.8 times the ordinary markup to both sellers’ targets. The concentration of high-excess observations in selected recovery windows is documented for this policy and parameter family. Different durations or magnitudes require their own evaluation.
2. **Negative-mechanism mix.** At budget ten the recovery rule observes 61/600 false alarms in nonreactive high-price markets and 0/600 in pass-through markets. The 5.08% combined estimate depends on equal representation. A subgroup with zero alarms in 100 markets still has a 2.95% one-sided 95% binomial upper bound.
3. **Operating-point trade-off.** The observed detection gain and the 0.92-percentage-point increase in false alarms are joint features of the calibrated work points. Equal-false-alarm claims require comparisons at a common realized false-alarm rate. The pointwise intervals do not adjust for simultaneous comparisons across methods and subgroups.
4. **Mixed sampling under staggered adjustment.** At budget ten in the staggered gradual cell, reserving one random period yields 83/100 detections and 8/200 false alarms. Reserving half yields 77/100 and 7/200. Uniform random sampling yields 51/100 and 5/200. The two mixed rules increase both detection and false-alarm point estimates in this cell. The evaluated policy family remains the three prespecified mechanisms.

The evidence addresses mechanism labels in simulated linear-demand markets. The same public movement can result from multiple cost and policy processes. Broader application depends on validating the reference and cost signals in the intended setting. [Per-market judged outcomes](../artifacts/holdout/results/market_scores.csv) · [Independent validation](validation.md)
