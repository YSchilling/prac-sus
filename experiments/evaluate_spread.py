#!/usr/bin/env python3
"""Compare default-profile features with one added CPU-spread term.

Serve snapshots with tools/prom.sh, then pass repeatable --train/--test
DIR,NODE=URL arguments. Only --train data is fitted. Writes a JSON report
and experimental coefficients under --out-dir; never changes the defaults.
Requires the training .venv (numpy, scikit-learn).
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))  # powermodel, train, labdata
import argparse
import json
import re
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from sklearn.linear_model import LinearRegression

import powermodel as pm
import train


def timestamp(value):
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())


def load(spec):
    source, url = spec.split("=", 1)
    directory, node = source.rsplit(",", 1)
    path = Path(directory)
    start, end = map(timestamp, (path / "span.txt").read_text().strip().split(".."))
    cpu, _ = pm.fetch(SimpleNamespace(prometheus=url, node=node, step=10), start, end)
    truth = train.truth(path / "truth.csv", node)
    rows = []
    for ts in range(start + 10, end + 1, 10):
        x = pm.features(cpu.get(ts, {}), cpu.get(ts - 10, {}), 10)
        if x is not None and all((ts, z) in truth for z in train.ZONES):
            rows.append((ts, x, {z: truth[ts, z] for z in train.ZONES}))
    if not rows:
        raise ValueError(f"No usable samples: {spec}")
    return {"path": path, "node": node, "rows": rows, "expected": (end - start) // 10}


def fit(rows, spread):
    coef = {}
    for zone in train.ZONES:
        names = (*pm.ZONE_FEATURES[zone], *(("cpu_spread",) if spread else ()))
        model = LinearRegression().fit(
            [[x[n] for n in names] for _, x, _ in rows],
            [y[zone] for _, _, y in rows])
        coef[zone] = {"intercept": float(model.intercept_),
                      "weights": dict(zip(names, map(float, model.coef_)))}
    return coef


def score(rows, coef):
    out = {}
    for zone in train.ZONES:
        actual = np.array([y[zone] for _, _, y in rows])
        predicted = np.array([pm.predict(coef, x, {}, 0)[zone][0] for _, x, _ in rows])
        error = predicted - actual
        out[zone] = {"mae_w": float(np.mean(abs(error))),
                     "rmse_w": float(np.sqrt(np.mean(error ** 2))),
                     "bias_w": float(np.mean(error)),
                     "energy_error_pct": float(100 * error.sum() / actual.sum())}
    return out


def groups(dataset):
    yield "whole_snapshot", dataset["rows"]
    log = dataset["path"] / "logs" / "runs.log"
    if not log.exists():
        return
    starts = {}
    pattern = r"(\S+) round=(\d+) job=(\S+) (apply|complete)$"
    for line in log.read_text().splitlines():
        match = re.fullmatch(pattern, line)
        if not match:
            continue
        date, round_, job, action = match.groups()
        key = f"{job}/r{round_}"
        if action == "apply":
            starts[key] = timestamp(date)
        elif key in starts:
            rows = [r for r in dataset["rows"] if starts[key] <= r[0] <= timestamp(date)]
            if rows:
                yield key, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train", action="append", required=True, metavar="DIR,NODE=URL")
    parser.add_argument("--test", action="append", required=True, metavar="DIR,NODE=URL")
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    # Reject the same snapshot in both splits, including through path aliases.
    def paths(specs):
        return {Path(s.split("=", 1)[0].rsplit(",", 1)[0]).resolve() for s in specs}
    if paths(args.train) & paths(args.test):
        parser.error("Train and test snapshots must be disjoint")
    training = [load(s) for s in args.train]
    rows = [r for d in training for r in d["rows"]]
    models = {"baseline_refit": fit(rows, False), "spread": fit(rows, True),
              "baseline_saved": pm.load_coef(Path(__file__).resolve().parent.parent / "python" / "coef-default-profile.json")}
    report = {"definition": "Population standard deviation of per-logical-CPU execution fractions; each capped at 1",
              "step_seconds": 10, "awake_scale": pm.AWAKE_SCALE,
              "train": [{"snapshot": str(d["path"]), "node": d["node"],
                         "samples": len(d["rows"]), "expected": d["expected"]} for d in training],
              "coefficients": models, "test": []}
    for spec in args.test:
        d = load(spec)
        for group, samples in groups(d):
            result = {"snapshot": str(d["path"]), "node": d["node"], "group": group,
                      "samples": len(samples),
                      "scores": {name: score(samples, coef) for name, coef in models.items()}}
            if group == "whole_snapshot":
                result["expected"] = d["expected"]
            report["test"].append(result)
            print(f"{d['path'].name}/{group}: {len(samples)} samples; " + "; ".join(
                f"{z} {result['scores']['baseline_refit'][z]['mae_w']:.3f} -> "
                f"{result['scores']['spread'][z]['mae_w']:.3f} W MAE" for z in train.ZONES))
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    (args.out_dir / "coef-spread.json").write_text(json.dumps(models["spread"], indent=2) + "\n")


if __name__ == "__main__":
    main()
