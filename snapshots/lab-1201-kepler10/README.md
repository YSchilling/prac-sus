# lab-1201-kepler10: mixed and the image app on sut-02 with Kepler at 10 s (1 Dec 2026)

One round of [`workloads/mixed.yaml`](../../workloads/mixed.yaml) and
[`workloads/image-app.yaml`](../../workloads/image-app.yaml) on **sut-02**
(booking 232, 11:47–12:17 UTC, default tuning), run with
`tools/lab_repeat.sh --perf` and fetched with `tools/lab_fetch.py` (see
`run.json`). Both jobs are **test** data (`snapshots/index.csv`).

**Kepler fix:** before the jobs, Kepler's `monitor.staleness` was set from the
addon's 12s to 5s (now done by `lab_repeat.sh`). With 12s and a 10 s scrape,
Kepler served every second scrape from its cache, so `truth.csv` repeated each
value and lagged RAPL by a step. Here it does not:

| snapshot | Kepler repeats | mean \|Kepler − RAPL\| package / DRAM |
| --- | ---: | --- |
| lab-1201-kepler10 (5s) | 0 % | 0.67 / 0.20 W |
| lab-1129-matrix-sut02 (12s) | 50 % | 3.31 / 0.95 W |
| lab-1130-mixed (12s) | 48 % | 6.37 / 1.71 W |

## `coef-perf.json` on this run (MAE, energy error)

| job | package vs RAPL | package vs Kepler | DRAM vs RAPL | DRAM vs Kepler |
| --- | --- | --- | --- | --- |
| mixed | 1.94 W, −1.7 % | 2.19 W | 1.06 W, −7.0 % | 1.07 W |
| image-app | 1.55 W, +0.8 % | 1.57 W | 0.82 W, −10.8 % | 0.86 W |
| all | 1.84 W | 2.03 W | 1.00 W | 1.02 W |
