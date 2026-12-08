# Validation

## Counterfactual fixtures

The first fixture has two mechanistically distinct simulations with identical public quotes at every price tick for all 1,000 periods. Under constant input costs, one rival cuts its quote conditional on the other seller’s previous promotion. The other simulation uses a predetermined varying-cost schedule and both sellers quote their static competitive best responses. The blinded selector finds 24 eligible recovery events and returns the same dates and reasons for all ten method–budget combinations. The two underlying cost stores have distinct digests. [Fixture quotes](../artifacts/holdout/fixtures/public.json) · [Cost commitments](../artifacts/holdout/fixtures/commitments.json) · [Checks and full selections](../artifacts/holdout/checks/counterfactual.json)

The second fixture supplies constant quotes and yields zero eligible events. Recovery-window and both mixed rules at both budgets fill all six accounts with the expected reserved or fallback random dates. Each account has the correct number of distinct dates. A separate fixture reproduces one archived development-market selection. [Constructed scenarios](../artifacts/holdout/fixtures/)

## Partitioning and selection integrity

The holdout has zero overlapping market, policy and path IDs with development. The market, score and plan joins cover 1,800 markets. All 18,000 budgeted accounts cover 135,000 paid periods. Every returned tick agrees with its simulator value, and every paid period was selected before costs were revealed. Ten budgeted accounts and two diagnostic decisions are evaluated for every market. [Input partition](../artifacts/holdout/design/development_ids.json) · [Budgeted account log](../artifacts/holdout/logs/07_reveal.json) · [Evaluation log](../artifacts/holdout/logs/10_evaluate.json)

The stage runners allow only declared ordinary file opens and record the observed read and write sets. Public selection and price-only scoring execute without reading the full costs or mechanism labels. The reveal step opens the full-cost file only after validating the selection seal and returns only selected periods. Budgeted scoring uses its cost returns. The evaluator authenticates the separate decision seal before reading labels. These are reproducible process-level checks for the archived experiment. [Stage contracts](../src/holdout/stages.py) · [Blind score access record](../artifacts/holdout/logs/08_blind_scores.json) · [Decision seal](../artifacts/holdout/locks/decisions.json)

## Numerical checks

The independent implementation recomputes all 21,600 operating-point decisions and verifies 540 rate rows, 1,305 paired rate contrasts, 29 partial AUC contrasts and 43 extrema rows. Its alarm and aggregate mismatch counts are zero. A second, independent path-resampling seed preserves the direction of both primary paired differences. The separate initial-development reconstruction also rechecks calibration scores and strict cutoff counts. [Independent results](../artifacts/holdout/verification/independent_statistics.json) · [Numerical validation code](../src/holdout/independent_statistics.py) · [Initial calibration check](../src/initial/check_initial.py)

The full replay rebuilds 71 deterministic scientific files and compares their bytes in the reference environment. The repository manifest verifies the distributed source and artifacts before replay. [Reproduction instructions](reproduction.md)
