#!/usr/bin/env python3
"""Write truth.csv and span.txt for one of our own snapshots. Stdlib only.

    PORT=19095 tools/prom.sh $PWD/snapshots/lab-1115/tsdb &
    tools/make_truth.py --prometheus http://127.0.0.1:19095 --node sut-01 \
        --range 2026-11-15T08:55:10Z..2026-11-15T11:26:50Z snapshots/lab-1115

Same format as the course snapshots' truth.csv, so train.py and score.py
read it unchanged: kepler_node_cpu_watts per zone and kepler_pod_cpu_watts
per pod, sampled on a --step grid that starts at the range start. Kepler on
the SUT reads RAPL directly, so these are the measured watts. span.txt gets
the range, which train.py and powermodel.py --range use as the window.

--source rapl writes truth-rapl.csv instead: rapl_node_watts per zone from
node-exporter's RAPL energy counters (node_rapl_{package,dram}_joules_total),
the energy of each step divided by its length. It covers the same window as
the model's CPU and cache-miss counters (same scrape) and changes every step,
while our lab's Kepler only updates every 20 s; the course snapshots' Kepler
updates every 10 s, like these counters. It leaves span.txt alone if present.
"""
import argparse
import csv
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone

COLUMNS = ["ts", "metric", "node", "zone", "pod_id", "pod_name", "pod_namespace", "value"]


def ts(s):
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc).timestamp())


def series(prom, selector, start, end, step):
    """[(labels, [(ts, value)])] for a raw selector."""
    q = urllib.parse.urlencode({"query": selector, "start": start, "end": end, "step": step})
    with urllib.request.urlopen(f"{prom}/api/v1/query_range?{q}", timeout=120) as r:
        body = json.load(r)
    if body["status"] != "success":
        raise SystemExit(f"{selector}: {body.get('error')}")
    return [(s["metric"], [(int(float(t)), float(v)) for t, v in s["values"]])
            for s in body["data"]["result"]]


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--prometheus", required=True)
    p.add_argument("--node", action="append", required=True, help="node_name label; repeatable")
    p.add_argument("--range", required=True, help="RFC3339..RFC3339")
    p.add_argument("--step", type=int, default=10)
    p.add_argument("--source", choices=["kepler", "rapl"], default="kepler",
                   help="kepler: truth.csv from Kepler (default); rapl: truth-rapl.csv from node-exporter's RAPL counters")
    p.add_argument("snapshot", help="snapshot directory to write truth.csv and span.txt into")
    a = p.parse_args()

    start, end = (ts(s) for s in a.range.split(".."))
    if a.source == "rapl":
        return write_rapl(a, start, end)
    rows = []
    for node in a.node:
        for labels, values in series(a.prometheus, f'kepler_node_cpu_watts{{node_name="{node}"}}',
                                     start, end, a.step):
            rows += [(t, "kepler_node_cpu_watts", node, labels["zone"], "", "", "", v)
                     for t, v in values]
        for labels, values in series(a.prometheus, f'kepler_pod_cpu_watts{{node_name="{node}"}}',
                                     start, end, a.step):
            rows += [(t, "kepler_pod_cpu_watts", node, labels["zone"], labels.get("pod_id", ""),
                      labels.get("pod_name", ""), labels.get("pod_namespace", ""), v)
                     for t, v in values]
    if not any(r[1] == "kepler_node_cpu_watts" for r in rows):
        raise SystemExit(f"no kepler_node_cpu_watts for {a.node} in {a.range}")

    rows.sort(key=lambda r: (r[0], r[1], r[2], r[3], r[6], r[5]))
    with open(os.path.join(a.snapshot, "truth.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(COLUMNS)
        w.writerows(rows)
    with open(os.path.join(a.snapshot, "span.txt"), "w") as f:
        f.write(a.range + "\n")
    steps = len({r[0] for r in rows})
    print(f"wrote {len(rows)} rows over {steps} steps to {a.snapshot}/truth.csv and span.txt")


def write_rapl(a, start, end):
    rows = []
    for node in a.node:
        for zone in ("package", "dram"):
            got = series(a.prometheus, f'node_rapl_{zone}_joules_total{{node="{node}"}}', start - a.step, end, a.step)
            # intel-rapl-mmio repeats the package domain on newer Intel CPUs (laptops); count it once.
            got = [(labels, values) for labels, values in got if "intel-rapl-mmio" not in labels.get("path", "")]
            if not got and zone == "dram":
                print(f"no node_rapl_dram_joules_total for node={node}: this CPU has no DRAM domain, package only",
                      file=sys.stderr)
                continue
            if not got:
                raise SystemExit(f"no node_rapl_{zone}_joules_total for node={node} in {a.range}")
            by_ts = {}
            for _, values in got:  # one series per RAPL domain index; summed
                for t, v in values:
                    by_ts.setdefault(t, []).append(v)
            for t in range(start, end + 1, a.step):
                now, prev = by_ts.get(t), by_ts.get(t - a.step)
                if now and prev and len(now) == len(prev) == len(got) and all(x >= y for x, y in zip(now, prev)):
                    rows.append((t, "rapl_node_watts", node, zone, "", "", "", (sum(now) - sum(prev)) / a.step))
    rows.sort(key=lambda r: (r[0], r[2], r[3]))
    with open(os.path.join(a.snapshot, "truth-rapl.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(COLUMNS)
        w.writerows(rows)
    span = os.path.join(a.snapshot, "span.txt")
    if not os.path.exists(span):
        with open(span, "w") as f:
            f.write(a.range + "\n")
    print(f"wrote {len(rows)} rows over {len({r[0] for r in rows})} steps to {a.snapshot}/truth-rapl.csv")


if __name__ == "__main__":
    main()
