#!/usr/bin/env python3
"""Fit powermodel.py's per-zone linear regression and write coef.json.

    .venv/bin/python python/train.py --select "tuning=default perf=yes role=train" --perf \
        --holdout job --out python/coef-perf.json

--select picks training data from snapshots/index.csv (python/labdata.py has
the syntax) and serves the snapshots itself. Rows with role locked are
never trained on. The older form still works, with snapshots served by hand
(tools/prom.sh, PORT=... for a second one):

    .venv/bin/python python/train.py \
        --snapshot snapshots/stress-1008=http://127.0.0.1:19090 \
        --snapshot snapshots/teastore-1008=http://127.0.0.1:19091

Features come from powermodel.features(), the code the model runs, so
training and prediction cannot drift apart. Labels come from the snapshot's
truth.csv; the model itself never reads it.

Before fitting on everything, each group (a snapshot, or with --holdout job a
workload) is held out once and predicted by a model trained on the others:
the held-out group is new to the model, so that is the number to watch.
"""
import argparse
import csv
import json
import os
import sys
from types import SimpleNamespace

import numpy as np
from sklearn.linear_model import LinearRegression

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import labdata  # noqa: E402
import powermodel as pm  # noqa: E402

ZONES = ["package", "dram"]


def truth(path, node, metric="kepler_node_cpu_watts"):
    out = {}
    for r in csv.DictReader(open(path, newline="")):
        if r["metric"] == metric and r["node"] == node:
            out[(int(r["ts"]), r["zone"])] = float(r["value"])
    return out


def rows(snapshot, prom, node, step, perf=False, windows=None, truth_source="kepler", disk=False):
    """[(features, {zone: watts})] for every step with signals and truth.
    perf adds miss_gbps and drops steps without cache-miss samples, disk does
    the same with disk_busy and disk_idle; windows,
    [(start, end)], keeps only steps inside one of them."""
    start, end = (labdata.ts(s) for s in open(os.path.join(snapshot, "span.txt")).read().strip().split(".."))
    a = SimpleNamespace(prometheus=prom, node=node, step=step)
    cpu, _ = pm.fetch(a, start, end)
    misses = pm.fetch_misses(a, start, end) if perf else {}
    disks = pm.fetch_disk(a, start, end) if disk else {}
    name, metric = labdata.TRUTH[truth_source]
    y = truth(os.path.join(snapshot, name), node, metric)
    zones = [z for z in ZONES if any(zone == z for _, zone in y)]  # a CPU without a DRAM domain: package only
    out = []
    for ts in range(start + step, end + 1, step):
        if windows is not None and not any(lo <= ts <= hi for lo, hi in windows):
            continue
        now, prev = cpu.get(ts, {}), cpu.get(ts - step, {})
        x = pm.features(now, prev, step)
        if x is not None and perf:
            m = pm.miss_features(misses.get(ts, {}), misses.get(ts - step, {}), step)
            x = None if m is None else {**x, **m}
        if x is not None and disk:
            d = pm.disk_features(disks.get(ts, {}), disks.get(ts - step, {}), step, x["ratio"])
            x = None if d is None else {**x, **d}
        labels = {z: y[(ts, z)] for z in zones if (ts, z) in y}
        if x is not None and len(labels) == len(zones):
            out.append((x, labels))
    return out


def matrix(data, zone, zone_features=pm.ZONE_FEATURES, awake_scale=None):
    """Feature matrix for one zone; awake_scale ({zone: scale}) recomputes the
    awake feature for that zone the way powermodel.predict() will."""
    names = zone_features[zone]
    scale = (awake_scale or {}).get(zone, pm.AWAKE_SCALE)
    def row(x):
        x = {**x, "awake": pm.awake(x["ratio"], scale)} if scale != pm.AWAKE_SCALE else x
        return [x[n] for n in names]
    return names, np.array([row(x) for x, _ in data]), np.array([y[zone] for _, y in data])


def parse_scales(text):
    """{zone: scale} from "dram=0.009" or "package=0.1,dram=0.009"; a bare
    number applies to every zone."""
    if not text:
        return {}
    if "=" not in text:
        return {z: float(text) for z in ZONES}
    return {z: float(v) for z, v in (p.split("=") for p in text.split(","))}


def from_registry(select, holdout, step, perf, truth_source="kepler", disk=False):
    """{(group, node): rows} for the selected units, serving their snapshots."""
    units = labdata.units(select)
    if not units:
        sys.exit(f"--select {select!r} matches nothing in {labdata.REGISTRY}")
    locked = [u for u in units if u["role"] == "locked"]
    if locked:
        sys.exit(f"--select includes {len(locked)} locked job(s), e.g. {locked[0]['snapshot']}/{locked[0]['job']}: "
                 "locked data is never trained on")
    if perf and any(u["perf"] != "yes" for u in units):
        sys.exit("--perf needs perf=yes on every selected snapshot (add perf=yes to --select)")
    data = {}
    with labdata.serve(u["snapshot"] for u in units) as urls:
        for snap, node in dict.fromkeys((u["snapshot"], u["node"]) for u in units):
            mine = [u for u in units if u["snapshot"] == snap and u["node"] == node]
            for group in dict.fromkeys(u["job"] if holdout == "job" else snap for u in mine):
                windows = [(u["start"], u["end"]) for u in mine if (u["job"] if holdout == "job" else snap) == group]
                rs = rows(os.path.join(labdata.SNAPSHOTS, snap), urls[snap], node, step, perf, windows, truth_source, disk)
                data.setdefault((group, node), []).extend(rs)
                print(f"{snap}/{node}/{group}: {len(rs)} steps", file=sys.stderr)
    return data


def register(out, cpu_model, machine_type, table=pm.HARDWARE_FILE):
    """Add or update the hardware.json entry for this CPU and board."""
    with open(table) as f:
        hw = json.load(f)
    coef = os.path.relpath(os.path.abspath(out), os.path.dirname(os.path.abspath(table)))
    entry = {"cpu_model": cpu_model, "machine_type": machine_type, "coef": coef}
    same = [m for m in hw["machines"] if pm._norm(m["cpu_model"]) == pm._norm(cpu_model)
            and pm._norm(m.get("machine_type")) == pm._norm(machine_type)]
    if same:
        same[0].update(entry)
    else:
        hw["machines"].append(entry)
    with open(table, "w") as f:
        json.dump(hw, f, indent=2)
        f.write("\n")
    print(f"{table}: {cpu_model!r} / {machine_type!r} -> {coef}")


def combine(a):
    """Write {"profiles": {name: zones}, "detect": {...}} for powermodel.Profile."""
    profiles = {}
    for spec in a.combine:
        name, _, path = spec.partition("=")
        coef = pm.load_coef(path)
        if pm.needs_profile(coef):
            sys.exit(f"{path} already has profiles")
        profiles[name] = coef
    detect = {**pm.PROFILE_DETECT, "threshold": a.threshold}
    for key in ("below", "otherwise", "fallback"):
        if detect[key] not in profiles:
            sys.exit(f"--combine needs a {detect[key]!r} profile (detect.{key})")
    with open(a.out, "w") as f:
        json.dump({"profiles": profiles, "detect": detect}, f, indent=2)
        f.write("\n")
    print(f"wrote {a.out}: profiles {', '.join(profiles)}; clean-room below {a.threshold} cycles per reference cycle")
    if a.register_hardware:
        register(a.out, *a.register_hardware)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--select", help="training data from snapshots/index.csv, e.g. \"tuning=default role=train\"")
    src.add_argument("--snapshot", action="append", metavar="DIR=PROMETHEUS_URL")
    src.add_argument("--combine", nargs="+", metavar="PROFILE=COEF_FILE",
                     help="instead of fitting: join trained files into one that picks a tuning profile at run "
                          "time, e.g. default=python/coef-perf.json clean-room=python/coef-perf-cleanroom.json")
    ap.add_argument("--register-hardware", nargs=2, metavar=("CPU_MODEL", "MACHINE_TYPE"),
                    help="also point powermodel's hardware table (hardware.json) at --out for this hardware")
    ap.add_argument("--threshold", type=float, default=pm.PROFILE_DETECT["threshold"],
                    help="--combine: cycles per reference cycle below which the CPU counts as clean-room")
    ap.add_argument("--holdout", choices=["snapshot", "job"], default="snapshot",
                    help="what the held-out check leaves out in turn (--select only; default snapshot)")
    ap.add_argument("--nodes", default="sut-01,sut-02", help="--snapshot only")
    ap.add_argument("--step", type=int, default=10)
    ap.add_argument("--out", default=pm.COEF_FILE)
    ap.add_argument("--truth", choices=list(labdata.TRUTH), default="kepler",
                    help="labels: kepler (truth.csv, default) or rapl (truth-rapl.csv, see tools/make_truth.py)")
    ap.add_argument("--awake-scale", default="",
                    help="awake scale per zone, e.g. dram=0.009 (a bare number: every zone); stored in the "
                         f"coefficient file; zones not named use {pm.AWAKE_SCALE}")
    ap.add_argument("--perf", action="store_true",
                    help="add the cache-miss feature (needs node_perf_cache_misses_total in every snapshot)")
    ap.add_argument("--disk", action="store_true",
                    help="add the disk features (powermodel.DISK_ZONE_FEATURES; node_disk_io_time_seconds_total)")
    a = ap.parse_args()
    if a.combine:
        return combine(a)
    zf = pm.PERF_ZONE_FEATURES if a.perf else pm.ZONE_FEATURES
    if a.disk:
        zf = {z: zf[z] + pm.DISK_ZONE_FEATURES[z] for z in zf}
    scales = parse_scales(a.awake_scale)

    if a.select:
        data = from_registry(a.select, a.holdout, a.step, a.perf, a.truth, a.disk)
    else:
        data = {}  # (snapshot, node) -> rows
        for spec in a.snapshot:
            snapshot, _, prom = spec.partition("=")
            name = os.path.basename(snapshot.rstrip("/"))
            for node in a.nodes.split(","):
                data[(name, node)] = rows(snapshot, prom, node, a.step, a.perf, truth_source=a.truth, disk=a.disk)
                print(f"{name}/{node}: {len(data[(name, node)])} steps", file=sys.stderr)

    everything = [r for rs in data.values() for r in rs]
    zones = [z for z in ZONES if all(z in labels for _, labels in everything)]
    groups = sorted({g for g, _ in data})
    if len(groups) > 1:
        print(f"\nheld-out MAE in watts (trained on the other {'workloads' if a.holdout == 'job' and a.select else 'snapshots'}):")
        for zone in zones:
            for held in groups:
                train = [r for (g, _), rs in data.items() if g != held for r in rs]
                names, X, Y = matrix(train, zone, zf, scales)
                m = LinearRegression().fit(X, Y)
                for (g, node), rs in sorted(data.items()):
                    if g == held and rs:
                        _, Xt, Yt = matrix(rs, zone, zf, scales)
                        print(f"  {zone:<8} {g}/{node:<8} {np.mean(np.abs(np.maximum(m.predict(Xt), 0.0) - Yt)):7.3f}")

    coef = {}
    for zone in zones:
        names, X, Y = matrix(everything, zone, zf, scales)
        m = LinearRegression().fit(X, Y)
        coef[zone] = {"intercept": round(float(m.intercept_), 6),
                      "weights": {n: round(float(w), 6) for n, w in zip(names, m.coef_)}}
        if "awake" in names and scales.get(zone, pm.AWAKE_SCALE) != pm.AWAKE_SCALE:
            coef[zone]["awake_scale"] = scales[zone]
    with open(a.out, "w") as f:
        json.dump(coef, f, indent=2)
        f.write("\n")
    print(f"\nwrote {a.out} from {len(everything)} steps:\n{json.dumps(coef, indent=2)}")
    if a.register_hardware:
        register(a.out, *a.register_hardware)


if __name__ == "__main__":
    main()
