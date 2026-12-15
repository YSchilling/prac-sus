#!/usr/bin/env python3
"""How little data does a model need on new hardware?

Stand-in for new hardware: the other tuning profile, whose power curve
differs as much as another machine's would (clean-room idle package about
33 W against 16 W, DRAM without self-refresh). The source model is the
other profile's coefficient file; calibration data is the first K minutes
of every training job on the target, from one node only (the 5 Jan slot is
one machine); scoring is on the target's test data, against RAPL.

    .venv/bin/python experiments/calibrate_new_hardware.py --target clean-room
    .venv/bin/python experiments/calibrate_new_hardware.py --target default

Methods, fewest fitted numbers first:
  none   the source model as it is
  shift  source + mean residual (1 number per zone)
  scale  a + b * source prediction (2 per zone)
  refit  every coefficient refitted, same inputs as the source (4-5 per zone)
Requires the training .venv (numpy, scikit-learn).
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))  # powermodel, train, labdata
import argparse

import numpy as np
from sklearn.linear_model import LinearRegression

import powermodel as pm
import train

PYTHON = Path(__file__).resolve().parent.parent / "python"
SOURCE = {"clean-room": PYTHON / "coef-perf.json", "default": PYTHON / "coef-perf-cleanroom.json"}


def inputs(c, x):
    xz = {**x, "awake": pm.awake(x["ratio"], c["awake_scale"])} if "awake_scale" in c else x
    return [xz[f] for f in c["weights"]]


def predict(c, rows):
    X = np.array([inputs(c, x) for x, _ in rows])
    return np.maximum(c["intercept"] + X @ np.array(list(c["weights"].values())), 0.0)


def calibrate(method, c, cal, zone):
    """A function rows -> watts for one zone, fitted on cal."""
    y = np.array([l[zone] for _, l in cal])
    src = predict(c, cal)
    if method == "none":
        return lambda rows: predict(c, rows)
    if method == "shift":
        d = float(np.mean(y - src))
        return lambda rows: np.maximum(predict(c, rows) + d, 0.0)
    if method == "scale":
        m = LinearRegression().fit(src.reshape(-1, 1), y)
        return lambda rows: np.maximum(m.predict(predict(c, rows).reshape(-1, 1)), 0.0)
    m = LinearRegression().fit(np.array([inputs(c, x) for x, _ in cal]), y)
    return lambda rows: np.maximum(m.predict(np.array([inputs(c, x) for x, _ in rows])), 0.0)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target", choices=list(SOURCE), default="clean-room")
    ap.add_argument("--cal-node", default="sut-02", help="node the calibration data comes from")
    ap.add_argument("--minutes", default="1,2,5,10,0", help="per job; 0 = all of it")
    ap.add_argument("--step", type=int, default=10)
    a = ap.parse_args()

    coef = pm.load_coef(str(SOURCE[a.target]))
    sel = f"tuning={a.target} perf=yes"
    pool = train.from_registry(f"{sel} role=train node={a.cal_node}", "job", a.step, True, "rapl", True)
    test = [r for rs in train.from_registry(f"{sel} role=test", "snapshot", a.step, True, "rapl", True).values()
            for r in rs]
    print(f"\ntarget {a.target}, source {SOURCE[a.target].name}; calibration on {a.cal_node}: "
          + ", ".join(f"{g} {len(rs) * a.step // 60} min" for (g, _), rs in pool.items())
          + f"; test {len(test)} steps (both nodes)\n")
    print(f"{'min/job':>8} {'cal min':>8}  " + "  ".join(f"{m:>15}" for m in ("none", "shift", "scale", "refit")))
    print(f"{'':>8} {'':>8}  " + "  ".join(f"{'pkg / dram W':>15}" for _ in range(4)))
    for k in (int(v) for v in a.minutes.split(",")):
        n = k * 60 // a.step
        cal = [r for rs in pool.values() for r in (rs[:n] if n else rs)]
        cells = []
        for method in ("none", "shift", "scale", "refit"):
            mae = [float(np.mean(np.abs(calibrate(method, coef[z], cal, z)(test) - np.array([l[z] for _, l in test]))))
                   for z in train.ZONES]
            cells.append(f"{mae[0]:6.2f} / {mae[1]:5.2f}")
        print(f"{k or 'all':>8} {len(cal) * a.step // 60:>8}  " + "  ".join(f"{c:>15}" for c in cells))


if __name__ == "__main__":
    main()
