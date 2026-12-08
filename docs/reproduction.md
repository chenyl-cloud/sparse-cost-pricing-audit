# Reproduction guide

## Reference environment

Use Ubuntu 22.04 on x86-64 with system CPython 3.10. The reference used Python 3.10.12 and zlib 1.2.11. The versioned inputs are generated synthetic data, and the replay uses the Python standard library without network access. Use the reference environment for exact comparison of floating-point and gzip bytes.

| Item | Value |
| --- | --- |
| Development environment seed | 53812027 |
| Sampling permutation seed | 21407 |
| Held-out environment seed | 2026120805 |
| Path-bootstrap seed | 509218 |
| Independent interval-sensitivity seed | 2026120899 |

The configuration records also fix stream namespaces. They are part of the identifier and random-number derivation and should be retained for exact replay. [Initial configuration](../artifacts/development-initial/config.json) · [Frozen development configuration](../artifacts/development-frozen/config.json) · [Holdout configuration](../artifacts/holdout/config.json)

## Full replay

From the repository root, use a fresh output path.

```sh
python3 -B scripts/verify_artifacts.py
python3 -B scripts/reproduce.py --output reproduction-output
```

The replay regenerates both development panels and independent calibration samples. It recalculates price rules, reference scales and thresholds, rebuilds the holdout and reproduces the budgeted decisions and final estimates. It compares each stage’s scientific result and observed file accesses with the archive. It also checks all 71 deterministic artifacts byte-for-byte, including gzip files, thresholds, decision seals and final CSV tables. Shared inputs are included when their use is separately verified in the held-out stage. Timing and peak-memory measurements describe the reference execution.

The output has one directory per study and a `verification.json` summary. The first discrepancy causes a nonzero exit with the relevant study and file name or stage. To rerun with an empty directory, choose a fresh output name.

## Inspect the published analysis

```sh
python3 -B src/initial/check_initial.py
python3 -B src/development/compare_price_rules.py
python3 -B src/holdout/independent_statistics.py
```

These commands read the archived artifacts directly. The last command reconstructs the holdout decisions, rate tables, paired contrasts, extrema and bootstrap sensitivity computation through a separate implementation. [Independent statistics output](../artifacts/holdout/verification/independent_statistics.json) · [Validation coverage](validation.md)

## Compare tables or extend the experiment

The [data dictionary](data-dictionary.md) identifies the join keys and eligibility fields for individual-market analyses. The repository-level [digest manifest](../SHA256SUMS) provides a byte-level check of this edition. For a modified analysis, record the simulator version, random seeds, policy mix, grouping unit and selection and decision rules alongside its new results.
