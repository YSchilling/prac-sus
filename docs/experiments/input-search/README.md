# Local input/feature search — 2026-11-17

A combined candidate improves package and DRAM MAE on every evaluated workload
in both sut-02 rounds, and on the held-out sut-01 runs. All work is local and
uncommitted. Existing default coefficients and deployment are unchanged.

## Selected candidate

- Package: existing ratio + saturation curve, three piecewise-linear CPU
  terms (`max(ratio - knot, 0)` at 0.25, 0.5 and 0.75), physical-disk read/write
  bytes per second, busy time and weighted I/O time per second. Standardized
  ridge regression with alpha 10; coefficients exported in original units.
- DRAM: existing saturation curve + per-logical-CPU utilization spread + disk
  busy time and weighted I/O time per second. Ordinary least squares.

The disk counters describe I/O-related CPU/memory activity; ground truth does
not include disk power. Count whole physical devices only (nvme0n1, nvme1n1,
 sda in these snapshots), excluding partitions, loop and device-mapper layers.
Device selection is appropriate to these lab snapshots; different storage
layouts need a topology review. `disk_queue` is the interval rate of weighted
I/O time, not an instantaneous queue-length reading.

Inference uses the same two raw counter readings per 10-second interval as
before, plus four raw disk metrics. No longer history, workload identity,
phase label, power metric or frequency is used. Missing/reset counters reject
an interval instead of silently becoming zero activity. The CPU curve is an
empirical fit; it does not measure sleep states or memory bandwidth.

## Search and split discipline

Training remained fixed: lab-1115 and lab-1116-io, sut-01, all 1,008 intervals.
No sut-02 or mixed samples were used in coefficient fitting. The initial
screen compared 26 feature specifications, expanded to 62 combinations and
then 68 with ablations. Each non-baseline specification used OLS or standardized
ridge alpha 1, 10 or 100; 269 configurations per zone in the final sweep.
Earlier sweeps are retained, not additional independent experiments.

Within training, four validation folds hold out whole CPU/memory rounds and
one contiguous quarter of the sole I/O run. This is a block validation, not a
random timestamp split; I/O quarters can cover different operations. The
sut-01 repeats were used as development validation. Ranking combined equal
workload MAE ratios, a penalty for the worst regression, and training-fold
MAE. See search_inputs.py for the exact fixed formula.

sut-02 initially checked the candidate, then informed rejection of the more
complex DRAM curve in favor of spread + disk time. **All reported test data
are therefore development benchmarks, not an untouched final test.** A new
recording is needed for an unbiased final assessment. The mixed workload stays
out of coefficient fitting, but its evaluation has been inspected.

## What the iterations showed

1. Disk bytes alone helped I/O package predictions but did little for the
   other workloads. Per-core spread helped memory but needed I/O inputs.
2. Node/container memory footprint, faults, pressure and scheduler counters
   did not produce a convincing general winner. Frequency was screened as a
   hardware-dependent diagnostic and is not required by the candidate.
3. A more flexible CPU curve with disk activity improved package predictions
   across the four workloads. The same complex curve for DRAM worsened mixed
   and pure-CPU results on sut-02, so it was rejected for that zone.
4. Spread plus disk time gave the simpler DRAM improvement across workloads.
   Removing individual disk inputs from the package candidate did not clearly
   improve the overall validation tradeoff.

The full search tables include rejected models and all training-fold scores:
[screening](screening.json), [combinations](combinations-results.json),
[ablations](ablation-results.json). The initial cross-node check of the rejected
DRAM curve is in [cross-node.json](cross-node.json) and its original selection
is in [selection.json](selection.json). The final choice is explicit in
[final-results.json](final-results.json) and `experiments/finalize_experiment.py`.

## Results and limits

See the tables below. Whole-snapshot MAE and RMSE improve in all three
snapshots. On sut-02, each of the eight individual job runs improves in both
zones. The pure-CPU DRAM gain is small; it should not be overinterpreted.
Gains persist when excluding intervals that cross phase-window boundaries.

There are remaining limitations:

- Package I/O training-block MAE worsens from 2.170 to 2.943 W despite better
  repeated-run I/O results. The sole training I/O run does not establish
  generalization to new I/O patterns.
- Memory-heavy workloads remain difficult. sut-02 DRAM energy is still
  underestimated by 26.2%, versus 28.9% for the baseline.
- Package energy error on the sut-01 I/O repeat increases from +0.19% to
  +0.66%, although pointwise MAE and RMSE improve.
- A few sut-02 disk-time samples exceed the training range (five busy-time,
  four weighted-time samples). Exact ranges are included in final-results.json.
- This models the default CPU-tuning profile. It is not a replacement for the
  course-snapshot coefficients or a calibrated model for arbitrary hardware.

## Additional portable signals, 1 December

The follow-up compared two extra inputs against the portable-disk feature set:
the fraction of CPU capacity spent in kernel/IRQ execution, or
`node_memory_Active_anon_bytes / 1e9 × executed CPU fraction`. Each
candidate added its one feature to both zones. Kepler supplied the labels.
The registered default-tuning CPU, memory, I/O, SQLite and image-app jobs
provided 3,861 usable ten-second intervals from 13 snapshots on both SUTs.
Rows came from completed job windows with role `train` or `test`, starting
after the first sample in each snapshot.

Each of five outer folds held out a whole workload across all its nodes and
rounds. For each of the four remaining workloads in turn, the inner fold
trained on the other three. All models used standardized ridge (alpha 10)
for package and OLS for DRAM. Each inner fold scored the three variants by
the mean of their package and DRAM MAE ratios to the refitted portable
baseline. Taking the mean over the four folds selected a variant, which
was refitted on all four workloads. The baseline was also refitted on all
four. Thus the results below measure transfer to an unseen workload under
each procedure. The shipped coefficients have a different training set.

The decision rule called for at least 5% lower mean workload DRAM MAE,
a smaller mean absolute workload DRAM energy error, at most 2% higher
package MAE, and at most 10% regression on image-app package or either
recording condition.

| Held-out score | Refitted portable baseline | Inner-fold selection |
| --- | ---: | ---: |
| Package MAE, mean across workloads | 11.78 W | 11.77 W |
| DRAM MAE, mean across workloads | 3.17 W | 3.75 W |
| Absolute DRAM energy error, mean across workloads | 45.8% | 58.1% |
| Image-app package MAE | 4.42 W | 4.42 W |
| DRAM MAE, pooled intervals with perf off | 4.78 W | 5.31 W |
| DRAM MAE, pooled intervals with perf on | 3.07 W | 3.64 W |

The largest regression came from holding out I/O. Inner folds selected
the memory input, and I/O DRAM MAE rose from 3.96 to 6.82 W. When memory
streaming itself was held out, inner folds selected the original features
and the DRAM energy error remained −44.4%. Both signals missed the
predeclared DRAM requirements, so the existing portable model stays in use.

## Reproduce

From the repository root (cached Prometheus binary required for extraction):

```sh
.venv/bin/python experiments/extract_experiments.py \
  --out docs/experiments/input-search/features.json
.venv/bin/python experiments/search_inputs.py \
  --data docs/experiments/input-search/features.json \
  --extra docs/experiments/input-search/ablations.json \
  --out docs/experiments/input-search/ablation-results.json
.venv/bin/python experiments/finalize_experiment.py
```

Extraction serves disposable copies sequentially on 127.0.0.1:19876 and removes
its processes and scratch directories. The derived cache stores evaluation
labels separately from the feature dictionary. Search never fits on test rows.

To run the final candidate directly on a served snapshot (plain Python, no
training libraries needed):

```sh
python3 experiments/predict_experiment.py \
  --prometheus http://127.0.0.1:19090 --node sut-02 \
  --range "$(cat snapshots/lab-1116-sut02/span.txt)" \
  --coef docs/experiments/input-search/coef-candidate.json \
  --out "$HOME/tmp/candidate-predictions.csv"
python3 tools/score.py "$HOME/tmp/candidate-predictions.csv" \
  --truth snapshots/lab-1116-sut02/truth.csv
```

Verification: 12 unit tests; real raw-counter offline inference on all three
validation snapshots (2,466 rows total); scorer acceptance; every prediction
matches the cached experiment within 1e-8 W. See verification.json and the
score-*.txt outputs. Scratch copies and servers were removed after use.

## Whole-snapshot MAE (watts)

| Snapshot | Package baseline → candidate | DRAM baseline → candidate |
| --- | ---: | ---: |
| lab-1116 | 5.221 → 4.402 | 3.180 → 2.608 |
| lab-1116-io2 | 2.196 → 1.807 | 0.906 → 0.748 |
| lab-1116-sut02 | 5.422 → 4.531 | 3.514 → 3.239 |

## sut-02 workload MAE (both rounds, watts)

| Workload | Package baseline → candidate | DRAM baseline → candidate |
| --- | ---: | ---: |
| cpu-bound | 3.406 → 2.752 | 1.814 → 1.780 |
| io-bound | 2.353 → 1.983 | 1.373 → 1.067 |
| memory-bound | 7.036 → 5.574 | 4.781 → 4.415 |
| mixed | 8.732 → 7.745 | 5.999 → 5.586 |
