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

`finalize_experiment.py --export-coef python/coef-portable-disk.json`
reproduces the portable coefficients. Tests:
`.venv/bin/python -m unittest discover -s experiments`.
