# lab-1201-cleanroom-perf: clean-room tuning on sut-02 with cache-miss counters (1 Dec 2026)

One round of cpu-bound, memory-bound, io-bound and the sqlite app on
**sut-02** (booking 233, 13:00–14:19 UTC) with the lab's **clean-room** tuning
(every core pinned at 2.20 GHz, no boost or deep sleep), run with
`tools/lab_repeat.sh --perf` (Kepler staleness 5s) and fetched with
`tools/lab_fetch.py` (see `run.json`). Role **train** for clean-room models
(`tuning=clean-room`); default-tuning selections never pick it.

## What it shows (MAE against RAPL)

| | package | DRAM |
| --- | --- | --- |
| `coef-perf.json` (trained on default tuning) | 7.44 W, 20 % | 2.08 W, 29 % |
| clean-room fit, io-bound left out | 0.59 W | 0.18 W |
| clean-room fit, sqlite app left out | 0.51 W | 0.09 W |

Clean-room power is close to linear: idle package about 33 W (default: about
16 W) and DRAM a near-constant 6.9 W, since DRAM never enters self-refresh.

**Profile detection.** `node_perf_cpucycles_total` / `node_perf_ref_cpucycles_total`
over steps with at least 5 % CPU is about 0.81–0.84 here and 0.97–1.01 on every
default-tuning run (both machines). The mean over the last 5 minutes of such
steps, with clean-room below 0.88, is right for 99.9 % of steps across seven
runs; at idle the two overlap and stay undecided.
