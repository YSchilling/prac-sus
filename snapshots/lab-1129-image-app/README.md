# lab-1129-image-app: the image-processing app on sut-01, one round, with cache misses (29 Nov 2026)

One round of [`workloads/image-app.yaml`](../../workloads/image-app.yaml)
(image `registry.lab:5010/prac-sus/image-app:v1`, built from `40cd7d1`) on
**sut-01**, default tuning, run with `tools/lab_repeat.sh --perf` (booking 221,
15:07–15:15 UTC). Same layout as the other lab runs (`tsdb/`, `truth.csv`,
`truth-rapl.csv`, `span.txt`, `windows.csv`, `logs/`; see `run.json`).

**Split:** the whole run is **locked** (`snapshots/index.csv`): the first
image-processing pilot, reserved for final validation. No model has been
trained or scored on it; score it once, at a milestone, with
`tools/lab_eval.py --select "snapshot=lab-1129-image-app" --locked`.

| phase | workers | throughput |
| --- | ---: | --- |
| idle | – | 60 s |
| thumbnail-1 | 1 | 19.5 uploads/s, thumbnails only |
| gallery-1 | 1 | 8.4 uploads/s, thumbnail and preview |
| gallery-4 | 4 | 31.8 uploads/s, thumbnail and preview |
| idle-2 | – | 60 s |
| verify | 1 | 1 s, every output decoded and checked |

The active phases last 90 s each; `windows.csv` drops the first 20 s of each
phase, so their windows are about 70 s. The app is CPU-bound JPEG work (decode, resample,
encode) with buffered writes into the page cache, so it sits between the
sqlite app and cpu-bound: at most four workers on 20 hardware threads. It is
short (about 40 scored steps), so treat its numbers as a rough check; a second
round or a sut-02 run would make it firmer.
