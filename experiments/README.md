# Experiments

One-off studies, kept for the record and to reproduce their results. Nothing
on the main path (`python/powermodel.py`, `python/train.py`, `tools/`) imports
these scripts; they import the model from `python/`.

| Script | Study | Results |
| --- | --- | --- |
| `experiment.py` | cache-miss model variants: smoothing, fitted awake scale | `python/README.md` |
| `evaluate_spread.py` | per-core CPU spread as a DRAM input | `docs/experiments/cpu-spread/` |
| `extract_experiments.py`, `search_inputs.py`, `finalize_experiment.py`, `experimental_features.py` | input search behind `python/coef-portable-disk.json` | `docs/experiments/input-search/` |
| `predict_experiment.py` | offline runner for experiment coefficient files | `docs/experiments/input-search/` |
| `calibrate_new_hardware.py` | how much data a model needs on new hardware | below |

`finalize_experiment.py --export-coef python/coef-portable-disk.json`
reproduces the portable coefficients. Tests:
`.venv/bin/python -m unittest discover -s experiments`.

## How much data on new hardware (15 Dec 2026)

For the 5 Jan slot on other hardware. The other tuning profile stands in for
a new machine; calibration is the first K minutes of every training job on
sut-02, scored on the target's test data (both nodes) against RAPL. MAE
package / DRAM in W:

| Target (source model) | min per job | none | shift | scale | refit |
| --- | --- | --- | --- | --- | --- |
| clean-room (`coef-perf.json`) | 2 | 7.16 / 1.47 | 11.51 / 2.20 | 4.43 / 0.34 | 2.47 / 0.38 |
| | 5 | | 8.57 / 1.54 | 2.55 / 0.97 | 2.97 / 0.37 |
| | 10 | | 7.82 / 1.32 | 2.57 / 1.27 | 1.46 / 0.38 |
| | all (74 min) | | 8.31 / 1.42 | 2.33 / 1.31 | 1.26 / 0.39 |
| default (`coef-perf-cleanroom.json`) | 2 | 7.23 / 1.67 | 7.89 / 2.04 | 9.05 / 33.11 | 33.47 / 14.77 |
| | 5 | | 6.57 / 1.56 | 5.60 / 2.04 | 2.84 / 1.31 |
| | 10 | | 6.77 / 1.59 | 4.02 / 1.54 | 1.81 / 0.87 |
| | all (113 min) | | 6.59 / 1.56 | 3.96 / 1.51 | 1.86 / 0.88 |

- A model from other hardware does not carry over, even shifted or scaled:
  the shape differs (DRAM sleeps on one, not on the other), so only a refit helps.
- A full refit reaches the all-data error at about 10 minutes per job
  (cpu, memory, io, sqlite: about 45 minutes); below 5 minutes per job it is
  unstable.
- So the slot's 4 hours fit: one round of the four jobs at 10+ minutes each
  for training, a second round for testing.
