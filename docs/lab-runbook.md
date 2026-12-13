# Lab runbook: from a booking to training data

How we record a workload in the ISE lab and turn it into a snapshot the model
can train or be tested on. Every step after the booking is scripted; this page
puts them in order. Cluster basics are in [SustainabilityLab.pdf](SustainabilityLab.pdf).

## Workloads

| Job file | Workload | Length per round |
| --- | --- | ---: |
| `workloads/cpu-bound.yaml` | stress-ng CPU load levels | 17 min |
| `workloads/memory-bound.yaml` | memory bandwidth levels | 19 min |
| `workloads/io-bound.yaml` | fio disk patterns | 15 min |
| `workloads/mixed.yaml` | CPU, memory and disk together (always held back) | 21 min |
| `workloads/sqlite-app.yaml` | SQLite shop application | 23 min |
| `workloads/image-app.yaml` | gallery image processing | 7 min |
| `workloads/hotel-reservation.yaml` | multi-tier web app (DeathStarBench), app deployed per round | 15 min + 2–4 min deploy |

`tools/lab_repeat.sh` adds 60 s between Jobs and about 1 minute at the start
with `--perf`. A booking lasts at most 4 hours, and the cluster, including
its Prometheus, is wiped when it ends. The snapshot is taken after the last
round, so plan the rounds to finish with at least 15 minutes to spare.

## 1. Once per image change: push images

The SUTs pull from the lab registry `registry.lab:5010`. Each application
workload has build and push steps in its README; Hotel Reservation has
`bash workloads/hotel-reservation/images.sh --push`. Run them from a lab host
with Docker (for example the cp node during a booking). After any change,
push under a new tag and update `image:` in the Job file: nodes cache tags.

## 2. Book and copy

```sh
ssh lab lab-book --addon observability 1 now 4      # one bare-metal SUT, 4 hours, default tuning
ssh lab lab-status                                  # which cp node, and when it starts
scp -r workloads tools lab:prac-sus/                # the ZFS home is shared with the cp node
```

Book one SUT per run: all Jobs select `role=sut`. Add `--tuning clean-room`
only on purpose; `tools/lab_fetch.py` detects the profile from the data.

## 3. Run

On the cp node (`ssh cp-01` or `ssh cp-02`), detached so it survives a
dropped connection:

```sh
nohup setsid bash prac-sus/tools/lab_repeat.sh --perf 2 \
    prac-sus/workloads/cpu-bound.yaml prac-sus/workloads/hotel-reservation.yaml \
    >/dev/null 2>&1 </dev/null &
tail -f ~/lab-runs/*/runs.log
```

`--perf` turns on the cache-miss counters the current model needs; always use
it. Everything lands in `~/lab-runs/<UTC start>/`: `runs.log` (Job start and
end times), one log per Job and round, and `prometheus.tar.gz`. The run is
complete when `runs.log` ends with `captured in-cluster Prometheus snapshot`
and `done`.

## 4. Fetch and register

Back in the repository:

```sh
tools/lab_fetch.py lab-1203-hotel --run lab-runs/20261203-0900/ --role locked   # first full Hotel run
tools/lab_fetch.py lab-1203-cpu --run lab-runs/20261203-1100/ --role train
```

This builds `snapshots/<name>/` (Prometheus data, `truth.csv`,
`truth-rapl.csv`, phase windows, `run.json`) and appends rows to
`snapshots/index.csv`. Roles:

- `train`: used to fit coefficients.
- `test`: repeat rounds, to check nothing got worse.
- `locked`: held back for the final check, opened only at milestones.
  `mixed` is always added as locked. For a new workload, lock its first full
  recording on at least one node before training on any of it.

Edit `index.csv` by hand to give single rounds their own role, for example
`lab-1117-sqlite,sut-01,sqlite-app/r2,...,test`.

## 5. Train and evaluate

See [python/README.md](../python/README.md#from-a-lab-run-to-numbers):
`python/train.py` fits on a registry selection, `tools/lab_eval.py` scores
coefficient files on the test and locked data, and `experiments/experiment.py`
compares model variants.

## When something goes wrong

| Symptom | Check |
| --- | --- |
| Pod in `ErrImagePull` | `kubectl describe pod -l app=<job>`: wrong tag, or the image was never pushed |
| Job `FAILED or timed out` in `runs.log` | `r<N>-<job>.log` in the run directory |
| `app-ready FAILED` (Hotel Reservation) | `r<N>-<job>-app.log`, then `kubectl -n hotel-res describe pod <pod>` |
| `Prometheus snapshot FAILED` | The booking ended first; the run has no data and has to be repeated |
| `perf collector FAILED` | `kubectl -n monitoring get pods`; without counters the run is still usable for models without cache misses |
