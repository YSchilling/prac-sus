# Hotel Reservation workload

A multi-tier web application under a stepped request rate: the Hotel
Reservation app from [DeathStarBench](https://github.com/delimitrou/DeathStarBench)
(pinned to commit `6ecb097`). Our other workloads are single programs; this
one has the structure of a real web service: a frontend, nine backend
services calling each other over gRPC, MongoDB databases with memcached in
front, service discovery and tracing.

| Tier | Pods | What it does |
| --- | --- | --- |
| Frontend | `frontend` | HTTP API: hotel search, recommendations, login, reservations |
| Services | `search`, `geo`, `rate`, `profile`, `recommendation`, `user`, `reservation`, `review`, `attractions` | Go gRPC services, found through consul |
| Caches | `memcached-{profile,rate,review,reserve}` | In front of the databases |
| Databases | `mongodb-{geo,profile,rate,recommendation,reservation,user,review,attractions}` | Seeded by the services at start-up |
| Infrastructure | `consul`, `jaeger` | Service discovery; tracing of 1% of requests |

All 24 pods run on the measured SUT. The load generator, wrk2, runs as a Job
on the control-plane node, so its own CPU use is not in the measurement, as
with real users on the network.

## Files

| File | Purpose |
| --- | --- |
| [`app.yaml`](app.yaml) | The app, namespace `hotel-res`. Generated once from upstream `docker-compose.yml`; edit it directly. |
| [`../hotel-reservation.yaml`](../hotel-reservation.yaml) | The load Job. Its `prac-sus/app` annotation makes `tools/lab_repeat.sh` deploy `app.yaml` before each round and delete it after, so every round starts with fresh databases. |
| [`Dockerfile`](Dockerfile) | The ten service binaries, built from the pinned upstream source. Upstream's published image is only tagged `latest` and lacks the review and attractions services that its current frontend needs. |
| [`loadgen/`](loadgen/) | wrk2 from the same commit, the phase runner `run.sh` and the request mix `mixed-workload.lua`. |
| [`images.sh`](images.sh) | Builds both images and copies mongo, memcached, consul and jaeger into the lab registry at pinned versions. |

Changes from upstream's Kubernetes setup: pods pinned to `role=sut`, images
from the lab registry at fixed versions, databases on disk-backed `emptyDir`
instead of `hostPath` volumes, MongoDB's cache capped at 256 MiB per
instance, and CPU requests without CPU limits, so the app can use the whole
machine instead of being throttled at one core per service.

## Phases

`run.sh full` (default). wrk2 keeps each phase's request rate constant, with
exponentially distributed gaps between requests, so load still arrives in
bursts. The mix is upstream's: 60% hotel searches, 39% recommendations, 1%
logins and reservations.

| Phase | Duration | Load |
| --- | ---: | --- |
| warmup | 30 s | 200 req/s, fills caches; not for training |
| idle | 60 s | App running, no requests |
| rate=50, 100, 250, 500, 1000, 1500, 2500 | 90 s each | Requests per second |
| rate=500 writes=20 | 90 s | 20% logins and reservations, so more database writes |
| idle | 60 s | |

About 15 minutes per round, plus 1–3 minutes to deploy the app and seed the
databases (outside the Job's apply..complete window). `tools/lab_windows.py`
names the phases `rate50` ... `rate2500` and `rate500-writes20`.

After each rate phase the log has one JSON line with the achieved rate,
failed requests and latency. If `achieved_rps` falls clearly below
`target_rps`, the app was saturated in that phase. That still gives valid
power data at full load, but later phases then show the same load and add
nothing. If more than 5% of a phase's requests fail, the Job finishes all
phases and then exits nonzero, and `runs.log` marks the round FAILED for
review.

### Choosing the rates

On free-dev (8 shared vCPUs, local kind cluster) the app saturated at about
1,000 req/s and used about 3.4 cores at 500 req/s. The Xeon Silver 4114 has
20 hardware threads, so we expect saturation somewhere around 2,000–3,000
req/s; the top phase, 2500, is meant to reach it. Check the pilot's
`achieved_rps` per phase and the CPU usage in the snapshot. If 2500 does not
saturate the SUT, raise the top rates in `run.sh`, rebuild the load
generator with a new tag, and record again.

## Local test

Tested end to end on free-dev on 1 December 2026, with a two-node kind
cluster (worker labelled `role=sut`) and the real `tools/lab_repeat.sh` with
the smoke profile: the app became ready, all phases ran without failed
requests, the reservation database received writes, and the app was deleted
after the round.

```sh
bash workloads/hotel-reservation/images.sh          # build and tag all six images
# Kind cluster with a worker labelled role=sut, then for each image:
kind load docker-image --name <cluster> registry.lab:5010/prac-sus/<image>
# Copy workloads/hotel-reservation.yaml and change args to ["smoke"], then:
bash tools/lab_repeat.sh 1 <copy>/hotel-reservation.yaml
```

The copy needs `hotel-reservation/` next to it, because the annotation path
is relative to the Job file. kind needs more inotify instances than Ubuntu's
default 128: `sudo sysctl -w fs.inotify.max_user_instances=512` (not
persistent).

## Lab run

See [the lab runbook](../../docs/lab-runbook.md) for booking and fetching.
Specific to this workload:

1. Push the images once, from a lab host with Docker that reaches
   `registry.lab` and Docker Hub (for example `cp-01`):

   ```sh
   bash prac-sus/workloads/hotel-reservation/images.sh --push
   curl -s http://registry.lab:5010/v2/prac-sus/hotel-loadgen/tags/list   # expect 6ecb097-v1
   ```

2. Book **one** bare-metal node. All workloads select `role=sut`; with two
   SUTs in one booking, the app's pods would spread over both machines.

3. On the cp node, run a pilot round:

   ```sh
   nohup setsid bash prac-sus/tools/lab_repeat.sh --perf 1 prac-sus/workloads/hotel-reservation.yaml >/dev/null 2>&1 </dev/null &
   tail -f ~/lab-runs/*/runs.log
   ```

   `runs.log` shows `app-deploy`, `app-ready`, `apply`, `complete` and
   `app-deleted` per round. If the app does not become ready within 15
   minutes, the round is skipped and `r<N>-hotel-reservation-app.log` lists
   the pods; `kubectl -n hotel-res describe pod <pod>` shows why.

4. Check that the run log shows `job=hotel-reservation complete` and
   `captured in-cluster Prometheus snapshot`. Import the first full recording
   as `locked`, using its exact gateway run directory, for example:

   ```sh
   tools/lab_fetch.py lab-1203-hotel --run lab-runs/20261203-0900/ --role locked
   ```

   This keeps every round of this recording out of training and routine
   evaluation until the model is fixed for the blind test.

Some services restart once during deployment, because they start before
their database or consul is up; that is expected and finished before
`app-ready`.
