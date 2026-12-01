# examples/python

A linear-regression power model in one Python file, `powermodel.py`. It uses
only the standard library. The model is `features()` and `predict()`, with
per-zone coefficients in `coef.json`; `train.py` fits them. Everything around
it reads counters from Prometheus and writes the shapes in `CONTRACT.md`.

Needs Python 3.11+. Training needs the repo's `.venv` (numpy, scikit-learn;
`uv venv --python 3.13 .venv && uv pip install --python .venv numpy scikit-learn`). Below, `$SNAP` is the absolute path of a snapshot in `snapshots/`,
and `sut-02` its node.

## The loop

**1. Look at the data.** From the repo root, serve the snapshot and leave it
running:

```sh
tools/prom.sh $SNAP        # web UI on http://127.0.0.1:19090
```

The data is in the past, so use the Graph tab with a time range inside the
snapshot (`span.txt` for a stripped one). The raw training snapshot also has
the measured power, `kepler_node_cpu_watts`, so you can see which signals
move with it.

**2. Change the model.** The model is deliberately small:

- Package watts = intercept + user weight × user fraction + kernel weight × kernel fraction.
- DRAM watts = intercept + CPU weight × total executed CPU fraction.

User time includes `user` and `nice`; kernel time includes `system`, `irq`,
and `softirq`. Fractions use counter deltas divided by logical CPUs × elapsed
step seconds. Idle, I/O wait and steal do not count as execution. Frequency
and a fixed 50% SMT hinge are not used, so inference works in a VM without
hardware frequency or physical-core topology signals.

`features()` rejects incomplete, non-finite and reset CPU windows. Small
scrape-timing overshoots are capped proportionally so fractions sum to at most
one. `ZONE_FEATURES` selects inputs per zone and is shared with training.
`predict()` applies `coef.json`, clips negative watts to zero, and splits the
active portion over pods using their CPU time.

To use another signal, fetch it in `fetch()` with a raw selector, filtered by
node:

```python
query_range(a.prometheus, f'node_vmstat_pgfault{{node="{a.node}"}}', start, end, a.step)
```

Then take its delta between `ts - step` and `ts` in `at()`, the way
`features()` does. Selectors are metric names with label matchers, no
`rate()` or `sum()`: the arithmetic lives in Python, as it would when
reading `/proc`. Add it to `features()` and `ZONE_FEATURES`, then retrain.

**3. Train.** Serve each training snapshot on its own port and fit, from the
repo root:

```sh
tools/prom.sh $PWD/snapshots/stress-1008 &
PORT=19091 tools/prom.sh $PWD/snapshots/teastore-1008 &
.venv/bin/python python/train.py \
    --snapshot snapshots/stress-1008=http://127.0.0.1:19090 \
    --snapshot snapshots/teastore-1008=http://127.0.0.1:19091
```

It prints the error on each snapshot when held out, the number that predicts
how the model does on an unseen workload, then fits on everything and writes
`coef.json`.

**4. Score.** With the snapshot served, from `python/`:

```sh
set -a; . $SNAP/hw.env; set +a     # POWERMODEL_CPU_MODEL, POWERMODEL_MACHINE_TYPE
python3 powermodel.py --mode offline --node sut-02 --range "$(cat $SNAP/span.txt)"
python3 ../tools/score.py predictions.csv --truth "$SNAP/truth.csv"
```

The score shows MAE, RMSE, MAPE and energy error per zone. Scoring a snapshot
the model was trained on flatters it; trust the held-out numbers from step 3.

Prometheus writes a `lock` and new WAL segments into a snapshot while serving
it; delete those untracked files afterwards rather than committing them.

**5. Predict the held-out snapshot.** It has no truth, so run only the
`python3` line and hand in `predictions.csv`. Set `GROUP` at the top of the
file to your group's tag first.

**6. Deploy.** Without `--mode offline` the script serves
`powermodel_node_watts` and `powermodel_pod_watts` on `:9270`.

```sh
docker build -t powermodel-python:dev python      # from the repo root
```

On a [power-kind](../../power-kind) cluster:

```sh
kind load docker-image powermodel-python:dev --name power-kind
kubectl --context kind-power-kind apply -k python/deploy/overlays/kind
curl -sG http://localhost:30090/api/v1/query --data-urlencode 'query=powermodel_node_watts'
```

kind proves that the deployment works, nothing more: its power is synthetic.
On bare metal, set the two hardware values in
`deploy/overlays/bare-metal/kustomization.yaml`, label the nodes to model
`role=sut`, and apply that overlay instead.

## Flags

The flags from `CONTRACT.md`, plus `--listen` (online, default `:9270`),
`--out` (offline, default `predictions.csv`) and `--coef` (coefficient file,
default `coef.json`; `coef-default-profile.json` and `coef-perf.json` are the other two). Each can also be set as
`POWERMODEL_<FLAG>`.

## Verification

```sh
python3 -m unittest discover -s python -v
```

Training reports leave-one-snapshot-out MAE before fitting the final
coefficients on both snapshots and both nodes (`sut-01,sut-02` by default).
Hardware flags are metadata; they do not calibrate coefficients to a different
CPU. Successful VM inference verifies availability and output, not physical
power accuracy: the VM's synthetic power is not a validation target.

## From a lab run to numbers

[`snapshots/index.csv`](../snapshots/index.csv) lists every snapshot with its
node, tuning profile, whether it has cache-miss counters (`perf`) and its
role: `train`, `test`, `locked` (a test set looked at only at milestones) or
`course`. A row with job `*` covers the whole snapshot; a row for one job
overrides it, so the mixed jobs are `locked` while the rest of their run is
training or test data. [`labdata.py`](labdata.py) reads it and serves
snapshots on free ports.

```sh
# on the lab: run the workloads (see tools/lab_repeat.sh)
ssh cp-01 'nohup setsid prac-sus/lab_repeat.sh --perf 2 prac-sus/workloads/{cpu-bound,memory-bound,io-bound,mixed}.yaml >/dev/null 2>&1 </dev/null &'

# here: download and build snapshots/<name>/, detect node, tuning and perf,
# and add its index.csv rows (mixed is always added as locked)
tools/lab_fetch.py lab-1118-perf --role train

# fit on a selection; --holdout job leaves out one workload at a time
.venv/bin/python python/train.py --select "tuning=default perf=yes role=train" --perf --holdout job \
    --out python/coef-perf.json

# score coefficient files on the test data (default role=test); --locked adds
# the locked jobs, --phases a row per phase, --csv writes the table to a file
python3 tools/lab_eval.py --coef python/coef-default-profile.json python/coef-perf.json
```

To compare model variants before changing the model, `tools/experiment.py`
(run with `.venv/bin/python`) fits each variant in `VARIANTS` the same way and
reports, in this order: the error on a workload new to the model (io-bound
and the sqlite app left out of training, pooled; the number that decides),
the test rounds (a check), and extrapolation (cpu-bound or memory-bound left
out; not a criterion). Tuned settings are chosen without the held-out
workload. A new variant is a feature function of a few lines.

`train.py`, `lab_eval.py` and `experiment.py` take `--truth kepler` (default,
`truth.csv`) or `--truth rapl` (`truth-rapl.csv`, see below).

`lab_eval.py` predicts with `powermodel.at()` and scores with
`tools/score.py`'s `metrics()`, so its numbers are the ones the hand-in path
gives. `lab_fetch.py` reads the tuning profile from the data (clean-room pins
every core at one frequency), since Slurm forgets it once a booking ends, and
writes what it found to the snapshot's `run.json`.

## Default-profile model (2026-11-16)

`coef-default-profile.json` is fitted on our own lab runs with the default CPU
tuning on sut-01, and selected with `--coef python/coef-default-profile.json`
or `POWERMODEL_COEF`. `features()` adds `awake`, a curve that rises fast and
then flattens, because power jumps as soon as anything runs (deep sleep and
DRAM self-refresh end) and then levels off:

```text
r     = executed CPU seconds / (CPUs x step)            (= ratio)
awake = 1 - exp(-r / 0.1)                               (AWAKE_SCALE)
package = max(0, 11.028829 + 25.251207 * r + 34.283384 * awake)
dram    = max(0,  0.310309 +  8.952979 * awake)
```

A coefficient file only fits the `AWAKE_SCALE` it was trained with; retrain
after changing it.

| split | snapshots |
| --- | --- |
| train | [`lab-1115`](../snapshots/lab-1115/README.md) (cpu + memory, 4 rounds), [`lab-1116-io`](../snapshots/lab-1116-io/README.md) (io run 1) |
| test | [`lab-1116`](../snapshots/lab-1116/README.md) (cpu + memory), [`lab-1116-io2`](../snapshots/lab-1116-io2/) (io run 2), [`lab-1116-sut02`](../snapshots/lab-1116-sut02/README.md) (sut-02, all four workloads incl. mixed) |

Node power MAE on the test runs, `tools/score.py`:

| test run | `coef.json` package / DRAM | `coef-default-profile.json` package / DRAM |
| --- | --- | --- |
| lab-1116 | 11.03 / 3.67 | **5.22 / 3.18** |
| lab-1116-io2 | 4.42 / 1.55 | **2.20 / 0.91** |

The features were chosen by leaving one workload out (train on two of
cpu/memory/io-bound, test on the third; see `lab-1116-io`): scale 0.1 beat
0.05 and 0.2, a user/kernel split made every held-out workload worse, and
DRAM's ratio term only fit the training data. Held-out workloads stay hard:
about 9 W package / 5 W DRAM on memory-bound (memory traffic is invisible to
CPU time), and above 20 W when cpu-bound is missing from training (the other
workloads never exceed 41 % CPU, so the fit extrapolates).

On sut-02, which it never trained on
([`lab-1116-sut02`](../snapshots/lab-1116-sut02/README.md)), it does about as
well as on sut-01 (round 2: cpu 3.3 / 1.8 W, memory 6.8 / 4.7 W, io 2.3 /
1.4 W), and on the unseen mixed workload it scores 8.5–8.8 W package /
5.9–6.0 W DRAM (`coef.json`: 15.6–15.8 / 7.7 W). Its misses are the phases
with memory streaming. A refit that adds sut-02 gained at most 0.4 W, so
one model serves both nodes in the default profile.

Keep `coef.json` for the course snapshots: they look like a different CPU
configuration (sut-02 idles at 33 W and never sleeps, like the lab's
clean-room profile), and there the default-profile fit is worse.

## Tuning profiles: coef-auto.json (2026-12-01)

The lab's two CPU tunings behave like different machines. Default lets cores
boost to 3.0 GHz and sleep deeply (package ~16 W idle); clean-room pins them at
2.2 GHz with no deep sleep (package ~33 W idle, DRAM a constant ~6.9 W). The
default-trained `coef-perf.json` misses clean-room by 7.4 W package / 2.1 W
DRAM, so `coef-auto.json` holds both and picks one at run time:

    .venv/bin/python python/train.py --select "tuning=clean-room perf=yes role=train" \
        --perf --disk --truth rapl --awake-scale dram=0.009 --out python/coef-perf-cleanroom.json
    .venv/bin/python python/train.py --combine default=python/coef-perf.json \
        clean-room=python/coef-perf-cleanroom.json --out python/coef-auto.json

The tuning is not visible in a VM, but the perf collector's
`node_perf_cpucycles_total` / `node_perf_ref_cpucycles_total` is: under load
it is ~0.82 in clean-room (pinned clock) and ~1.0 in default (boost).
`powermodel.Profile` averages it over the last 5 minutes of steps with at
least 5 % CPU and picks clean-room below 0.88; through idle it keeps its last
choice, and before the first loaded step it uses default. That running
choice is the only state the model keeps; online it is built from the steps
the process sees, not from Prometheus history. `lab_eval.py` runs such a file
from the start of each snapshot, as it would run online.

| MAE against RAPL, package / DRAM | coef-perf.json | coef-perf-cleanroom.json | coef-auto.json |
| --- | --- | --- | --- |
| default test rounds | 1.85 / 0.79 W | 7.66 / 1.98 W | 1.85 / 0.79 W |
| clean-room cpu-bound round 2 (`lab-1201-cleanroom-perf2`) | 7.63 / 1.77 W | 0.98 / 0.05 W | 2.16 / 0.42 W |

`coef-auto.json` never switched on default data, and on the clean-room run it
loses only the 90 s of idle before the first load, when it still uses
default. The rule picks the right profile for 99.9 % of decided steps over
eight runs on both machines. The clean-room coefficients come from one run on
sut-02, and the 0.88 threshold is for this CPU (Xeon Silver 4114); other
hardware needs both refitted.

## Cache-miss + disk model (2026-12-01)

`coef-perf.json` now also uses the disk (`train.py --disk`): `disk_busy` is
the share of the step a disk was busy (`node_disk_io_time_seconds_total`, the
io time in `/proc/diskstats`, summed over disks without `dm-*`, capped at 1).
A VM sees it for its own virtual disk.

```text
awake(s)  = 1 - exp(-r / s)
disk_idle = disk_busy * (1 - awake(0.1))
package   = max(0, 17.74 + 24.33 * r + 26.56 * awake(0.1)   + 1.34 * miss_gbps + 9.90 * disk_idle)
dram      = max(0, -0.42 +              6.11 * awake(0.009) + 1.49 * miss_gbps + 1.73 * disk_busy)
```

Why: the 29 Nov model predicted every idle phase 1-4.6 W too high and the
sqlite app's light load too low, at the same 1 % CPU. Disk I/O wakes the
cores and uncore for interrupts and transfers, which costs package power
mainly when the CPU would otherwise sleep, hence `disk_idle`; every transfer
also passes through DRAM, hence plain `disk_busy`. Context switches,
interrupts, bytes written and I/O pressure helped far less. Plain `disk_busy`
for package made mixed worse (disk and CPU busy together), the `1 - awake`
factor fixes that.

    .venv/bin/python python/train.py --select "tuning=default perf=yes role=train" \
        --perf --disk --truth rapl --awake-scale dram=0.009 --holdout job

Same training data as the 29 Nov model. MAE package / DRAM against RAPL
(`tools/lab_eval.py --truth rapl`):

| | 29 Nov model | this model |
| --- | --- | --- |
| test rounds (incl. lab-1129-matrix-sut01, lab-1201-kepler10) | 2.48 / 0.91 W | 1.86 / 0.80 W |
| idle phases in the test rounds, package | 2.36 W | 1.09 W |
| each workload left out once, mean, package / DRAM | 2.89 / 0.94 W | 2.22 / 0.80 W |
| former blind test (image app, mixed; already seen) | 2.28 / 0.86 W | 2.02 / 0.93 W |

Later on 1 Dec the image app joined the training data (`lab-1129-image-app`
and round 1 of `lab-1129-matrix-sut02`; its other three runs are test data),
since DeathStarBench becomes the new blind test. `coef-perf.json` is retrained
with the same command; on the test rounds it scores the same (1.85 / 0.79 W
before and after, image app 1.6-1.8 W package), so the numbers above still hold.

The former blind data was scored once with the 29 Nov model (1 Dec) and is no
longer blind; the change was chosen on the test rounds and on leaving each
workload out. DRAM on the image app is slightly worse (its writes stay in the
page cache). In a VM, `disk_busy` reflects the virtual disk.

## Cache-miss model (2026-11-29)

Superseded by the disk model above; kept for the history.

`coef-perf.json` adds `miss_gbps`, last-level cache misses x 64 bytes per
second from node-exporter's perf collector, as a stand-in for memory traffic,
and gives DRAM its own awake scale:

```text
awake(s)  = 1 - exp(-r / s)
package   = max(0, 19.87 + 23.61 * r + 24.93 * awake(0.1)   + 1.31 * miss_gbps)
dram      = max(0, -0.34 +              6.41 * awake(0.009) + 1.44 * miss_gbps)
```

With scale 0.009, DRAM's awake term is close to an on/off switch: DRAM leaves
self-refresh as soon as anything runs. Package keeps the gradual 0.1. A zone's
`awake_scale` in a coefficient file overrides `AWAKE_SCALE` for that zone in
`powermodel.predict()`; files without one use 0.1.

Labels come from node-exporter's RAPL counters (`truth-rapl.csv`), not Kepler:
our lab's Kepler updates its watts only every 20 s, while the course
snapshots' Kepler and the RAPL counters change every 10 s. Kepler is RAPL
averaged (the mean difference is 0.00 W), so this only fixes the timing.
node-exporter reads RAPL only as root, so `truth-rapl.csv` exists for runs
with `--perf`; `tools/lab_fetch.py` writes it for those.

Reproduce it with

    .venv/bin/python python/train.py --select "tuning=default perf=yes role=train" \
        --perf --truth rapl --awake-scale dram=0.009

on the cpu/memory/io jobs of [`lab-1117-perf`](../snapshots/lab-1117-perf/README.md)
and sqlite round 1 (sut-01), and round 1 of
[`lab-1117-sut02-perf`](../snapshots/lab-1117-sut02-perf/README.md) (sut-02).
MAE package / DRAM against the RAPL truth (`tools/lab_eval.py --truth rapl`):

| | previous coef-perf.json (Kepler labels, scale 0.1) | this model |
| --- | --- | --- |
| test rounds | 2.80 / 1.28 W | 2.47 / 0.99 W |
| test rounds, scored against Kepler | 3.49 / 1.32 W | 3.34 / 1.21 W |
| mixed (locked) | 2.72 / 1.18 W | 2.35 / 0.94 W |

Training on RAPL labels improved package, and the awake scale 0.009 improved
DRAM. Giving package the same 0.009 made it worse on the test rounds and on
mixed (4.03 W), so package keeps 0.1. Averaging inputs over 2-3 steps had
looked better against Kepler labels, but only because it imitated Kepler's
20 s cadence; against the RAPL labels it is worse (`tools/experiment.py
--truth rapl`).

It needs `node_perf_cache_misses_total` (`tools/lab_repeat.sh --perf` turns
the collector on); without it offline mode stops with a message and online
mode answers 503. The collector itself raises idle power by about 2 W, so only
use this file where it runs.

## Current trained baseline (2026-11-03)

`coef.json` was fitted with ordinary least squares on 778 ten-second samples:
267 stress samples and 122 TeaStore samples per node, for `sut-01` and `sut-02`.
The fitted equations (fractions are 0–1, output is watts) are:

```text
package = max(0, 22.842057 + 45.812934 * user_ratio + 73.699268 * kernel_ratio)
dram    = max(0,  4.053056 +  4.140415 * ratio)
ratio   = user_ratio + kernel_ratio
```

Leave-one-workload-out MAE in watts, training on both nodes of the other
snapshot (these are validation fits, not scores of the final combined fit):

| Held-out snapshot | Node | Package MAE | DRAM MAE |
|---|---|---:|---:|
| stress-1008 | sut-01 | 7.978 | 2.471 |
| stress-1008 | sut-02 | 6.238 | 2.236 |
| teastore-1008 | sut-01 | 3.804 | 1.593 |
| teastore-1008 | sut-02 | 11.853 | 3.210 |

These pooled-node results are not directly comparable to the earlier
feature screening on `sut-02` alone. The two nodes have different power
baselines despite matching board descriptions; this small shared model does
not account for that difference. It is a portable-input baseline, not a
calibration for arbitrary hardware. Separate hardware calibration and more
workloads would be needed to improve generalization.

Verification produced all 1,556 expected offline rows across both nodes and
snapshots, accepted by `tools/score.py`. A local exporter reading the live
`power-kind-worker` metrics returned HTTP 200 with package, DRAM and pod
predictions without frequency samples. No cluster deployment was changed.
