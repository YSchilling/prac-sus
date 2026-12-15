# laptop-1215-train: first run on hardware outside the lab (15 Dec 2026)

Rehearsal for the 5 Jan slot on other hardware. One round of cpu-bound,
memory-bound (footprint step 4 GiB instead of 16 GiB: the laptop has 14 GiB),
io-bound and the sqlite app on a Lenovo laptop (13th Gen Intel Core
i5-13500H, 4 P-cores + 8 E-cores, 16 threads, board LNVNB161216), on AC in the
balanced power profile, in the `power-kind` kind cluster (node
`power-kind-worker`), recorded with `tools/lab_repeat.sh --perf`, trimmed
with `tools/trim_run.sh` (2.1 GB -> 2 MB) and fetched with
`tools/lab_fetch.py --local`. No Kepler: truth is `truth-rapl.csv` only, and
package only, since this CPU has no RAPL DRAM domain. Package draws 6-31 W.

Trains `python/coef-laptop.json` (registered in `python/hardware.json`).
Held-out MAE per workload: cpu 2.3 W, io 2.0 W, memory 5.9 W, sqlite 2.2 W.
The cache-miss weight comes out near zero: on this CPU the package barely
pays for memory traffic, and the awake term carries the model.
