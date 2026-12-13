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
For pod CPU, `timestamp(selector)` also returns the observation time of the
same raw counter sample at each evaluation point.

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
default `coef.json`; see the profile-specific fits below). Each can also be set as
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

To compare model variants before changing the model, `experiments/experiment.py`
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

## Pod attribution (2026-12-01)

cAdvisor samples the CPU counters for a pod's cgroup and its containers at
different times. A 10-second step can therefore see progress in one while
the other repeats its last reading. Our first two-source estimator took the mean of the
pod-cgroup delta and the sum of its named-container deltas when both are
available. With only one source it uses that source. This uses two consecutive
readings, works with both systemd and cgroupfs pod paths, and excludes unnamed
child sandbox cgroups from the aggregate. Each pod receives its CPU share of
the zone's active watts. The denominator is the greater of node busy time and
summed pod CPU time, leaving room for host processes while bounding the total.

We compared the rule with the previous container-only split (`968efef`),
keeping the node coefficients (`coef-perf.json`) fixed. Development used
the default-tuning perf training rounds for CPU, memory, I/O and SQLite.
We then ran both offline CLIs on the eight corresponding `role=test` job
windows in `lab-1117-sqlite`, `lab-1117-sut02-perf` and
`lab-1129-matrix-sut01`. Both covered 893 of 894 ten-second steps.
The scorer compares the union of predicted and reference pods at each step,
giving 5,350 pairs per zone.

| Per-pod result against Kepler | Previous | Updated |
|---|---:|---:|
| Package MAE | 0.731 W | 0.532 W |
| DRAM MAE | 0.113 W | 0.087 W |
| Package energy error | −26.7% | −16.8% |
| DRAM energy error | −29.2% | −20.8% |
| Steps exceeding active package watts (allowing CSV rounding) | 398 | 0 |

MAE decreased in each of the four workload families in both zones. The
signed energy error still varies by workload, e.g. SQLite package changed
from −0.09% to +6.93%. These results measure agreement with Kepler's own
attribution on repeat rounds. Independent physical measurements per pod
were unavailable.

### Source timestamps for pod CPU

On the CPU, memory, I/O and SQLite development rounds, advancing workload
container samples were a median 15.14 s apart (middle half 12.59–17.66 s).
Using their raw deltas as ten-second CPU usage makes a late update appear
as a burst, followed by a zero when the reading repeats. The active-power
budget can clip the burst. The next interval still gets a zero.

For each of the two readings already selected, `timestamp(selector)` gives
its source time. An advancing counter contributes
`delta_cpu_seconds × model_step_seconds / elapsed_source_seconds`. When only
one cgroup source has updated, we use that source. A fresh zero remains a
valid observation. Repeated readings in both sources give the pod zero
assigned watts. Counter resets, reversed clocks and gaps exceeding four
steps discard that source's estimate. Backends lacking source times use the
previous nominal-step delta. The calculation uses neither an extra historical
sample nor a fitted scale.

We selected this rule on 1,787 CPU, memory, I/O and SQLite steps. The
comparison below uses the three existing `role=test` image-app rounds on
both nodes (`coef-perf.json`, 122 steps), then the course stress and TeaStore
snapshots on both nodes (`coef.json`, 778 steps). These workloads had
previously informed node modelling and were held out of this pod-rule
choice. Both offline runs used the same coefficients, evaluation grid and
Kepler pod reference. Each cell shows the nominal-step then source-timed result.

| Evaluation | Package pod MAE | DRAM pod MAE | Package pod energy error | DRAM pod energy error |
|---|---:|---:|---:|---:|
| Image app (688 pod-step pairs per zone) | 0.1621 → 0.1430 W | 0.0317 → 0.0277 W | −11.77 → −3.88% | −22.72 → −15.88% |
| Course (13,065 pairs per zone) | 0.1925 → 0.1457 W | 0.0318 → 0.0282 W | −20.34 → −13.09% | −20.15 → −13.43% |

TeaStore on sut-02 was an exception for DRAM MAE (0.0237 → 0.0244 W).
The active-power contract limits how closely a split can match Kepler.
On the image-app steps where Kepler's sum exceeded the active budget,
the excess alone accounted for 9.2% of total reference package pod energy
and 16.7% of DRAM pod energy. Overestimates at other steps can offset this
in the signed total. In a local kind smoke test, twelve interleaved scrapes
per exporter all succeeded. The extra source-time query increased median
request time from 7.3 to 9.5 ms on that setup.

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

## Hardware selection (2026-12-13)

FR3: the contract flags `--cpu-model` and `--machine-type` pick the
coefficient file through `hardware.json`; before, they were only printed and
a run without `--coef` used the 3 Nov `coef.json`. `--coef` (or
`POWERMODEL_COEF`) still wins. The CPU model must match (case and spacing
ignored); the same CPU on another board still matches. Anything else gets
`fallback`, `coef-portable-disk.json`, which needs no hardware counters, with
a warning in the log, e.g.

    hardware: cpu_model='Intel(R) Xeon(R) Silver 4114 CPU @ 2.20GHz' machine_type='X11SPi-TF' -> coef-auto.json (matched CPU model and machine type)

`train.py --register-hardware "<CPU>" <board>` adds or updates the entry for
the file it writes. On `lab-1201-kepler10` the SUT's flags give coef-auto.json
(1.84 / 0.71 W package / DRAM against Kepler); an unknown CPU gets the
fallback (7.29 / 4.26 W), which is why new hardware needs its own fit.

## Sampling rates (2026-12-13)

The requirement is 1–60 s; the model is trained at 10 s and its inputs are
rates, so `--step` changes only the window they are averaged over.
`coef-perf.json` on the default test rounds, against RAPL energy averaged over
the same window (counter deltas / step, not the 10 s truth grid):

| step | package | DRAM | package energy | DRAM energy |
| --- | --- | --- | --- | --- |
| 10 s | 1.83 W | 0.80 W | −0.9 % | −2.4 % |
| 20 s | 1.89 W | 0.83 W | −0.4 % | −0.7 % |
| 30 s | 1.91 W | 0.85 W | −0.2 % | +0.3 % |
| 60 s | 2.13 W | 0.91 W | +0.9 % | +3.3 % |

No retraining is needed. The slight rise at 60 s comes from the curved awake
term: a long window often mixes idle and load, and awake(mean CPU) differs
from the mean of awake(CPU). Steps under 10 s cannot be checked in the lab,
whose Prometheus scrapes every 10 s. Scoring the 60 s predictions against the
10 s truth grid instead gives 4.60 W, which measures the mismatched windows,
not the model.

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
least 10 % CPU and picks clean-room below 0.90; through idle it keeps its last
choice, and before the first loaded step it uses default. That running
choice is the only state the model keeps; online it is built from the steps
the process sees, not from Prometheus history. `lab_eval.py` runs such a file
from the start of each snapshot, as it would run online.

The clean-room coefficients are fitted on both machines
(`lab-1201-cleanroom-perf` on sut-02 and `lab-1201-cleanroom-sut01` without
its image app); one set serves both, like default, since the model cannot
tell two identical SUTs apart.

| MAE against RAPL, package / DRAM | coef-perf.json | coef-auto.json |
| --- | --- | --- |
| default test rounds | 1.85 / 0.79 W | 1.85 / 0.79 W |
| clean-room cpu-bound round 2, sut-02 (`lab-1201-cleanroom-perf2`) | 7.63 / 1.77 W | 2.24 / 0.92 W |
| clean-room image app, sut-01 (`lab-1201-cleanroom-sut01`) | 6.30 / 1.01 W | 1.07 / 0.59 W |
| both clean-room test runs | 7.25 / 1.55 W | 1.90 / 0.83 W |

`coef-auto.json` never switched on default data. Simulated over all eleven
perf runs with the rule's state, it uses the right profile on 99.0 % of
steps; the only misses are the ~10 idle steps at the start of each clean-room
run, before the first load. The first setting (5 % CPU, 0.88) was right on
96.7 %: at 5–10 % CPU the cores barely boost, so default runs at light load
(the sqlite app, Hotel Reservation at ~7 % CPU) looked like clean-room, and
the sut-01 clean-room run crossed 0.88. The live DaemonSet on sut-01
(`lab-1201-cleanroom-sut01`) switched at its first loaded step. The 0.90
threshold is for this CPU (Xeon Silver 4114); other hardware needs it and the
coefficients refitted.

## Portable disk model (2026-12-01)

Use `--coef python/coef-portable-disk.json` for the lab's default CPU
tuning when per-core CPU and Linux block-device counters are available.
Both the exporter and offline CLI support this profile. It fits package
power using the CPU utilization curve, bytes read/written, busy time and
weighted I/O time. DRAM uses the awake curve, spread of per-core utilization
and the two disk-time counters. `disk_busy_sum` sums busy time over whole
devices and can exceed one. The supported disk names cover whole NVMe,
SCSI/SATA, virtio, Xen and MMC devices. Missing or reset disk intervals
have no prediction. Inference uses no hardware performance counters.

The coefficients are the November [input-search candidate](../docs/experiments/input-search/README.md),
trained on 1,008 ten-second intervals from lab-1115 and lab-1116-io.
Reproduce them from the saved training features, then compare the monitored
workloads in the standard evaluator:

```sh
.venv/bin/python experiments/finalize_experiment.py --export-coef python/coef-portable-disk.json
python3 tools/lab_eval.py --coef python/coef-default-profile.json python/coef-portable-disk.json \
  --select 'tuning=default perf=yes role=test job=cpu-bound,memory-bound,io-bound,sqlite-app,image-app' --truth kepler
```

Mean absolute node-power error (W) against Kepler, pooled over identical
ten-second intervals on the two default-tuning SUTs. Replace `perf=yes`
with `perf=no` to reproduce the first row.

| Recording conditions | Intervals | Baseline package / DRAM | Portable disk package / DRAM |
| --- | ---: | ---: | ---: |
| perf off, previously inspected development runs | 925 | 4.44 / 2.71 | 3.62 / 2.39 |
| perf on, further runs outside the November feature search | 1,015 | 7.05 / 2.99 | 6.51 / 2.55 |

The second cohort includes image processing and SQLite. Package error on
image processing rises from about 5.2 to 6.6 W. Memory traffic still
contributes to DRAM underestimation (pooled energy error −23.2% on the
perf-on cohort). On the perf-off cohort the package energy error is −2.74%
versus −2.72% for the baseline. The CPU profile and training machines matter
for the coefficients even when all inputs exist in a VM. These comparisons
use the registry's development and repeat rounds. The separate
[Hotel Reservation blind evaluation](../snapshots/lab-1201-hotel/README.md#blind-evaluation)
used the lab deployment's perf coefficients.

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

Two additional package fits used only the old default-tuning recordings.
Adding the per-core CPU utilization spread lowered RAPL MAE on 1,015
repeat intervals from 1.87 to 1.76 W, but the pooled I/O, SQLite and image
leave-one-workload-out MAE stayed at 1.73–1.74 W. Fitting the existing
package features with Huber loss (epsilon 1.35, no regularization) reached
1.83 W on the repeats. When memory-bound was omitted from training, its
error rose from 5.14 to 14.39 W on sut-01 and from 5.35 to 16.09 W on
sut-02. We retained the existing package coefficients. These checks used
only CPU, memory, I/O, SQLite and image jobs.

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
20 s cadence; against the RAPL labels it is worse (`experiments/experiment.py
--truth rapl`).

It needs `node_perf_cache_misses_total` (`tools/lab_repeat.sh --perf` turns
the collector on); without it offline mode stops with a message and online
mode answers 503. The collector itself raises idle power by about 2 W, so only
use this file where it runs.

## Utilization spread experiment (2026-11-17)

The subsequent [local input search](../docs/experiments/input-search/README.md)
combines CPU-curve features and disk activity for package power, and spread
plus disk activity for DRAM. It includes a separate offline runner and
candidate coefficients; the original defaults remain unchanged.

The optional `cpu_spread` feature and its held-out evaluation are documented in
[`docs/experiments/cpu-spread`](../docs/experiments/cpu-spread/README.md).
It uses the current interval's per-logical-CPU utilization, with no additional
history. Neither the default coefficients nor `ZONE_FEATURES` select it;
the experiment has its own coefficient file and evaluation command.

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
