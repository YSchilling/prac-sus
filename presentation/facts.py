"""Every number the presentation shows, computed from this repository.

A fact is a value, the text a slide shows for it and where it comes from. The
slides never type a number themselves (presentation/check.py enforces it).
Facts come in two groups:

- cheap: git history, the snapshot registry, committed result files and
  tables; recomputed on every build and by the unit test;
- lab: scored by replaying coefficient files on the snapshots (tools/prom.sh
  serves them), a few minutes; cached in presentation/facts.json with a hash
  of their inputs, recomputed when an input changes or with --refresh.
"""
import csv
import hashlib
import json
import math
import os
import re
import statistics
import subprocess
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [os.path.join(ROOT, "python"), os.path.join(ROOT, "tools"), os.path.join(ROOT, "experiments")]
import labdata  # noqa: E402
import powermodel as pm  # noqa: E402
import score  # noqa: E402

FACTS_FILE = os.path.join(HERE, "facts.json")
LAB = "node=sut-01,sut-02"                       # the lab SUTs, not the laptop
TEST = f"{LAB} role=test perf=yes tuning=default"  # the test set every model is replayed on
STEP = 10
# The model's history: every version of the coefficient file powermodel.py ran by default.
LINEAGE = ["python/coef.json", "python/coef-default-profile.json", "python/coef-perf.json", "python/coef-auto.json"]
PEOPLE = {"richardm1234": "Richard", "yschilling": "Yorick", "Yorick Schilling": "Yorick"}
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


class Facts:
    """{key: {"value", "text", "source"}}; f[key] is the text a slide shows."""

    def __init__(self, items=None):
        self.items = dict(items or {})

    def add(self, key, value, source, fmt="{:.2f}"):
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"fact {key} is {value}")
        text = fmt.format(value) if fmt else str(value)
        self.items[key] = {"value": value, "text": text.replace("-", "−") if re.match(r"^-\d", text) else text,
                           "source": source}

    def __getitem__(self, key):
        return self.items[key]["text"]

    def value(self, key):
        return self.items[key]["value"]


def sh(*cmd):
    return subprocess.run(cmd, cwd=ROOT, check=True, text=True, capture_output=True).stdout


def day(date):
    d = datetime.strptime(date, "%Y-%m-%d")
    return f"{d.day} {MONTHS[d.month - 1]}"


# ----------------------------------------------------------------------------- cheap facts

def git_facts(f):
    log = [line.split("\t") for line in sh("git", "log", "--format=%h\t%ad\t%an", "--date=short").splitlines()]
    ours = [(h, d, PEOPLE[a]) for h, d, a in log if a in PEOPLE]
    src = "git log (course student-kit commit left out)"
    f.add("commits", len(ours), src, "{}")
    for person in ("Richard", "Yorick"):
        f.add(f"commits_{person.lower()}", sum(p == person for *_, p in ours), src, "{}")
    f.add("first_commit", day(min(d for _, d, _ in ours)), src, None)
    f.add("last_commit", day(max(d for _, d, _ in ours)), src, None)
    versions = lineage()
    f.add("model_versions", len(versions), "git log -- " + " ".join(LINEAGE), "{}")
    loader = __import__("unittest").TestLoader()
    n = loader.discover(os.path.join(ROOT, "python")).countTestCases()
    f.add("unit_tests", n, "python -m unittest discover -s python", "{}")


def lineage():
    """[(hash, date, path)] for every commit that changed the default coefficient file."""
    out = []
    for block in sh("git", "log", "--reverse", "--format=@@%h %ad", "--date=short", "--name-only", "--", *LINEAGE).split("@@")[1:]:
        head, *paths = block.split()
        h, d = head, paths.pop(0)
        for p in LINEAGE[::-1]:  # the newest kind of file in that commit is the one that ran
            if p in paths:
                out.append((h, d, p))
                break
    return out


def data_facts(f):
    lab = [u for u in labdata.units(LAB) if u["role"] != "course"]
    snaps = {u["snapshot"] for u in lab}
    src = "snapshots/index.csv, logs/runs.log job windows"
    f.add("lab_snapshots", len(snaps), src, "{}")
    hours = sum(u["end"] - u["start"] for u in lab) / 3600
    f.add("lab_hours", hours, src + " (sum of job windows)", "{:.0f}")
    f.add("lab_jobs", len(lab), src, "{}")
    f.add("workloads", len({u["job"] for u in lab}), src, "{}")
    for role in ("train", "test", "locked"):
        f.add(f"steps_{role}", sum((u["end"] - u["start"]) // STEP for u in lab if u["role"] == role), src, "{:,}")
    f.add("cleanroom_jobs", sum(u["tuning"] == "clean-room" for u in lab), src, "{}")


def readme_table(path, heading):
    """Rows of the first markdown table after a heading, as lists of cells."""
    text = open(os.path.join(ROOT, path)).read()
    body = text[text.index(heading):]
    rows = []
    for line in body.splitlines()[1:]:
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if not set("".join(cells)) <= set("-: "):
                rows.append(cells)
        elif rows:
            break
    return rows


def number(cell):
    return float(re.search(r"[−+-]?\d+(?:\.\d+)?", cell).group(0).replace("−", "-"))


def result_facts(f):
    # Yorick's per-pod split against Kepler, as committed with its evaluation.
    src = "python/README.md, Pod attribution table (Yorick, 1 Dec)"
    for cells in readme_table("python/README.md", "## Pod attribution")[1:]:
        key = {"Package MAE": "pod_pkg_mae", "DRAM MAE": "pod_dram_mae", "Package energy error": "pod_pkg_energy",
               "DRAM energy error": "pod_dram_energy"}.get(cells[0])
        if key:
            f.add(key, number(cells[2]), src, "{:.2f}" if "mae" in key else "{:+.1f}")
            f.add(key + "_before", number(cells[1]), src, "{:.2f}" if "mae" in key else "{:+.1f}")
        if cells[0].startswith("Steps exceeding"):
            f.add("pod_over_before", number(cells[1]), src, "{:.0f}")
            f.add("pod_over_after", number(cells[2]), src, "{:.0f}")
    # Sampling rates: python/README.md, scored against window-averaged RAPL on 13 Dec.
    src = "python/README.md, Sampling rates table (13 Dec)"
    for cells in readme_table("python/README.md", "## Sampling rates")[1:]:
        s = int(number(cells[0]))
        f.add(f"sampling_{s}_step", s, src, "{}")
        f.add(f"sampling_{s}_pkg", number(cells[1]), src)
        f.add(f"sampling_{s}_dram", number(cells[2]), src)
        f.add(f"sampling_{s}_pkg_energy", number(cells[3]), src, "{:+.1f}")
    # Hotel Reservation blind test: the archived predictions against RAPL.
    hotel = "snapshots/lab-1201-hotel"
    truth = {(int(r["ts"]), r["zone"]): float(r["value"]) for r in csv.DictReader(open(os.path.join(ROOT, hotel, "truth-rapl.csv")))}
    pairs = defaultdict(list)
    for r in csv.DictReader(open(os.path.join(ROOT, hotel, "blind-predictions.csv"))):
        k = (int(r["ts"]), r["zone"])
        if k in truth:
            pairs[r["zone"]].append((float(r["pred_node_w"]), truth[k]))
    src = f"{hotel}/blind-predictions.csv vs truth-rapl.csv, tools/score.py metrics"
    for zone, ps in pairs.items():
        n, mae, _, mape, energy = score.metrics(ps)
        f.add(f"hotel_{zone}_mae", mae, src)
        f.add(f"hotel_{zone}_energy", energy, src, "{:+.1f}")
        f.add("hotel_steps", n, src, "{}")
    # Kepler staleness: how often Kepler repeated its last value, before and after the fix.
    for key, snap in (("before", "lab-1117-sut02-perf"), ("after", "lab-1201-kepler10")):
        k, r = kepler_vs_rapl(snap)
        src = f"snapshots/{snap}/truth.csv vs truth-rapl.csv (package)"
        f.add(f"kepler_{key}_repeat", 100 * k, src, "{:.0f}")
        f.add(f"kepler_{key}_mae", r, src)
    f.add("kepler_scrape_s", STEP, "kube-prometheus-stack scrape interval (10 s grid in every truth.csv)", "{}")


def kepler_vs_rapl(snap):
    """(share of steps where Kepler package repeats its previous value, MAE Kepler vs RAPL)."""
    node = json.load(open(os.path.join(ROOT, "snapshots", snap, "run.json")))["node"]
    kep = {ts: w for (ts, z), w in labdata.truth(snap, node, "kepler").items() if z == "package"}
    rap = {ts: w for (ts, z), w in labdata.truth(snap, node, "rapl").items() if z == "package"}
    ts = sorted(set(kep) & set(rap))
    repeats = sum(1 for a, b in zip(ts, ts[1:]) if b - a == STEP and kep[a] == kep[b])
    return repeats / (len(ts) - 1), sum(abs(kep[t] - rap[t]) for t in ts) / len(ts)


def requirement_facts(f):
    """The course's requirements and dates, read from its kickoff slides; Kepler's staleness from our run script."""
    course = json.load(open(os.path.join(HERE, "course.json")))
    pdf = os.path.join(ROOT, course["pdf"])
    kick = re.sub(r"\s+", " ", sh("pdftotext", "-layout", pdf, "-")) if os.path.exists(pdf) else None
    for key, item in course.items():
        if not isinstance(item, dict):
            continue
        if kick is not None and "pdf_text" in item and item["pdf_text"] not in kick:
            raise ValueError(f"presentation/course.json {key}: {item['pdf_text']!r} is not in {course['pdf']}")
        src = item.get("source") or f"{course['pdf']}: \"{item['pdf_text']}\"" + (" (checked)" if kick else "")
        f.add(key, item["value"], src, "{}" if isinstance(item["value"], int) else None)
    rep = open(os.path.join(ROOT, "tools", "lab_repeat.sh")).read()
    src = "tools/lab_repeat.sh (Kepler staleness: the lab addon's value and ours)"
    f.add("kepler_stale_lab_s", int(re.search(r"addon ships\n# (\d+)s", rep).group(1)), src, "{}")
    f.add("kepler_stale_ours_s", int(re.search(r"monitor.staleness (\d+)s", rep).group(1)), src, "{}")
    f.add("kepler_cadence_s", int(re.search(r"changed only every (\d+) s", rep).group(1)), src, "{}")
    coef = pm.load_coef(os.path.join(ROOT, "python", "coef-auto.json"))["profiles"]["default"]
    src = "python/coef-auto.json, default profile"
    for zone, c in coef.items():
        f.add(f"coef_{zone}_intercept", c["intercept"], src, "{:.1f}")
        for n, w in c["weights"].items():
            f.add(f"coef_{zone}_{n}", w, src, "{:.1f}")
        if "awake_scale" in c:
            f.add(f"coef_{zone}_awake_scale", c["awake_scale"], src, "{:g}")
    f.add("coef_package_awake_scale", pm.AWAKE_SCALE, "powermodel.AWAKE_SCALE", "{:g}")


def cheap(f):
    requirement_facts(f)
    git_facts(f)
    data_facts(f)
    result_facts(f)
    hardware = json.load(open(os.path.join(ROOT, "python", "hardware.json")))
    f.add("hardware_entries", len(hardware["machines"]), "python/hardware.json", "{}")
    cal = calibration_from_readme()
    for k, v in cal.items():
        f.add(k, v, "experiments/README.md, How much data on new hardware (15 Dec)", "{}" if isinstance(v, int) else "{:.2f}")


def calibration_from_readme():
    out = {}
    target = None
    for cells in readme_table("experiments/README.md", "## How much data on new hardware")[1:]:
        if cells[0]:
            target = "cr" if cells[0].startswith("clean-room") else "def"
        minutes = cells[1].split()[0]
        if minutes.isdigit():
            out[f"cal_minutes_{minutes}"] = int(minutes)
        if minutes.isdigit() or minutes == "all":
            pkg, dram = (number(x) for x in cells[5].split("/"))
            out[f"cal_{target}_{minutes}_refit_pkg"] = pkg
            if cells[2]:
                out[f"cal_{target}_none_pkg"] = number(cells[2].split("/")[0])
            if cells[4]:
                out[f"cal_{target}_{minutes}_scale_pkg"] = number(cells[4].split("/")[0])
    return out


# ----------------------------------------------------------------------------- lab facts

def git_coef(commit, path):
    return json.loads(sh("git", "show", f"{commit}:{path}"))


def lab_inputs():
    """Hash of everything the lab facts read: change one and they are recomputed."""
    paths = ["python/powermodel.py", "python/labdata.py", "python/train.py", "tools/lab_eval.py", "tools/score.py",
             "presentation/facts.py", "snapshots/index.csv"]
    paths += sorted(os.path.relpath(os.path.join(dp, n), ROOT) for dp, _, ns in os.walk(os.path.join(ROOT, "python"))
                    for n in ns if n.startswith("coef") and n.endswith(".json"))
    for snap in sorted(os.listdir(labdata.SNAPSHOTS)):
        for name in ("span.txt", "truth-rapl.csv", "windows.csv", "logs/runs.log"):
            p = os.path.join("snapshots", snap, name)
            if os.path.exists(os.path.join(ROOT, p)):
                paths.append(p)
    h = hashlib.sha256()
    for p in paths:
        h.update(p.encode())
        with open(os.path.join(ROOT, p), "rb") as fh:
            h.update(hashlib.sha256(fh.read()).digest())
    h.update(sh("git", "log", "--format=%h", "--", *LINEAGE).encode())
    return h.hexdigest()


def ghz_features(a, lo, hi):
    """{ts: mean core GHz} for the first model, which read CPU frequency (a VM cannot)."""
    freq = pm.query_range(a.prometheus, f'node_cpu_scaling_frequency_hertz{{node="{a.node}"}}', lo, hi, a.step)
    return {ts: sum(v.values()) / len(v) / 1e9 for ts, v in freq.items() if v}


def replay_ghz(coef, u, url):
    """Predictions of the first model (ratio, ratio over half, GHz), on today's data."""
    a = SimpleNamespace(prometheus=url, node=u["node"], step=STEP)
    steps = labdata.grid(u["snapshot"], u["start"], u["end"], STEP)
    cpu, _ = pm.fetch(a, steps.start - STEP, u["end"])
    ghz = ghz_features(a, steps.start - STEP, u["end"])
    out = {}
    for ts in steps:
        x = pm.features(cpu.get(ts, {}), cpu.get(ts - STEP, {}), STEP)
        g = ghz.get(ts) or ghz.get(ts - STEP)
        if x is None or g is None:
            continue
        x = {**x, "ratio_over_half": max(x["ratio"] - 0.5, 0.0), "ghz": g}
        for zone, c in coef.items():
            out[(ts, zone)] = max(c["intercept"] + sum(w * x[n] for n, w in c["weights"].items()), 0.0)
    return out


def score_units(units, urls, coefs, phase=None):
    """{name: {zone: (n, mae, rmse, mape, energy)}} pooled over units (optionally one phase prefix),
    plus per-unit results for the current model."""
    import lab_eval
    pooled = defaultdict(lambda: defaultdict(list))
    per_unit = []
    for u in units:
        y = labdata.truth(u["snapshot"], u["node"], "rapl")
        ghz = {n: c for n, c in coefs.items() if any("ghz" in z.get("weights", {}) for z in c.values() if isinstance(z, dict))}
        preds = lab_eval.predict_unit(u, urls[u["snapshot"]], {n: c for n, c in coefs.items() if n not in ghz}, STEP)
        for n, c in ghz.items():
            preds[n] = replay_ghz(c, u, urls[u["snapshot"]])
        windows = lab_eval.phase_windows(u["snapshot"], u["node"]).get((u["job"], u["round"]), []) if phase else None
        for name, p in preds.items():
            for (ts, zone), w in p.items():
                if (ts, zone) not in y:
                    continue
                if windows is not None and not any(ph.startswith(phase) and lo <= ts <= hi for ph, lo, hi in windows):
                    continue
                pooled[name][zone].append((w, y[(ts, zone)]))
        per_unit.append((u, preds, y))
    return {n: {z: score.metrics(ps) for z, ps in zs.items() if ps} for n, zs in pooled.items()}, per_unit


def profile_accuracy(units, urls, detect):
    """Share of job steps where powermodel.Profile picks the unit's real tuning."""
    right = total = 0
    for snap, node in dict.fromkeys((u["snapshot"], u["node"]) for u in units):
        a = SimpleNamespace(prometheus=urls[snap], node=node, step=STEP)
        lo, hi = labdata.span(snap)
        cpu, _ = pm.fetch(a, lo, hi)
        cycles = pm.fetch_cycles(a, lo, hi)
        mine = [u for u in units if u["snapshot"] == snap and u["node"] == node]
        prof = pm.Profile(detect)
        for ts in labdata.grid(snap, lo + STEP, hi, STEP):
            x = pm.features(cpu.get(ts, {}), cpu.get(ts - STEP, {}), STEP)
            if x is None:
                continue
            choice = prof.update(ts, x["ratio"], pm.cycles_ratio(cycles, ts, STEP))
            for u in mine:
                if u["start"] <= ts <= u["end"]:
                    total += 1
                    right += choice == u["tuning"]
    return 100 * right / total, total


def cycle_ratios(units, urls):
    """{tuning: [cycles per reference cycle]} over loaded steps (CPU >= 10 %)."""
    out = defaultdict(list)
    for snap, node in dict.fromkeys((u["snapshot"], u["node"]) for u in units):
        a = SimpleNamespace(prometheus=urls[snap], node=node, step=STEP)
        lo, hi = labdata.span(snap)
        cpu, _ = pm.fetch(a, lo, hi)
        cycles = pm.fetch_cycles(a, lo, hi)
        for u in units:
            if (u["snapshot"], u["node"]) != (snap, node):
                continue
            for ts in labdata.grid(snap, u["start"], u["end"], STEP):
                x = pm.features(cpu.get(ts, {}), cpu.get(ts - STEP, {}), STEP)
                q = pm.cycles_ratio(cycles, ts, STEP)
                if x is not None and q is not None and x["ratio"] >= 0.10:
                    out[u["tuning"]].append(q)
    return out


def phase_power(units, phase):
    """{tuning: median RAPL package watts in one cpu-bound phase}."""
    import lab_eval
    out = defaultdict(list)
    for u in units:
        if u["job"] != "cpu-bound":
            continue
        y = labdata.truth(u["snapshot"], u["node"], "rapl")
        for ph, lo, hi in lab_eval.phase_windows(u["snapshot"], u["node"]).get((u["job"], u["round"]), []):
            if ph == phase:
                out[u["tuning"]] += [w for (ts, z), w in y.items() if z == "package" and lo <= ts <= hi]
    return {t: statistics.median(ws) for t, ws in out.items() if ws}


def latency(url, snap, node):
    """Milliseconds for one online step: query the last two samples of every input, then predict."""
    coef = pm.load_coef(os.path.join(ROOT, "python", "coef-auto.json"))
    a = SimpleNamespace(prometheus=url, node=node, step=STEP)
    lo, hi = labdata.span(snap)
    times = []
    for ts in list(labdata.grid(snap, lo + 300, hi, STEP))[::10][:30]:
        t0 = time.perf_counter()
        cpu, pods = pm.fetch(a, ts - STEP, ts)
        misses = pm.fetch_misses(a, ts - STEP, ts)
        disk = pm.fetch_disk(a, ts - STEP, ts, [coef])
        cycles = pm.fetch_cycles(a, ts - STEP, ts)
        pm.at(coef, cpu, pods, ts, STEP, misses, disk, cycles, pm.Profile(coef.get("detect")))
        times.append(1000 * (time.perf_counter() - t0))
    return statistics.median(times), max(times)


def lab(f, log=print):
    test = labdata.units(TEST)
    lab_perf = [u for u in labdata.units(f"{LAB} perf=yes") if u["role"] != "locked"]
    cr_test = labdata.units(f"{LAB} role=test perf=yes tuning=clean-room")
    laptop = labdata.units("node=power-kind-worker role=test")
    zeus = labdata.units("node=sut-zeus role=test")
    snaps = {u["snapshot"] for u in test + lab_perf + cr_test + laptop + zeus}
    log(f"serving {len(snaps)} snapshots")
    with labdata.serve(sorted(snaps)) as urls:
        # 1. Every version of the model, replayed on today's test set.
        versions = lineage()
        coefs = {f"{h} {d}": git_coef(h, p) for h, d, p in versions}
        log(f"replaying {len(coefs)} model versions on {len(test)} test jobs")
        res, per_unit = score_units(test, urls, coefs)
        for i, (h, d, p) in enumerate(versions):
            r = res[f"{h} {d}"]
            src = f"git show {h}:{p}, replayed with tools/lab_eval.py on {TEST} against RAPL"
            f.add(f"v{i}_label", f"{day(d)}", src, None)
            f.add(f"v{i}_hash", h, src, None)
            for zone in ("package", "dram"):
                f.add(f"v{i}_{zone}_mae", r[zone][1], src)
        f.add("test_steps", res[f"{versions[-1][0]} {versions[-1][1]}"]["package"][0], f"tools/lab_eval.py, {TEST}", "{:,}")
        last = res[f"{versions[-1][0]} {versions[-1][1]}"]
        src = f"python/coef-auto.json on {TEST} against RAPL (tools/lab_eval.py)"
        for zone in ("package", "dram"):
            n, mae, rmse, mape, energy = last[zone]
            f.add(f"now_{zone}_mae", mae, src)
            f.add(f"now_{zone}_mape", mape, src, "{:.0f}")
            f.add(f"now_{zone}_energy", energy, src, "{:+.1f}")
        first = res[f"{versions[0][0]} {versions[0][1]}"]
        cpu_only = res[f"{versions[1][0]} {versions[1][1]}"]
        f.add("cpu_only_package_mae", cpu_only["package"][1], f"git show {versions[1][0]}, replayed")
        f.add("cpu_only_dram_mae", cpu_only["dram"][1], f"git show {versions[1][0]}, replayed")
        f.add("first_package_mae", first["package"][1], f"git show {versions[0][0]}, replayed")
        f.add("improvement_package", cpu_only["package"][1] / last["package"][1], "cpu-only MAE / current MAE", "{:.1f}")
        f.add("improvement_dram", cpu_only["dram"][1] / last["dram"][1], "cpu-only MAE / current MAE", "{:.1f}")
        # Per workload and per machine, for the current model.
        name = f"{versions[-1][0]} {versions[-1][1]}"
        by = defaultdict(lambda: defaultdict(list))
        for u, preds, y in per_unit:
            for (ts, zone), w in preds[name].items():
                if (ts, zone) in y:
                    by[("job", u["job"])][zone].append((w, y[(ts, zone)]))
                    by[("node", u["node"])][zone].append((w, y[(ts, zone)]))
        for (kind, key), zs in by.items():
            for zone, ps in zs.items():
                k = f"{kind}_{key.replace('-', '_')}_{zone}"
                f.add(k + "_mae", score.metrics(ps)[1], src)
                f.add(k + "_energy", score.metrics(ps)[4], src, "{:+.1f}")
        # 2. Idle and light load, before and after the disk input (1 Dec).
        before, after = "7c36af1", "1acd424"
        two = {before: git_coef(before, "python/coef-perf.json"), after: git_coef(after, "python/coef-perf.json")}
        log("scoring idle phases before and after the disk input")
        idle, _ = score_units(test, urls, two, phase="idle")
        for k, h in (("before", before), ("after", after)):
            f.add(f"idle_{k}_package", idle[h]["package"][1], f"git show {h}:python/coef-perf.json on idle phases of {TEST}")
        light = [u for u in test if u["job"] == "sqlite-app"]
        sq, _ = score_units(light, urls, two)
        for k, h in (("before", before), ("after", after)):
            f.add(f"sqlite_{k}_package", sq[h]["package"][1], f"git show {h}:python/coef-perf.json on sqlite-app test jobs")
        f.add("disk_commit", after, "git log", None)
        # 3. Tuning profiles: power gap, cycle ratios, detection before and after the fix.
        log("tuning profiles")
        for ph, key in (("idle", "idle"), ("level100", "full")):
            pw = phase_power(lab_perf, ph)
            src = f"truth-rapl.csv, cpu-bound phase {ph}, {LAB} perf=yes (median)"
            f.add(f"tuning_{key}_default", pw["default"], src, "{:.0f}")
            f.add(f"tuning_{key}_cleanroom", pw["clean-room"], src, "{:.0f}")
            f.add(f"tuning_{key}_gap", abs(pw["clean-room"] - pw["default"]), src, "{:.0f}")
        q = cycle_ratios(lab_perf, urls)
        src = "node_perf_cpucycles_total / node_perf_ref_cpucycles_total, steps with CPU >= 10 %"
        f.add("cycles_default", statistics.median(q["default"]), src)
        f.add("cycles_cleanroom", statistics.median(q["clean-room"]), src)
        f.add("cycles_default_low", min(q["default"]), src)
        old = {"min_ratio": 0.05, "threshold": 0.88}
        for key, detect in (("old", old), ("new", None)):
            acc, n = profile_accuracy(lab_perf, urls, detect)
            d = {**pm.PROFILE_DETECT, **(detect or {})}
            src = f"powermodel.Profile replayed on {LAB} perf=yes (train+test) with min_ratio {d['min_ratio']}, threshold {d['threshold']}"
            f.add(f"detect_{key}_acc", acc, src, "{:.1f}")
            f.add(f"detect_{key}_threshold", d["threshold"], src)
            f.add(f"detect_{key}_minload", 100 * d["min_ratio"], src, "{:.0f}")
        f.add("detect_window_s", pm.PROFILE_DETECT["window_s"], "powermodel.PROFILE_DETECT", "{}")
        f.add("detect_steps", n, "steps scored for detection", "{:,}")
        res_cr, _ = score_units(cr_test, urls, {"auto": pm.load_coef(os.path.join(ROOT, "python", "coef-auto.json"))})
        for zone in ("package", "dram"):
            f.add(f"cr_{zone}_mae", res_cr["auto"][zone][1], f"python/coef-auto.json on {LAB} role=test perf=yes tuning=clean-room")
        # 4. The laptop: our models against its own.
        log("laptop")
        lap = {n: pm.load_coef(os.path.join(ROOT, "python", f"{n}.json")) for n in ("coef-laptop", "coef-perf", "coef-portable-disk")}
        res_l, _ = score_units(laptop, urls, lap)
        for n, k in (("coef-laptop", "own"), ("coef-perf", "xeon"), ("coef-portable-disk", "fallback")):
            src = f"python/{n}.json on laptop-1215-test against RAPL"
            f.add(f"laptop_{k}_mae", res_l[n]["package"][1], src)
            f.add(f"laptop_{k}_energy", res_l[n]["package"][4], src, "{:+.0f}" if k != "own" else "{:+.1f}")
        # Yorick's server outside the lab (i7-8700), test data only: how far our models are off there.
        res_z, _ = score_units(zeus, urls, {n: lap[n] for n in ("coef-perf", "coef-portable-disk")})
        for n, k in (("coef-perf", "xeon"), ("coef-portable-disk", "fallback")):
            src = f"python/{n}.json on zeus-1215 (i7-8700, role test) against RAPL"
            for zone in ("package", "dram"):
                if zone in res_z[n]:
                    f.add(f"zeus_{k}_{zone}_mae", res_z[n][zone][1], src)
            f.add(f"zeus_{k}_energy", res_z[n]["package"][4], src, "{:+.0f}")
        mins = sum(u["end"] - u["start"] for u in labdata.units("node=power-kind-worker role=train")) / 60
        f.add("laptop_train_min", mins, "snapshots/laptop-1215-train job windows", "{:.0f}")
        # 6. Online: one step as the DaemonSet runs it.
        med, worst = latency(urls["lab-1213-v4"], "lab-1213-v4", "sut-02")
        src = "presentation/facts.py latency(): fetch + predict per step on a served snapshot, this laptop"
        f.add("latency_median_ms", med, src, "{:.0f}")
        f.add("latency_max_ms", worst, src, "{:.0f}")

    # 7. Training time (requirement), and that it reproduces the committed file; after serving,
    # since train.py serves the same snapshots and Prometheus locks them.
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "coef-perf.json")
        t0 = time.perf_counter()
        subprocess.run([sys.executable, os.path.join(ROOT, "python", "train.py"), "--select",
                        f"{LAB} tuning=default perf=yes role=train", "--perf", "--disk", "--truth", "rapl",
                        "--awake-scale", "dram=0.009", "--holdout", "job", "--out", out],
                       cwd=ROOT, check=True, capture_output=True)
        src = "python/train.py for coef-perf.json as in make models, timed on this laptop"
        f.add("train_seconds", time.perf_counter() - t0, src, "{:.0f}")
        same = open(out).read() == open(os.path.join(ROOT, "python", "coef-perf.json")).read()
        f.add("train_reproduces", "byte for byte" if same else "NOT identical", src, None)

def stored():
    return json.load(open(FACTS_FILE)) if os.path.exists(FACTS_FILE) else {}


def load():
    """Facts as the last build saw them: cheap ones recomputed, lab ones as stored (no lab run)."""
    f = Facts()
    cheap(f)
    f.items.update(stored().get("lab", {}))
    return f


def build(refresh=False, log=print):
    """All facts; the lab ones from facts.json unless an input changed (or refresh)."""
    f = Facts()
    cheap(f)
    saved = stored()
    h = lab_inputs()
    if not refresh and saved.get("lab_inputs") == h:
        f.items.update(saved["lab"])
        return f
    log("lab facts are stale or missing: recomputing (about two minutes)")
    g = Facts()
    lab(g, log)
    f.items.update(g.items)
    with open(FACTS_FILE, "w") as fh:
        json.dump({"lab_inputs": h, "lab": g.items}, fh, indent=1, sort_keys=True, ensure_ascii=False)
        fh.write("\n")
    return f
