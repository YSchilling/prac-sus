# Workflow: from a lab run to a deployed power model

The path from raw counters to predictions, one command per stage. Lab details
(booking, workloads, what can go wrong) are in
[docs/lab-runbook.md](docs/lab-runbook.md); the model, its numbers and its
history are in [python/README.md](python/README.md).

```mermaid
flowchart LR
  subgraph lab["1. Record (in the lab)"]
    jobs["workloads/*.yaml"] --> repeat["tools/lab_repeat.sh<br/>Kepler fix, perf collector,<br/>jobs, Prometheus snapshot"]
    repeat --> run[("lab-runs/&lt;run&gt;<br/>on the gateway")]
  end
  subgraph data["2. Fetch and register"]
    fetch["tools/lab_fetch.py<br/>+ make_truth.py, lab_windows.py"]
    snap[("snapshots/&lt;name&gt;/<br/>tsdb, truth.csv, truth-rapl.csv")]
    index[("snapshots/index.csv<br/>train / test / locked")]
    labdata["python/labdata.py<br/>selects, serves via tools/prom.sh"]
    fetch --> snap
    fetch --> index
    snap --> labdata
    index --> labdata
  end
  subgraph model["3. Train"]
    train["python/train.py"]
    coefs[("coef-perf.json<br/>coef-perf-cleanroom.json")]
    auto[("coef-auto.json<br/>+ hardware.json")]
    train --> coefs --> auto
  end
  subgraph use["4. Evaluate · 5. Run"]
    pm["python/powermodel.py<br/>features, profile, predict"]
    evalr["tools/lab_eval.py<br/>+ score.py"]
    off[("predictions.csv<br/>(offline)")]
    on["/metrics DaemonSet<br/>(online, python/deploy)"]
    pm --> off
    pm --> on
  end
  run --> fetch
  labdata --> train
  labdata --> evalr
  auto --> pm
  pm --> evalr
```

`tools/lab_run.sh` (`make lab-run`) drives stages 1–2 from this machine;
the `Makefile` names every step. `experiments/` sits beside this path and
only reads from it.

## Short version: make

| Command | Does |
| --- | --- |
| `make setup` | create `.venv` (once per clone) |
| `make lab-run NAME=… ROLE=… JOBS="…"` | stages 1–2 in one go, see below |
| `make models` | stage 3: retrain all coefficient files and the hardware entry |
| `make eval` | stage 4: score `coef-auto.json` on all test data |
| `make serve` / `make predict` / `make score` | stage 5 offline, for `SNAPSHOT=<name> NODE=<node>` |
| `make test` | all unit tests |

`make help` lists them. The sections below show what each target runs.

### make lab-run

Books a SUT, runs the jobs, waits, cancels the booking and fetches the
snapshot into `snapshots/` (`tools/lab_run.sh`). Needs the VPN. It takes as
long as the jobs (see the runbook's table), so start it in tmux or with nohup.

```sh
make lab-run NAME=lab-1215-cpu ROLE=train JOBS="workloads/cpu-bound.yaml workloads/io-bound.yaml"
```

| Variable | Meaning | Default |
| --- | --- | --- |
| `NAME` | name of the new snapshot | required |
| `ROLE` | `train`, `test` or `locked` | required |
| `JOBS` | job files from `workloads/`, in quotes | required |
| `SUT` | `sut-01` or `sut-02` | `sut-02` |
| `TUNING` | `default` or `clean-room` | `default` |
| `HOURS` | length of the booking | `2` |
| `ROUNDS` | rounds of all jobs | `1` |
| `DEPLOY` | image tag: also build and deploy the model, e.g. `v5` | off |

## Where things are

| Folder | What |
| --- | --- |
| `python/` | the model: `powermodel.py` (runtime, online and offline), `train.py`, `labdata.py` (registry), coefficient files, Dockerfile, `deploy/` |
| `tools/` | lab and scoring: `lab_repeat.sh`, `lab_fetch.py` (with `make_truth.py`, `lab_windows.py`), `lab_eval.py`, `score.py`, `prom.sh` |
| `snapshots/` | recorded runs and `index.csv`, the registry of what is train, test or locked |
| `workloads/` | the Kubernetes Jobs we record |
| `experiments/` | one-off studies (feature search, cpu-spread, smoothing variants); not on the main path |
| `docs/` | lab runbook, experiment results |

## Setup

Once per clone (Python 3.11+; numpy and scikit-learn are only needed for training):

```sh
uv venv --python 3.13 .venv
uv pip install --python .venv numpy scikit-learn
```

Then, in every new shell, from the repository root:

```sh
source .venv/bin/activate
```

## 1. Record

Book a SUT, copy `workloads/` and `tools/` to the lab, and start the run on
the cp node ([runbook](docs/lab-runbook.md), steps 2–3):

```sh
nohup setsid bash prac-sus/tools/lab_repeat.sh --perf 1 prac-sus/workloads/cpu-bound.yaml ... >/dev/null 2>&1 </dev/null &
```

`--perf` turns on the cache-miss and cycle counters; `lab_repeat.sh` also sets
Kepler's staleness to 5 s so `truth.csv` matches RAPL.

## 2. Fetch and register

```sh
tools/lab_fetch.py lab-1213-cpu --run lab-runs/<UTC start>/ --role train
```

Builds `snapshots/lab-1213-cpu/` (Prometheus data, `truth.csv`,
`truth-rapl.csv`, phase windows) and adds rows to `snapshots/index.csv`. The
tuning profile is detected from the data. Give single rounds their own role
by editing `index.csv` (runbook, step 4).

## 3. Train

One file per tuning profile, then one file that picks between them at run time:

```sh
python python/train.py --select "node=sut-01,sut-02 tuning=default perf=yes role=train" \
    --perf --disk --truth rapl --awake-scale dram=0.009 --holdout job --out python/coef-perf.json
python python/train.py --select "node=sut-01,sut-02 tuning=clean-room perf=yes role=train" \
    --perf --disk --truth rapl --awake-scale dram=0.009 --holdout job --out python/coef-perf-cleanroom.json
python python/train.py --combine default=python/coef-perf.json \
    clean-room=python/coef-perf-cleanroom.json --out python/coef-auto.json \
    --register-hardware "Intel(R) Xeon(R) Silver 4114 CPU @ 2.20GHz" X11SPi-TF
```

`--register-hardware` points `python/hardware.json` at the new file for this
CPU and board (values from the snapshot's `hw.env`).

`--holdout job` prints the error with each workload left out once, the number
to watch for a workload the model has not seen.

## 4. Evaluate

```sh
python tools/lab_eval.py --coef python/coef-auto.json --select "node=sut-01,sut-02 role=test perf=yes" --truth rapl
```

MAE, MAPE and energy error per job and pooled, scored like the course's
scorer. Add `--locked` only at milestones: locked data is the final check.

## 5. Deploy or hand in

Online, as a DaemonSet in the lab (build on a cp node during a booking):

```sh
lab-docker start
docker build -t registry.lab:5010/prac-sus/powermodel:<tag> python && docker push registry.lab:5010/prac-sus/powermodel:<tag>
kubectl apply -k python/deploy/overlays/lab        # set newTag in the overlay first
```

Offline, for a snapshot: serve it as a local Prometheus (terminal 1, keep it
running), predict (terminal 2, writes the contract's `predictions.csv`), then
score it like the course's scorer:

```sh
tools/prom.sh $PWD/snapshots/<name>
python python/powermodel.py --mode offline --prometheus http://127.0.0.1:19090 \
    --node <node> --cpu-model "<CPU>" --machine-type <board> --range "$(cat snapshots/<name>/span.txt)"
python tools/score.py predictions.csv --truth snapshots/<name>/truth.csv
```

## Which coefficients run where

`powermodel.py` picks its coefficient file from `python/hardware.json` by the
contract flags `--cpu-model` and `--machine-type`
(`POWERMODEL_CPU_MODEL` / `POWERMODEL_MACHINE_TYPE`), and logs which one and
why. An explicit `--coef` wins. The same CPU on another board still matches.
Unknown hardware gets the fallback, `coef-portable-disk.json` (no hardware
counters needed), with a warning: it runs, but its coefficients are not
fitted for that machine.

## New hardware

The same five stages: record cpu, memory, io and sqlite on the new machine
(both tuning profiles if it will run under both), fetch with `--role train`,
train and combine with `--register-hardware "<CPU>" <board>`, then evaluate on
a second round. Coefficients and the profile threshold are specific to the
CPU, so nothing from the Xeon Silver 4114 carries over.

Outside the lab, in a kind cluster (done on a laptop, 15 Dec 2026): run
`tools/lab_repeat.sh --perf` locally, shrink the snapshot with
`tools/trim_run.sh <run> <run>-trim` if the cluster's Prometheus holds more
than the run, then `tools/lab_fetch.py <name> --local --run <run>-trim
--node <node> --cpu-model "<CPU>" --machine-type <board> --role train`.
Without Kepler the truth is `truth-rapl.csv` only; a CPU without a RAPL DRAM
domain trains package only.

## Before pushing

```sh
python -m unittest discover -s python
python -m unittest discover -s experiments
```
