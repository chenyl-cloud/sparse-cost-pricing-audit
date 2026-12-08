# Sparse-Cost Pricing Audit

A reproducible synthetic study of **when to verify input costs** in a two-seller pricing audit. Each market provides 1,000 periods of public quotes. An auditor may verify both sellers’ unit costs at five or ten distinct periods. The outcome is detection of a specified punishment-and-restoration policy in simulations with known mechanism labels.

[简体中文](README.zh-CN.md) · [Methods](docs/methods.md) · [Results](docs/results.md) · [Reproduction](docs/reproduction.md) · [Data dictionary](docs/data-dictionary.md)

## Main result

The held-out panel contains 600 independent shock paths and 1,800 markets across three shock types and two adjustment speeds. Each path pairs a punishment policy with competitive cost pass-through and nonreactive high pricing. Each procedure uses its own threshold frozen at the same 5% development target.

| Verified periods | Sampling rule | Detection rate | False-alarm rate | Normalized partial AUC, 0–10% FPR |
| ---: | --- | ---: | ---: | ---: |
| 5 | Uniform random | 55.33% | 4.83% | 0.5107 |
| 5 | Recovery windows | 88.33% | 5.42% | 0.8260 |
| 10 | Uniform random | 51.83% | 4.17% | 0.5281 |
| 10 | Recovery windows | 87.67% | 5.08% | 0.8216 |

At ten verified periods, recovery-window sampling gained **35.83 percentage points** in detection (paired 95% interval 31.83 to 39.67) and incurred **0.92 percentage points** more false alarms (0.25 to 1.67). The 61 recovery-window false alarms came from 600 nonreactive high-price markets. The 600 pass-through markets produced zero alarms at this threshold. The larger detection rate and partial AUC are specific to this simulation and its six-period restoration premium. [Complete results and limitations](docs/results.md) · [Machine-readable estimates](artifacts/holdout/results/rates.csv)

## Reproduce

Run from a fresh checkout with system CPython 3.10 on Ubuntu 22.04 x86-64. All synthetic inputs and reference artifacts are bundled. The main pipeline uses the Python standard library.

```sh
python3 -B scripts/verify_artifacts.py
python3 -B scripts/reproduce.py --output reproduction-output
```

The second command regenerates the preliminary development study, the frozen development and calibration study, and the full holdout. It also checks the observed file accesses, the counterfactual fixtures and the independently recomputed statistics. [Reproduction steps](docs/reproduction.md) · [Validation design](docs/validation.md)

## Archive contents

| Path | Contents |
| --- | --- |
| [src/](src/) | Market simulation, audit rules, evaluation and independent numerical checks |
| [artifacts/development-initial/](artifacts/development-initial/) | Preliminary simulator, fitting and calibration evidence |
| [artifacts/development-frozen/](artifacts/development-frozen/) | Final development observations, calibration thresholds and diagnostics |
| [artifacts/holdout/](artifacts/holdout/) | Public quotes, selected periods, audit returns, blinded decisions, ground truth and results |
| [artifacts/provenance.json](artifacts/provenance.json) | Source archive fingerprints and frozen-design provenance |


## Verification coverage

The automated replay uses the synthetic simulator, the frozen calibration protocol, and the holdout ledger, then compares the deterministic files and independent statistics. The documented CPython and zlib versions specify the reference environment. [Reproduction](docs/reproduction.md)

## Citation and reuse

Cite the [exact release](https://github.com/chenyl-cloud/sparse-cost-pricing-audit/releases/tag/v1.0.1) using the [citation metadata](CITATION.cff). See the [software and research artifact notices](NOTICE.md) for source attribution and applicable licenses.
