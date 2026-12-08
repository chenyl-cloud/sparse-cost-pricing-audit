# Contributing

Use the pinned release when reporting results. For a software defect, provide the commit or tag, the command, the Python version and the first failing artifact or stage. The [reproduction guide](docs/reproduction.md) contains the full command sequence.

Keep new analyses in a new output directory. Document any changes to the simulator, thresholds, seeds or estimation rules with the new results. Changes to published reference outputs require a separate version and a provenance note that explains which data and conclusions changed.

Before proposing a change, verify the artifact manifest and run the complete replay on Ubuntu 22.04. Scientific changes should include a concrete validation case and a description of how the observed results differ from the published baseline. [Validation coverage](docs/validation.md)

## Reproducibility reports

Use the [reproducibility issue form](https://github.com/chenyl-cloud/sparse-cost-pricing-audit/issues/new?template=reproduction.yml) and identify the version, environment, commands, and first discrepant result. Preserve the inputs and outputs of the published study when proposing a new analysis.
