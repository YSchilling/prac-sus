# laptop-1215-test: second round on the laptop (15 Dec 2026)

cpu-bound and the sqlite app, right after
[`laptop-1215-train`](../laptop-1215-train/README.md), same setup. Role test.

| MAE against RAPL, package | cpu-bound | sqlite app | pooled | energy |
| --- | --- | --- | --- | --- |
| `coef-laptop.json` (trained on the laptop) | 0.63 W | 2.15 W | 1.49 W (15 %) | +1.3 % |
| `coef-perf.json` (Xeon SUTs) | 35.8 W | 23.9 W | 29.1 W (262 %) | +219 % |
| `coef-portable-disk.json` (fallback) | 33.9 W | 17.1 W | 24.4 W (205 %) | +183 % |

A model from other hardware does not transfer; 80 minutes of the laptop's
own data does.
