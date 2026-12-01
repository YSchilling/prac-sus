# lab-1201-cleanroom-perf2: clean-room cpu-bound, round 2 (1 Dec 2026)

A second round of cpu-bound on **sut-02** in clean-room tuning with the perf
collector on (booking 233, 14:21–14:39 UTC), right after
[`lab-1201-cleanroom-perf`](../lab-1201-cleanroom-perf/README.md). Role
**test**: held out from the clean-room fit and from choosing the detection
threshold.

| MAE against RAPL | package | DRAM |
| --- | --- | --- |
| clean-room fit on `lab-1201-cleanroom-perf` | 0.97 W, 2.0 % | 0.05 W, 0.7 % |
| `coef-perf.json` (default tuning) | 7.69 W, 18.3 % | 1.79 W, 26.1 % |

Profile detection (mean cycles / ref-cycles over the last 5 minutes of steps
with at least 5 % CPU, clean-room below 0.88): correct for all 98 decided
steps; the 10 steps before the first load stay undecided. Median ratio under
load 0.82.
