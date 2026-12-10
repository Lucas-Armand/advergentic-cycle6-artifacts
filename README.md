# Advergentic cycle 6 artifact bundle

This bundle contains the simulator builder, the synthetic telemetry emitted by cycle 6, and the notebook used to compare that output with held-out telemetry.

## Contents

- `simulator.py`, `simulator_config.json`, and `test_simulator.py`: cycle-6 generator, graph configuration, and implementation checks.
- `data/synthetic_cycle6.csv`: the generated cycle-6 dataset (238,657 readings; long format).
- `notebooks/cycle6_comparison.ipynb`: comparison notebook with its saved analysis outputs.
- `inputs/telemetry_dictionary.md` and `inputs/location_context.json`: field meanings and scenario coordinates supplied to the simulator.

## Source run

The files were taken from cycle 6 of `gpt6-luna-pairwise-noresample-20261129-run1`. The synthetic CSV is byte-identical to that cycle's `generated.csv` (SHA-256 `7b6fd72326c8b2d91146ccaa4adc81d091d5b54a4a79a3627b8c9f57ccdc90c7`). The cycle's simulator source, configuration, tests, dictionary, and coordinates are included to identify the generator that produced it.

The original held-out telemetry is not included. To rerun the notebook, provide the authorized CSV path in `BUSPAS_REAL_HELDOUT_CSV`, or place `original_test_july_november.csv` in this bundle's `data/` directory. The notebook's existing outputs are retained so the comparison can be reviewed without that file.

## Generate a new synthetic dataset

Use Python 3.11 or later. From this directory:

```sh
python -B simulator.py --seed 42 --start 2026-07-14 --end 2026-11-18 \
  --config simulator_config.json --output data/generated_new.csv
```

The command creates a new stochastic realization; it does not overwrite the archived cycle-6 output. Install the notebook dependencies with `pip install -r requirements.txt`.

## Notebook

Open `notebooks/cycle6_comparison.ipynb` in Jupyter. If the real held-out CSV is outside `data/`, set `BUSPAS_REAL_HELDOUT_CSV` in the notebook kernel environment before running the first cell. The notebook compares marginals and temporal/cross-metric summaries; these diagnostics are not causal validation.

## Scope

The simulator is an explanatory research prototype, not an operationally validated model. Public references and calibration evidence support documented assumptions, but do not establish deployed hardware or validate all model coefficients. The synthetic output is a research artifact and should not be presented as observed BusPas telemetry.
