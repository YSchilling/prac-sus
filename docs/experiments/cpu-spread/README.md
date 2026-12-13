# CPU utilization spread experiment — 2026-11-17

Adding spread improves overall held-out error, but regresses some workloads.
The candidate remains experimental; neither production coefficient file nor
the default training feature selection was changed.

## Feature

For each logical CPU, sum executed CPU seconds (`user`, `nice`, `system`,
`irq`, `softirq`) between the two samples of the current 10-second interval.
Divide by the interval length and cap each result at 1 for scrape jitter.
`cpu_spread` is the population standard deviation of these fractions.
It ranges from 0 to 0.5. Two CPUs both at 50% give 0; one at 100% and one
at 0% give 0.5, despite the same aggregate CPU usage.

No older windows, extra metrics, physical-core topology, workload labels or
ground-truth power enter inference. This measures distribution of execution
across logical CPUs, not sleep states or memory bandwidth. SMT siblings and
thread migration within an interval limit its physical interpretation.

## Evaluation

Source baseline: commit `45c6afb`. Fit ordinary least squares on all 1,008
usable intervals of `lab-1115` and `lab-1116-io`, node `sut-01`. Both models
use identical samples and the existing awake scale of 0.1:

- Baseline: package uses ratio + awake; DRAM uses awake.
- Candidate: add `cpu_spread` to each zone and refit all coefficients.

The refitted baseline reproduces the saved default-profile coefficients to
their stored rounding precision. All test snapshots are excluded from fitting;
the mixed workload and sut-02 are never used for training. These test data
have already been inspected in earlier experiments, so are not an untouched
final benchmark. No random timestamp split or feature tuning on test data.

Whole-snapshot MAE, watts (lower is better):

| Held-out snapshot | Samples | Package baseline | Package + spread | DRAM baseline | DRAM + spread |
| --- | ---: | ---: | ---: | ---: | ---: |
| lab-1116 / sut-01 | 226 | 5.221 | 4.651 | 3.180 | 2.639 |
| lab-1116-io2 / sut-01 | 98 | 2.196 | 2.256 | 0.906 | 0.931 |
| lab-1116-sut02 / sut-02 | 909 | 5.422 | 4.747 | 3.514 | 3.353 |

All expected intervals were present in both training and testing. Per-job
scores use timestamps between apply and complete, inclusive, from `runs.log`.
On sut-02, package MAE improves on memory-bound and mixed in both rounds,
but worsens on CPU-bound and I/O-bound. DRAM improves on CPU, memory and
mixed, but worsens on I/O. See [report.json](report.json) for every run's
MAE, RMSE, signed bias and energy error, plus the exact coefficients.

Spread provides some predictive information in these runs. This does not
establish a causal effect or solve memory traffic estimation: it could partly
identify how the benchmark schedules work. Keep the existing defaults until
the tradeoff is accepted and broader workload validation supports promotion.

## Reproduce

Serve the five snapshots on loopback ports 19095–19099 using `tools/prom.sh`.
Prefer serving disposable copies: Prometheus writes WAL and runtime files.
From the repository root, with those servers running:

```sh
.venv/bin/python experiments/evaluate_spread.py \
  --train snapshots/lab-1115,sut-01=http://127.0.0.1:19095 \
  --train snapshots/lab-1116-io,sut-01=http://127.0.0.1:19096 \
  --test snapshots/lab-1116,sut-01=http://127.0.0.1:19097 \
  --test snapshots/lab-1116-io2,sut-01=http://127.0.0.1:19098 \
  --test snapshots/lab-1116-sut02,sut-02=http://127.0.0.1:19099 \
  --out-dir docs/experiments/cpu-spread
```

The candidate can be used with the existing offline/online CLI by passing
`--coef docs/experiments/cpu-spread/coef-spread.json`. Default inference
continues to use `python/coef.json`.

Verification: nine unit tests passed. Real offline inference on sut-02 wrote
1,818 rows (909 intervals × two zones), accepted by `tools/score.py`; its
package/DRAM MAE agrees with the experiment. Evaluation used disposable
snapshot copies; all temporary servers and copies were removed afterwards.
