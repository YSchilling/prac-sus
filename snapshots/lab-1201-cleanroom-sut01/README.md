# lab-1201-cleanroom-sut01: clean-room tuning on sut-01 with cache-miss counters (1 Dec 2026)

One round of cpu-bound, memory-bound, io-bound, the sqlite app and the image
app on **sut-01** (booking 238, 15:36–17:03 UTC) in the lab's **clean-room**
tuning, run with `tools/lab_repeat.sh --perf` (Kepler staleness 5s) and
fetched with `tools/lab_fetch.py` (see `run.json`). cpu, memory, io and sqlite
are clean-room training data; the image app is clean-room test data
(`snapshots/index.csv`).

**Live model.** The lab overlay's DaemonSet (image
`registry.lab:5010/prac-sus/powermodel:v2`, `coef-auto.json` with clean-room
coefficients from sut-02 only and the first detection setting) ran alongside;
its `powermodel_node_watts` are in `tsdb/`. It used default while idle and
switched to clean-room at 15:39:03 UTC, the first step under load. Over all
five jobs it scored 3.19 W package and 1.44 W DRAM against RAPL; DRAM was
13–23 % high because sut-01's clean-room DRAM (~5.7 W) is ~1.2 W below
sut-02's.

**What changed because of it.** The clean-room coefficients
(`coef-perf-cleanroom.json`) are refitted on both machines, and profile
detection now ignores steps under 10 % CPU (threshold 0.90): at light load the
CPU barely boosts, so default and clean-room ratios overlapped (here and in
Hotel Reservation at ~7 % CPU). See `python/README.md`, "Tuning profiles".
