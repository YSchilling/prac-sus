#!/usr/bin/env python3
"""Linear-regression node power from Prometheus, split over pods. Stdlib only.

    python3 powermodel.py --mode offline --node sut-02 --range "$(cat <snapshot>/span.txt)"
    python3 powermodel.py --node sut-02       # online: /metrics on :9270

Every flag can also be set as POWERMODEL_<FLAG>, e.g. POWERMODEL_CPU_MODEL.
The model is features() + predict(), with coefficients from coef.json (train.py);
the rest reads counters and writes CONTRACT.md's shapes. --coef picks another
coefficient file, e.g. coef-default-profile.json for SUTs booked with the
lab's default CPU tuning.
"""
import argparse
import collections
import csv
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

# Your group's fixed tag: the groupname column and label in CONTRACT.md.
GROUP = "Group B"
# Per zone: watts = intercept + sum(weight x feature). Written by train.py.
# Chosen by leaving one lab workload out (cpu/memory/io-bound, see
# snapshots/lab-1116-io): package uses the total ratio, because a user/kernel
# split made every held-out workload worse (kernel time stays under 5 %);
# DRAM uses awake alone, because its ratio term only fit the training data.
# coef.json predates this and still uses the split; predict() reads whatever
# features a coefficient file names.
ZONE_FEATURES = {"package": ("ratio", "awake"), "dram": ("awake",)}
CPU_MODES = {"user", "nice", "system", "irq", "softirq"}
# CPU ratio at which "awake" is 63 % of the way from 0 to 1. Power steps up
# as soon as anything runs (cores leave deep sleep, DRAM leaves self-refresh)
# and then flattens: lab-1115 DRAM is 0.9 W idle and 5.6 W from about 20 %
# busy on, whatever the load. 0.1 beat 0.05 and 0.2 on held-out workloads
# (0.05 overshot the 2-6 % CPU of io-bound).
AWAKE_SCALE = 0.1
COEF_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "coef.json")
# Which coefficient file fits which machine (FR3): --cpu-model and
# --machine-type pick an entry; an explicit --coef wins; unknown hardware gets
# the fallback, with a warning. train.py --register-hardware adds entries.
HARDWARE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hardware.json")
# Hardware-counter variant (train.py --perf): miss_gbps is last-level cache
# misses x 64-byte lines per second, in GB/s, a stand-in for memory traffic,
# which CPU time cannot see. It needs node-exporter's perf collector, which a
# VM only has with a virtual PMU and CAP_PERFMON. A coefficient file that names
# no PERF_FEATURES never fetches the counter.
PERF_FEATURES = {"miss_gbps"}
PERF_ZONE_FEATURES = {"package": ("ratio", "awake", "miss_gbps"), "dram": ("awake", "miss_gbps")}
CACHE_LINE_BYTES = 64
# Disk variant (train.py --disk), added to the zone's other features:
# disk_busy is the share of the step a disk was busy (/proc/diskstats io time,
# summed over disks, capped at 1), which a VM sees for its own virtual disk.
# Disk I/O costs package power mainly by waking an otherwise idle CPU, so
# package uses disk_idle = disk_busy x (1 - awake at AWAKE_SCALE); DRAM, which
# every transfer passes through, uses disk_busy. Device-mapper devices (dm-*)
# repeat the I/O of the disks under them and are left out.
DISK_FEATURES = {"disk_busy", "disk_idle"}
DISK_ZONE_FEATURES = {"package": ("disk_idle",), "dram": ("disk_busy",)}
# Whole block-device counters used by coef-portable-disk.json. Keep their sum
# distinct from the capped device busy fraction used by coef-perf.json.
PORTABLE_DISK = {
    "disk_read_gbs": ("node_disk_read_bytes_total", 1e9),
    "disk_write_gbs": ("node_disk_written_bytes_total", 1e9),
    "disk_busy_sum": ("node_disk_io_time_seconds_total", 1),
    "disk_queue": ("node_disk_io_time_weighted_seconds_total", 1),
}
IO_TIME = PORTABLE_DISK["disk_busy_sum"][0]
WHOLE_DISK = re.compile(r"(?:nvme\d+n\d+|[sv]d[a-z]+|xvd[a-z]+|mmcblk\d+)")

# Tuning profiles (train.py --combine): a coefficient file may hold one zone
# set per profile, {"profiles": {"default": {...}, "clean-room": {...}},
# "detect": {...}}, and pick one at run time. The lab's clean-room tuning pins
# every core at 2.2 GHz, so CPU cycles per reference cycle (perf collector)
# stay near 0.82 under load, while default tuning boosts to about 1.0. The
# choice is the mean of that ratio over the last window_s seconds of steps
# with at least min_ratio CPU; it keeps its last answer through idle and
# starts as fallback. The ratio's level depends on the CPU, so the threshold
# is fitted per hardware like the coefficients.
PROFILE_DETECT = {"window_s": 300, "min_ratio": 0.10, "threshold": 0.90,
                  "below": "clean-room", "otherwise": "default", "fallback": "default"}


def query_range(prom, selector, start, end, step, metric_name=None):
    """{ts: {labels_json: value}} on the evaluation grid.

    timestamp(selector) drops the metric name. Restore it when fetching
    observation times so that a time and its counter have identical keys.
    """
    q = urllib.parse.urlencode({"query": selector, "start": start, "end": end, "step": step})
    with urllib.request.urlopen(f"{prom}/api/v1/query_range?{q}") as r:
        body = json.load(r)
    if body["status"] != "success":
        raise RuntimeError(f"{selector}: {body.get('error')}")
    out = {}
    for series in body["data"]["result"]:
        labels = series["metric"]
        if metric_name is not None:
            labels = {**labels, "__name__": metric_name}
        key = json.dumps(labels, sort_keys=True)
        for ts, v in series["values"]:
            out.setdefault(int(ts), {})[key] = float(v)
    return out


def fetch(a, start, end):
    """Node and pod CPU counters on the step grid from start to end."""
    cpu = query_range(a.prometheus, f'node_cpu_seconds_total{{mode=~"user|nice|system|irq|softirq",node="{a.node}"}}',
                      start, end, a.step)
    pods = query_range(a.prometheus, pod_selector(a.node), start, end, a.step)
    return cpu, pods


def pod_selector(node):
    return f'container_cpu_usage_seconds_total{{pod!="",node="{node}"}}'


def fetch_pod_times(a, start, end):
    """Source timestamps of exactly the cAdvisor readings selected by fetch()."""
    try:
        return query_range(a.prometheus, f"timestamp({pod_selector(a.node)})", start, end,
                           a.step, metric_name="container_cpu_usage_seconds_total")
    except urllib.error.HTTPError as error:
        if error.code not in (400, 422):
            raise
        # A restricted raw-selector backend can still provide the counters.
        print(f"pod sample times unavailable (HTTP {error.code}), using the nominal step", file=sys.stderr)
        return {}


def fetch_misses(a, start, end):
    """Per-CPU last-level cache miss counters on the step grid."""
    return query_range(a.prometheus, f'node_perf_cache_misses_total{{node="{a.node}"}}', start, end, a.step)


def fetch_disk(a, start, end, coefs=()):
    """Fetch the union of disk counters needed by the supplied models."""
    names = {IO_TIME}
    for coef in coefs:
        for zones in zone_sets(coef):
            for zone in zones.values():
                names.update(PORTABLE_DISK[k][0] for k in zone["weights"] if k in PORTABLE_DISK)
    node_label = f'node={json.dumps(a.node)}'
    if names == {IO_TIME}:
        selector = f'{IO_TIME}{{{node_label}}}'
    else:
        metrics = "|".join(sorted(names))
        selector = f'{{{node_label},__name__=~"{metrics}"}}'
    return query_range(a.prometheus, selector, start, end, a.step)


def fetch_cycles(a, start, end):
    """Per-CPU cycle and reference-cycle counters on the step grid."""
    return (query_range(a.prometheus, f'node_perf_cpucycles_total{{node="{a.node}"}}', start, end, a.step),
            query_range(a.prometheus, f'node_perf_ref_cpucycles_total{{node="{a.node}"}}', start, end, a.step))


def zone_sets(coef):
    """Every {zone: coefficients} set in a file, one per tuning profile."""
    return list(coef["profiles"].values()) if "profiles" in coef else [coef]


def needs_perf(coef):
    return any(f in PERF_FEATURES for zs in zone_sets(coef) for c in zs.values() for f in c["weights"])


def needs_disk(coef):
    return any(f in DISK_FEATURES or f in PORTABLE_DISK for zs in zone_sets(coef) for c in zs.values() for f in c["weights"])


def whole_disks(values):
    return {k: v for k, v in values.items() if WHOLE_DISK.fullmatch(json.loads(k).get("device", ""))}


def counter_rate(now, prev, step, divisor):
    """Sum per-series rates; gaps, non-finite readings and resets invalidate the interval."""
    if not now or now.keys() != prev.keys():
        return None
    if any(not math.isfinite(v) or not math.isfinite(prev[k]) or v < prev[k] for k, v in now.items()):
        return None
    return sum(v - prev[k] for k, v in now.items()) / step / divisor


def counters_by_metric(values):
    series = {}
    for key, value in values.items():
        name = json.loads(key).get("__name__", IO_TIME)
        series.setdefault(name, {})[key] = value
    return series


def needs_profile(coef):
    return "profiles" in coef


def cycles_ratio(cycles, ts, step):
    """CPU cycles per reference cycle over the step, summed over CPUs, or
    None if the counters are missing, incomplete or did not advance."""
    if not cycles:
        return None
    cyc, ref = cycles
    pairs = [(c.get(ts, {}), c.get(ts - step, {})) for c in (cyc, ref)]
    if any(not now or now.keys() != prev.keys() for now, prev in pairs):
        return None
    if not all(math.isfinite(v) for now, prev in pairs for v in (*now.values(), *prev.values())):
        return None
    (cn, cp), (rn, rp) = pairs
    d_ref = counter_delta(rn, rp)
    return counter_delta(cn, cp) / d_ref if d_ref > 0 else None


class Profile:
    """Running choice of tuning profile, the only state the model keeps."""

    def __init__(self, detect=None):
        self.d = {**PROFILE_DETECT, **(detect or {})}
        self.window = collections.deque()  # (ts, cycles per ref) of loaded steps
        self.choice = None

    def update(self, ts, ratio, cyc_ratio):
        # Online, two scrapes in one step see the same step: count it once.
        if cyc_ratio is not None and ratio >= self.d["min_ratio"] and not (self.window and self.window[-1][0] >= ts):
            self.window.append((ts, cyc_ratio))
        while self.window and self.window[0][0] <= ts - self.d["window_s"]:
            self.window.popleft()
        if self.window:
            mean = sum(q for _, q in self.window) / len(self.window)
            self.choice = self.d["below"] if mean < self.d["threshold"] else self.d["otherwise"]
        return self.choice or self.d["fallback"]


def disk_features(now, prev, step, ratio):
    """{"disk_busy", "disk_idle"} from per-device io-time counters, or None if
    a device is missing or a counter is not finite. A reset counts as zero."""
    now = {k: v for k, v in now.items() if not json.loads(k).get("device", "").startswith("dm-")}
    prev = {k: v for k, v in prev.items() if not json.loads(k).get("device", "").startswith("dm-")}
    if not now or now.keys() != prev.keys():
        return None
    if not all(math.isfinite(v) for v in (*now.values(), *prev.values())):
        return None
    busy = min(counter_delta(now, prev) / step, 1.0)
    return {"disk_busy": busy, "disk_idle": busy * (1 - awake(ratio))}


def miss_features(now, prev, step):
    """{"miss_gbps"} from per-CPU miss counters, or None if a CPU is missing
    or a counter is not finite. A reset counts as zero, like counter_delta."""
    if not now or now.keys() != prev.keys():
        return None
    if not all(math.isfinite(v) for v in (*now.values(), *prev.values())):
        return None
    return {"miss_gbps": counter_delta(now, prev) * CACHE_LINE_BYTES / step / 1e9}


def counter_delta(now, prev):
    """Per-series counter deltas, summed. A negative delta is a counter reset
    and counts as zero; a series without a previous sample is skipped."""
    return sum(max(v - prev[k], 0.0) for k, v in now.items() if k in prev)


def pod_cpu(now, prev, step=10, times_now=None, times_prev=None):
    """CPU seconds per pod from cAdvisor's pod and container cgroups.

    The parent and its children report the same work at different sample
    times. Scale advancing observations to the step before averaging. A
    source with no new observation gives way to a fresh one. An unnamed sandbox
    container is a child cgroup, not the pod aggregate.
    """
    parents, children = {}, {}
    repeated = set()
    incomplete_children = set()
    for k in now.keys() | prev.keys():
        lab = json.loads(k)
        pod = f"{lab.get('namespace', '')}/{lab.get('pod', '')}"
        if (k not in now or k not in prev or not math.isfinite(now[k]) or
                not math.isfinite(prev[k]) or now[k] < prev[k]):
            if lab.get("container"):
                incomplete_children.add(pod)
            continue
        if lab.get("container"):
            totals = children
        else:
            cgroup = lab.get("id", "").rstrip("/").rsplit("/", 1)[-1]
            # cgroupfs .../pod<uid> or systemd ...-pod<uid>.slice.
            if not (cgroup.startswith("pod") or (cgroup.endswith(".slice") and "-pod" in cgroup)):
                continue
            totals = parents
        seconds = now[k] - prev[k]
        if times_now is not None and times_prev is not None and k in times_now and k in times_prev:
            elapsed = times_now[k] - times_prev[k]
            # A counter jump after a long scrape outage cannot resolve the current step.
            if not (0 < elapsed <= 4 * step):
                if totals is children:
                    incomplete_children.add(pod)
                if elapsed == 0:
                    repeated.add(pod)
                continue
            seconds *= step / elapsed
        totals[pod] = totals.get(pod, 0.0) + seconds
    for pod, seconds in children.items():
        if pod not in parents:
            parents[pod] = seconds
        elif pod not in incomplete_children:
            parents[pod] = (parents[pod] + seconds) / 2
    for pod in repeated:
        parents.setdefault(pod, 0.0)
    return parents


def cpu_hinges(ratio):
    return {f"cpu_hinge{percent}": max(ratio - percent / 100, 0.0) for percent in (25, 50, 75)}


def features(now, prev, step):
    """Executed CPU fractions, shared by training and inference.

    Only user/nice and system/IRQ time count as execution. No frequency or
    physical-core topology is needed. Reject incomplete/reset CPU windows.
    """
    now = {k: v for k, v in now.items() if json.loads(k)["mode"] in CPU_MODES}
    prev = {k: v for k, v in prev.items() if json.loads(k)["mode"] in CPU_MODES}
    if not now or now.keys() != prev.keys():
        return None
    modes = {}
    core_seconds = {}
    user = kernel = 0.0
    for k, value in now.items():
        lab = json.loads(k)
        modes.setdefault(lab["cpu"], set()).add(lab["mode"])
        if not math.isfinite(value) or not math.isfinite(prev[k]) or value < prev[k]:
            return None
        core_seconds[lab["cpu"]] = core_seconds.get(lab["cpu"], 0.0) + value - prev[k]
        if lab["mode"] in {"user", "nice"}:
            user += value - prev[k]
        else:
            kernel += value - prev[k]
    if any(m != CPU_MODES for m in modes.values()):
        return None
    # Scrape jitter can make a delta slightly exceed the nominal window.
    capacity = max(len(modes) * step, user + kernel)
    ratio = (user + kernel) / capacity
    # Population standard deviation across logical CPUs in this interval only.
    # Cap each CPU independently for scrape jitter; keep existing ratios intact.
    utilization = [min(seconds / step, 1.0) for seconds in core_seconds.values()]
    mean = sum(utilization) / len(utilization)
    spread = math.sqrt(sum((u - mean) ** 2 for u in utilization) / len(utilization))
    return {"user_ratio": user / capacity, "kernel_ratio": kernel / capacity,
            "ratio": ratio, "awake": awake(ratio), "cpu_spread": spread}


def _norm(text):
    return " ".join((text or "").lower().split())


def select_coef(cpu_model, machine_type, table=HARDWARE_FILE):
    """(coefficient file, reason) for this hardware from the hardware table.

    The CPU model must match (case and spacing ignored); a matching machine
    type is preferred, but the same CPU on another board still matches, since
    the coefficients mostly describe the CPU. Anything else gets the fallback.
    """
    if not os.path.exists(table):
        return COEF_FILE, f"no {os.path.basename(table)}, using {os.path.basename(COEF_FILE)}"
    with open(table) as f:
        hw = json.load(f)
    here = os.path.dirname(os.path.abspath(table))
    same_cpu = [m for m in hw["machines"] if cpu_model and _norm(m["cpu_model"]) == _norm(cpu_model)]
    exact = [m for m in same_cpu if _norm(m.get("machine_type")) == _norm(machine_type)]
    if exact:
        return os.path.join(here, exact[0]["coef"]), "matched CPU model and machine type"
    if same_cpu:
        return (os.path.join(here, same_cpu[0]["coef"]),
                f"matched CPU model; machine type {machine_type!r} differs from {same_cpu[0].get('machine_type')!r}")
    return (os.path.join(here, hw["fallback"]["coef"]),
            f"WARNING: unknown hardware, using the fallback ({hw['fallback'].get('note', '')})")


def load_coef(path=COEF_FILE):
    with open(path) as f:
        return json.load(f)


def awake(ratio, scale=AWAKE_SCALE):
    return 1 - math.exp(-ratio / scale)


def predict(coef, x, pods, busy_seconds):
    """Linear model per zone: active = node x ratio,
    pod = active x pod_cpu / max(node_cpu, total_pod_cpu). A zone's "awake_scale", if its
    coefficient file has one, replaces AWAKE_SCALE for its awake feature."""
    # Independent cAdvisor/node-exporter sampling can put the pods' combined
    # CPU delta above the node's. Keep their relative shares and leave any
    # observed host CPU time unattributed.
    budget_seconds = max(busy_seconds, sum(pods.values()))
    rows = {}
    for zone, c in coef.items():
        xz = {**x, "awake": awake(x["ratio"], c["awake_scale"])} if "awake_scale" in c else x
        node = max(c["intercept"] + sum(w * xz[f] for f, w in c["weights"].items()), 0.0)
        active = node * x["ratio"]
        share = {p: active * (s / budget_seconds) if budget_seconds > 0 else 0.0
                 for p, s in pods.items()}
        rows[zone] = (node, active, share)
    return rows


def at(coef, cpu, pods, ts, step, misses=None, disk=None, cycles=None, profile=None, pod_times=None):
    """{zone: (node_w, active_w, {pod: w})} at ts, or None on a gap.
    misses (fetch_misses) and disk (fetch_disk) are needed only by a
    coefficient file that uses them; a file with profiles also takes cycles
    (fetch_cycles) and profile, a Profile that must see every step in order."""
    now, prev = cpu.get(ts, {}), cpu.get(ts - step, {})
    x = features(now, prev, step)
    if x is None:
        return None
    if needs_profile(coef):
        profile = profile or Profile(coef.get("detect"))
        coef = coef["profiles"][profile.update(ts, x["ratio"], cycles_ratio(cycles, ts, step))]
    if any(key.startswith("cpu_hinge") for zone in coef.values() for key in zone["weights"]):
        x.update(cpu_hinges(x["ratio"]))
    if needs_perf(coef):
        m = miss_features((misses or {}).get(ts, {}), (misses or {}).get(ts - step, {}), step)
        if m is None:
            return None
        x.update(m)
    if needs_disk(coef):
        by_metric = counters_by_metric((disk or {}).get(ts, {}))
        previous = counters_by_metric((disk or {}).get(ts - step, {}))
        required = {key for zone in coef.values() for key in zone["weights"]}
        if required & DISK_FEATURES:
            d = disk_features(by_metric.get(IO_TIME, {}), previous.get(IO_TIME, {}), step, x["ratio"])
            if d is None:
                return None
            x.update(d)
        for key in required & PORTABLE_DISK.keys():
            name, divisor = PORTABLE_DISK[key]
            rate = counter_rate(whole_disks(by_metric.get(name, {})), whole_disks(previous.get(name, {})), step, divisor)
            if rate is None:
                return None
            x[key] = rate
    pod_times = pod_times or {}
    per_pod = pod_cpu(pods.get(ts, {}), pods.get(ts - step, {}), step,
                      pod_times.get(ts), pod_times.get(ts - step))
    return predict(coef, x, per_pod, counter_delta(now, prev))


def offline(a):
    if not a.range:
        sys.exit("--mode offline needs --range")
    start, end = (int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())
                  for s in a.range.split(".."))
    coef = load_coef(a.coef)
    cpu, pods = fetch(a, start, end)
    if not cpu:
        sys.exit(f"no node_cpu_seconds_total for node={a.node!r} in {a.range}: "
                 "wrong node name, or outside the snapshot's span?")
    pod_times = fetch_pod_times(a, start, end) if pods else {}
    misses = fetch_misses(a, start, end) if needs_perf(coef) else None
    if needs_perf(coef) and not misses:
        sys.exit(f"{a.coef} needs node_perf_cache_misses_total, which has no samples for node={a.node!r}: "
                 "turn on node-exporter's perf collector, or use a coefficient file without miss_gbps")
    disk = fetch_disk(a, start, end, (coef,)) if needs_disk(coef) else None
    if needs_disk(coef) and not disk:
        sys.exit(f"{a.coef} needs disk counters, which have no samples for node={a.node!r}")
    cycles = fetch_cycles(a, start, end) if needs_profile(coef) else None
    profile = Profile(coef.get("detect")) if needs_profile(coef) else None
    if needs_profile(coef) and not all(cycles):
        print(f"{a.coef}: no cycle counters for node={a.node!r}, so every step uses the "
              f"{profile.d['fallback']!r} profile", file=sys.stderr)

    with open(a.out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ts", "node", "zone", "pred_node_w", "pred_active_w", "groupname", "pred_pod_w"])
        n = 0
        # The first step only provides the previous sample (CONTRACT.md).
        for ts in range(start + a.step, end + 1, a.step):
            rows = at(coef, cpu, pods, ts, a.step, misses, disk, cycles, profile, pod_times)
            if rows is None:
                continue  # a gap: no row, and the scorer counts the miss
            for zone, (node, active, share) in rows.items():
                w.writerow([ts, a.node, zone, f"{node:g}", f"{active:g}", GROUP, json.dumps(share)])
            n += 1
    chosen = f", profile at the end: {profile.choice or profile.d['fallback']}" if profile else ""
    print(f"wrote {a.out} ({n} steps{chosen})", file=sys.stderr)


def metrics(a, rows):
    lab = lambda **kv: ",".join(f"{k}={json.dumps(v)}" for k, v in kv.items())
    out = ["# TYPE powermodel_node_watts gauge"]
    for zone, (node, _, _) in rows.items():
        out.append(f"powermodel_node_watts{{{lab(node_name=a.node, zone=zone, groupname=GROUP)}}} {node:.4f}")
    out.append("# TYPE powermodel_pod_watts gauge")
    for zone, (_, _, share) in rows.items():
        for pod, watts in share.items():
            ns, _, name = pod.partition("/")
            out.append(f"powermodel_pod_watts{{{lab(node_name=a.node, zone=zone, groupname=GROUP, pod_namespace=ns, pod_name=name)}}} {watts:.4f}")
    return "\n".join(out) + "\n"


def online(a):
    coef = load_coef(a.coef)
    # Built from the steps this process sees, never from Prometheus history.
    profile = Profile(coef.get("detect")) if needs_profile(coef) else None

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/metrics":
                return self.send_error(404)
            # The last completed step and the one before: the two samples a
            # /proc reader would hold in memory, nothing older.
            ts = int(time.time()) // a.step * a.step
            try:
                misses = fetch_misses(a, ts - a.step, ts) if needs_perf(coef) else None
                disk = fetch_disk(a, ts - a.step, ts, (coef,)) if needs_disk(coef) else None
                cycles = fetch_cycles(a, ts - a.step, ts) if needs_profile(coef) else None
                cpu, pods = fetch(a, ts - a.step, ts)
                pod_times = fetch_pod_times(a, ts - a.step, ts) if pods else {}
                rows = at(coef, cpu, pods, ts, a.step, misses, disk, cycles, profile, pod_times)
            except (OSError, RuntimeError) as e:
                return self.send_error(503, str(e))
            if rows is None:
                # Zero watts would be a number pretending to be an estimate.
                return self.send_error(503, f"missing, incomplete or reset CPU, perf or disk samples for node={a.node!r} at {ts}")
            body = metrics(a, rows).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    host, _, port = a.listen.rpartition(":")
    print(f"serving /metrics on {a.listen} as groupname={GROUP!r}", file=sys.stderr)
    HTTPServer((host, int(port)), Handler).serve_forever()


def env(flag, default=None):
    """CONTRACT.md: every flag can also be set as POWERMODEL_<FLAG>."""
    return os.environ.get("POWERMODEL_" + flag.upper().replace("-", "_"), default)


def main():
    ap = argparse.ArgumentParser()
    # CONTRACT.md flags.
    ap.add_argument("--mode", choices=["online", "offline"], default=env("mode", "online"))
    ap.add_argument("--prometheus", default=env("prometheus", "http://127.0.0.1:19090"))
    ap.add_argument("--node", default=env("node"))
    ap.add_argument("--step", type=int, default=env("step", "10"), help="whole seconds")
    ap.add_argument("--cpu-model", default=env("cpu-model", ""))
    ap.add_argument("--machine-type", default=env("machine-type", ""))
    ap.add_argument("--range", default=env("range"), help="RFC3339..RFC3339, offline only")
    # This example's extras.
    ap.add_argument("--out", default=env("out", "predictions.csv"))
    ap.add_argument("--coef", default=env("coef"),
                    help="coefficient file from train.py; default: picked from hardware.json by --cpu-model/--machine-type")
    ap.add_argument("--listen", default=env("listen", ":9270"))
    a = ap.parse_args()
    if not a.node:
        ap.error("--node is required")
    if a.step <= 0:
        ap.error("--step must be positive")
    if a.coef:
        why = "set with --coef / POWERMODEL_COEF"
    else:
        a.coef, why = select_coef(a.cpu_model, a.machine_type)
    print(f"hardware: cpu_model={a.cpu_model!r} machine_type={a.machine_type!r} -> "
          f"{os.path.basename(a.coef)} ({why})", file=sys.stderr)
    if a.mode == "offline":
        offline(a)
    else:
        online(a)


if __name__ == "__main__":
    main()
