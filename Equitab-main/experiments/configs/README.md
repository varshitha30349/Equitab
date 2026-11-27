# Experiment configurations

Each file is one experiment. Everything that can change a measurement is
written here, so a result can be reproduced from the file plus the commit hash
recorded alongside it.

| file | what it measures |
|---|---|
| `comparison_small.yaml` | the five methods on one small induced-infeasible instance |
| `lambda_sweep.yaml` | the proposed method across lambda in {0, 0.25, 0.5, 0.75, 1} |
| `scale_study.yaml` | diagnosis cost against instance size and granularity |
| `ablation_a1_lambda_zero.yaml` | equity term removed |
| `ablation_a2_raw_core.yaml` | MUS minimisation removed |
| `ablation_a3_sectioning_fixed.yaml` | joint re-sectioning removed |
| `ablation_a4_two_level_disabled.yaml` | two-level diagnosis removed |
| `benchmark_itc2019.yaml.template` | **a template, not a runnable config** |

## About `benchmark_itc2019.yaml.template`

It is a template on purpose. It carries no result and will not run until real
ITC-2019 XML files are placed at the paths it names and the `.template`
suffix is dropped. `experiments/instances.py` refuses a benchmark instance
whose file is absent, and also refuses one that `validate_parse` reports any
schema problem for. No ITC-2019 number may be reported from this repository
until that file parses cleanly.

## Budgets

Every bound that can truncate a measurement is in the `budgets` block. Values
here are chosen so each configuration finishes on a 2-vCPU machine; they are
not the values a published table should use, and a record produced under them
carries `truncated: true` whenever a bound was hit.
