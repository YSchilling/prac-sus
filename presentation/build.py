#!/usr/bin/env python3
"""Build the 12 Jan presentation from the repository: make slides.

    .venv/bin/python presentation/build.py          # writes presentation/html/index.html

An HTML deck on the html-ppt skill's presenter-mode-reveal template
(github.com/lewislulu/html-ppt-skill, MIT; its runtime, base CSS and themes are
copied to presentation/html/assets/). Open index.html in a browser: arrows
navigate, S opens the presenter window with notes and timer, T cycles the
themes, F is fullscreen, O the overview. Charts are inline SVG, so the deck
needs no network.

Every number on a slide is a fact from presentation/facts.py (computed from
snapshots, coefficient files, git history and committed results); this file
types none (presentation/check.py fails if it does).
"""
import argparse
import html
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import facts as factsmod  # noqa: E402

OUT = os.path.join(HERE, "html", "index.html")
AUTHORS = "Richard Mayer, Yorick Schilling"
COURSE = "Praktikum Sustainable Software"
REPO = "github.com/YSchilling/prac-sus"
THEMES = "tum,corporate-clean,minimal-white,academic-paper,tokyo-night"
# Seconds per main slide, in order; check.py wants their sum within the talk's slot.
TIMES = [30, 60, 75, 60, 60, 75, 60, 75, 60, 75, 60, 45, 10]
# Chart geometry (SVG user units), not slide text.
CHART_W, CHART_H, PAD_L, PAD_B, PAD_T = 1000, 440, 40, 56, 40
LABEL_W = 300


def esc(text):
    return html.escape(text, quote=False)


def points(items, small=False):
    """A list; an item starting with '!' is bold."""
    out = []
    for item in items:
        text = esc(item.lstrip("!"))
        out.append(f"<li><b>{text}</b></li>" if item.startswith("!") else f"<li>{text}</li>")
    return f'<ul class="points{" small" if small else ""}">' + "".join(out) + "</ul>"


def table(rows, highlight=()):
    num = ' class="num"'
    hl = ' class="hl"'
    head = "".join(f"<th{num if j else ''}>{esc(c)}</th>" for j, c in enumerate(rows[0]))
    body = "".join(
        f"<tr{hl if i in highlight else ''}>"
        + "".join(f"<td{num if j else ''}>{esc(c)}</td>" for j, c in enumerate(r)) + "</tr>"
        for i, r in enumerate(rows[1:], 1))
    return f'<table class="t"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def flow(boxes):
    """[(title, subtitle, style)] left to right with arrows; style '', 'soft' or 'deep'."""
    parts = []
    for i, (title, sub, style) in enumerate(boxes):
        if i:
            parts.append('<div class="arrow">→</div>')
        parts.append(f'<div class="box {style}"><b>{esc(title)}</b><span>{esc(sub)}</span></div>')
    return '<div class="flow">' + "".join(parts) + "</div>"


def legend(names):
    """HTML above the chart, so it wraps instead of overlapping at any font size."""
    return '<div class="legend">' + "".join(
        f'<span><i class="sw s{i}"></i>{esc(name)}</span>' for i, name in enumerate(names)) + "</div>"


def bar_chart(f, categories, series, unit=""):
    """Grouped columns; series: [(name, [fact keys])]. Value labels are the facts' texts; no axis numbers."""
    vals = [[f.value(k) for k in keys] for _, keys in series]
    top = max(max(v) for v in vals) * 1.15
    plot_h = CHART_H - PAD_B - PAD_T
    group = (CHART_W - PAD_L) / len(categories)
    bw = group * 0.7 / len(series)
    out = [legend([n for n, _ in series]), f'<svg class="chart" viewBox="0 0 {CHART_W} {CHART_H}" role="img">',
           f'<line class="axis" x1="{PAD_L}" y1="{CHART_H - PAD_B}" x2="{CHART_W}" y2="{CHART_H - PAD_B}"/>']
    for c, cat in enumerate(categories):
        x0 = PAD_L + c * group + group * 0.15
        for s, (_, keys) in enumerate(series):
            val = f.value(keys[c])
            h = plot_h * val / top
            x, y = x0 + s * bw, CHART_H - PAD_B - h
            out.append(f'<rect class="s{s}" data-value="{val!r}" x="{x:.1f}" y="{y:.1f}" width="{bw * 0.92:.1f}" '
                       f'height="{h:.1f}" rx="3"/><text class="val" x="{x + bw * 0.46:.1f}" y="{y - 8:.1f}" '
                       f'text-anchor="middle">{esc(f[keys[c]])}{unit}</text>')
        out.append(f'<text x="{PAD_L + c * group + group / 2:.1f}" y="{CHART_H - PAD_B + 32}" '
                   f'text-anchor="middle">{esc(cat)}</text>')
    return '<div class="chartbox">' + "".join(out) + "</svg></div>"


def hbar_chart(f, categories, keys, colors, unit=""):
    """One horizontal bar per category: label left, value right; colors are series classes (0-2)."""
    vals = [f.value(k) for k in keys]
    top = max(vals) * 1.15
    row = (CHART_H - 10) / len(categories)
    width = CHART_W - LABEL_W - 20
    out = [f'<svg class="chart" viewBox="0 0 {CHART_W} {CHART_H}" role="img">',
           f'<line class="axis" x1="{LABEL_W}" y1="0" x2="{LABEL_W}" y2="{CHART_H}"/>']
    for i, (cat, k, color) in enumerate(zip(categories, keys, colors)):
        val = f.value(k)
        y = i * row + row * 0.2
        w = width * val / top
        out.append(f'<text x="{LABEL_W - 12}" y="{y + row * 0.38:.1f}" text-anchor="end">{esc(cat)}</text>'
                   f'<rect class="s{color}" data-value="{val!r}" x="{LABEL_W}" y="{y:.1f}" width="{w:.1f}" '
                   f'height="{row * 0.55:.1f}" rx="3"/>'
                   f'<text class="val" x="{LABEL_W + w + 10:.1f}" y="{y + row * 0.38:.1f}">{esc(f[k])}{unit}</text>')
    return '<div class="chartbox">' + "".join(out) + "</svg></div>"


def line_chart(f, categories, series, unit=""):
    vals = [[f.value(k) for k in keys] for _, keys in series]
    top = max(max(v) for v in vals) * 1.15
    plot_h = CHART_H - PAD_B - PAD_T
    left = PAD_L + 50
    step = (CHART_W - left - 70) / max(1, len(categories) - 1)
    out = [legend([n for n, _ in series]), f'<svg class="chart" viewBox="0 0 {CHART_W} {CHART_H}" role="img">',
           f'<line class="axis" x1="{PAD_L}" y1="{CHART_H - PAD_B}" x2="{CHART_W}" y2="{CHART_H - PAD_B}"/>']
    for c, cat in enumerate(categories):
        out.append(f'<text x="{left + c * step:.1f}" y="{CHART_H - PAD_B + 32}" text-anchor="middle">{esc(cat)}</text>')
    for s, (_, keys) in enumerate(series):
        pts = [(left + c * step, CHART_H - PAD_B - plot_h * f.value(k) / top) for c, k in enumerate(keys)]
        out.append(f'<polyline class="s{s}" style="fill:none" stroke-width="4" points="'
                   + " ".join(f"{x:.1f},{y:.1f}" for x, y in pts) + '"/>')
        for (x, y), k in zip(pts, keys):
            dy = -16 if s == 0 else 32
            out.append(f'<circle class="s{s}" data-value="{f.value(k)!r}" cx="{x:.1f}" cy="{y:.1f}" r="7"/>'
                       f'<text class="val" x="{x:.1f}" y="{y + dy:.1f}" text-anchor="middle">{esc(f[k])}{unit}</text>')
    return '<div class="chartbox">' + "".join(out) + "</svg></div>"


class Deck:
    def __init__(self, f):
        self.f = f
        self.slides = []
        self.main = []
        self.backup = []

    def slide(self, title, body, seconds=None, question=None, notes="", kicker="", cover=False):
        attrs = f' data-title="{html.escape(title)}"'
        if seconds is not None:
            attrs += f' data-seconds="{seconds}"'
            self.main.append(seconds)
        if question is not None:
            attrs += f' data-question="{html.escape(question)}"'
            self.backup.append(question)
        heading = f'<h1 class="h1">{esc(title)}</h1>' if cover else f'<h2 class="h2">{esc(title)}</h2>'
        kick = f'<p class="kicker">{esc(kicker)}</p>' if kicker else ""
        foot = (f'<div class="deck-footer"><span>{esc(AUTHORS)} · TUM · {esc(COURSE)} · '
                f'{esc(self.f["date_presentation"])}</span></div>')
        note = "".join(f"<p>{esc(p)}</p>" for p in notes.split("\n\n") if p)
        self.slides.append(f'<section class="slide"{attrs}>{kick}{heading}{body}{foot}'
                           f'<aside class="notes">{note}</aside></section>')

    def html(self):
        return ('<!DOCTYPE html>\n<html lang="en" data-themes="' + THEMES + '">\n<head>\n<meta charset="utf-8">\n'
                '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
                '<title>Predicting server power from inside a VM</title>\n'
                '<link rel="stylesheet" href="assets/fonts.css">\n<link rel="stylesheet" href="assets/base.css">\n'
                '<link rel="stylesheet" id="theme-link" href="assets/themes/tum.css">\n'
                '<link rel="stylesheet" href="assets/animations/animations.css">\n'
                '<link rel="stylesheet" href="style.css">\n'
                '</head>\n<body class="tpl-presenter-mode-reveal">\n<div class="deck">\n'
                + "\n".join(self.slides)
                + '\n<span class="slide-number deck-counter"></span>'  # one counter: runtime.js updates the first
                '\n</div>\n<script src="assets/runtime.js"></script>\n</body>\n</html>\n')


def sampling_steps(f):
    """Fact keys of the sampling steps, shortest first."""
    return sorted((k for k in f.items if k.startswith("sampling_") and k.endswith("_step")), key=f.value)


def calibration_minutes(f):
    return [k.removeprefix("cal_minutes_") for k in sorted((k for k in f.items if k.startswith("cal_minutes_")), key=f.value)]


def build(f):
    d = Deck(f)
    v = f.__getitem__

    # 1 ---------------------------------------------------------------- title
    d.slide("Predicting server power from inside a VM",
            '<p class="lede mt-m">A linear power model for Kubernetes nodes, and what we got wrong on the way</p>'
            f'<div class="speaker"><div class="av"></div><div><b>{esc(AUTHORS)}</b>'
            f'<span>{esc(COURSE)} · TUM School of CIT · {esc(v("date_presentation"))}</span></div></div>',
            TIMES[0], cover=True, kicker="Project presentation", notes=(
                "We built a model that tells a Kubernetes node how many watts it draws, using only what a virtual "
                "machine can see.\n\nThis talk is the story of how we got there, and mostly of what we got wrong on "
                "the way: five pitfalls, each with the number that showed it."))

    # 2 ---------------------------------------------------------------- the question
    d.slide("The question", points([
        "!A VM cannot read its power: RAPL is below the hypervisor",
        "Predict package and DRAM watts per node, then split them across pods",
        "Inputs: only counters a VM sees, CPU time, cache misses, disk busy time",
        "Truth: RAPL on two bare-metal Xeon Silver 4114 servers (sut-01, sut-02) with Kubernetes and Prometheus",
        f"Online and offline, inference below {v('req_latency_ms')} ms, sampling every "
        f"{v('req_sampling_lo')}–{v('req_sampling_hi')} s",
    ]) + '<div class="mt-l">' + flow([("VM counters", "CPU, cache, disk", "soft"), ("Linear model", "per zone", ""),
                                       ("Node watts", "package, DRAM", ""), ("Pod watts", "CPU share", "deep")]) + "</div>",
        TIMES[1], kicker="Goal", notes=(
            "Cloud tenants cannot read power counters: RAPL and the BMC sit below the hypervisor.\n\n"
            "So we predict the node's package and DRAM power from counters a VM does see, and split it across pods. "
            "The ISE lab gives us bare-metal truth to learn from: two Xeon servers whose RAPL counters we record next "
            "to the VM-visible ones."))

    # 3 ---------------------------------------------------------------- the journey
    versions = factsmod.lineage()
    per_day = {}
    for i, (_, day, _) in enumerate(versions):
        per_day[day] = i  # the last version of each day
    idx = list(per_day.values())
    d.slide("Our journey in one chart",
            f'<p class="lead">Mean absolute error of every model version, replayed on the same '
            f'{esc(v("test_steps"))} test steps</p>'
            + line_chart(f, [v(f"v{i}_label") for i in idx],
                         [("Package MAE (W)", [f"v{i}_package_mae" for i in idx]),
                          ("DRAM MAE (W)", [f"v{i}_dram_mae" for i in idx])])
            + f'<p class="dim mt-s">① {esc(v("v6_label"))} cache misses · ② {esc(v("v7_label"))} RAPL labels · '
            f'③ ④ {esc(v("v8_label"))} disk input, tuning profiles · ⑤ new hardware</p>',
            TIMES[2], kicker="Journey", notes=(
                f"Every version of the model we ever committed, {v('model_versions')} of them, replayed on today's "
                f"test set: {v('test_steps')} ten-second steps the models never trained on, scored against RAPL. "
                "Shown is the last version of each day.\n\nThe circled numbers are the pitfalls of the next slides.\n\n"
                f"Note the bumps: the VM-compatible model of {v('v1_label')} was no better than the one that read the "
                f"clock, and DRAM got worse on {v('v3_label')}, a feature fitted on one machine and on lagging labels."))

    # 4 ---------------------------------------------------------------- how we worked
    d.slide("How we worked",
            '<p class="lead">One command per step</p>'
            + flow([("Record", "make lab-run", "soft"), ("Fetch", "make lab-run", "soft"), ("Train", "make models", ""),
                    ("Evaluate", "make eval", ""), ("Deploy", "kubectl apply", "deep")])
            + '<div class="mt-l">' + points([
                "!Data with roles",
                f"{v('lab_snapshots')} lab runs, {v('lab_hours')} h of jobs, {v('workloads')} workloads, both tunings",
                f"Train {v('steps_train')} steps · test {v('steps_test')} · locked {v('steps_locked')}",
                "Locked data is scored only at milestones; blind data once",
                f"{v('commits')} commits since {v('first_commit')}: Richard {v('commits_richard')}, "
                f"Yorick {v('commits_yorick')}",
            ], small=True) + "</div>",
            TIMES[3], kicker="Method", notes=(
                "Two things made the journey measurable.\n\nFirst, every step is one command, so a lab run is booked, "
                "recorded, fetched and registered without hand work.\n\nSecond, a registry says for every job whether "
                "it is training, test or locked data, so we could not quietly tune on our test set. Blind data was "
                "looked at exactly once."))

    # 5 ---------------------------------------------------------------- pitfall 1
    d.slide("① CPU time is not enough",
            '<p class="lead">Memory traffic is invisible in CPU time; cache misses make it visible</p>'
            + bar_chart(f, ["CPU + clock (not in a VM)", "CPU time only", "+ cache misses"],
                        [("Package MAE (W)", ["v0_package_mae", "v1_package_mae", "v6_package_mae"]),
                         ("DRAM MAE (W)", ["v0_dram_mae", "v1_dram_mae", "v6_dram_mae"])]),
            TIMES[4], kicker="Pitfall ① · inputs", notes=(
                f"Our first model on {v('v0_label')} used the CPU clock frequency, which a VM cannot read, so it had "
                f"to go.\n\nThe CPU-only model that replaced it misses everything memory does: DRAM is off by "
                f"{v('cpu_only_dram_mae')} W.\n\nCache misses, readable in a VM with a virtual PMU, which the course "
                f"confirmed, cut the error on {v('v6_label')} to {v('v6_package_mae')} W package and "
                f"{v('v6_dram_mae')} W DRAM."))

    # 6 ---------------------------------------------------------------- pitfall 2
    d.slide("② Our ground truth was lagging",
            '<p class="lead">Kepler served cached values; RAPL counters did not</p><div class="split">'
            + points([f"Lab setting {v('kepler_stale_lab_s')} s, scrape {v('kepler_scrape_s')} s",
                      f"So Kepler repeated itself at {v('kepler_before_repeat')} % of steps",
                      "We fitted a smoothing step to that lag, then threw it out",
                      f"!Fix: RAPL labels, staleness {v('kepler_stale_ours_s')} s",
                      f"Model: {v('v7_package_mae')} W package, {v('v7_dram_mae')} W DRAM"], small=True)
            + bar_chart(f, ["Lab setting", "Our setting"],
                        [("Kepler vs RAPL, package MAE (W)", ["kepler_before_mae", "kepler_after_mae"])])
            + "</div>",
            TIMES[5], kicker="Pitfall ② · labels", notes=(
                f"Until {v('v7_label')} we trained on Kepler, the course's power exporter. Its cache lived "
                f"{v('kepler_stale_lab_s')} s, longer than the {v('kepler_scrape_s')} s scrape, so it repeated its "
                f"previous value at {v('kepler_before_repeat')} % of steps and lagged every load change.\n\n"
                "We even adopted a smoothing step that fitted this lag, and dropped it once we compared against the "
                f"RAPL counters themselves.\n\nWith staleness {v('kepler_stale_ours_s')} s Kepler matches RAPL. "
                "Lesson: check the labels before the model."))

    # 7 ---------------------------------------------------------------- pitfall 3
    d.slide("③ Idle is not zero, light load is not idle",
            '<p class="lead">Awake term for the wake-up, disk busy time for I/O waits</p>'
            + bar_chart(f, ["Idle phases", "SQLite app"],
                        [("Package MAE before the disk input (W)", ["idle_before_package", "sqlite_before_package"]),
                         ("After (W)", ["idle_after_package", "sqlite_after_package"])]),
            TIMES[6], kicker="Pitfall ③ · light load", notes=(
                "At idle, CPU share is near zero for everything, so the model could not tell an idle server from one "
                "waiting on its disk, as the SQLite app does.\n\nTwo inputs fixed it: an awake term, one minus e to "
                "the minus CPU share over a scale, for the jump out of deep sleep, and disk busy time, which only "
                "counts when the CPU is close to idle."))

    # 8 ---------------------------------------------------------------- pitfall 4
    d.slide("④ One machine, two power curves",
            '<p class="lead">A VM is not told its tuning; its cycle counters tell</p><div class="split">'
            + points([f"Cycles per reference cycle: {v('cycles_default')} default, {v('cycles_cleanroom')} clean-room",
                      f"First rule (load ≥ {v('detect_old_minload')} %): right on {v('detect_old_acc')} % of steps",
                      f"!Load ≥ {v('detect_new_minload')} %, {v('detect_window_s')} s window: {v('detect_new_acc')} %",
                      f"Clean-room test: {v('cr_package_mae')} W package"], small=True)
            + bar_chart(f, ["Idle", "Full load"],
                        [("Default, package (W)", ["tuning_idle_default", "tuning_full_default"]),
                         ("Clean-room (W)", ["tuning_idle_cleanroom", "tuning_full_cleanroom"])])
            + "</div>",
            TIMES[7], kicker="Pitfall ④ · tuning", notes=(
                f"The lab runs the same servers in two tunings. Clean-room pins every core at one frequency: idle "
                f"package {v('tuning_idle_cleanroom')} W instead of {v('tuning_idle_default')} W. A VM is not told "
                f"which one it runs on.\n\nCycles per reference cycle tell: {v('cycles_default')} on default, "
                f"{v('cycles_cleanroom')} on clean-room.\n\nOur first rule averaged every step with "
                f"{v('detect_old_minload')} % CPU or more and misfired on light load; averaging only steps with "
                f"{v('detect_new_minload')} % CPU over {v('detect_window_s')} s fixed it."))

    # 9 ---------------------------------------------------------------- online
    steps = sampling_steps(f)
    d.slide("Online in the cluster",
            '<p class="lead">A DaemonSet with /metrics; coefficients picked by CPU model and board</p><div class="split">'
            + points([f"One step: {v('latency_median_ms')} ms median, {v('latency_max_ms')} ms worst "
                      f"(limit {v('req_latency_ms')} ms)",
                      f"!Per pod (Yorick): {v('pod_pkg_mae')} W package, {v('pod_dram_mae')} W DRAM against Kepler",
                      f"Pods above the node's active watts: {v('pod_over_before')} → {v('pod_over_after')} steps",
                      "Same coefficients at every sampling step"], small=True)
            + line_chart(f, [f"{v(k)} s" for k in steps],
                         [("Package MAE (W)", [k.replace("_step", "_pkg") for k in steps]),
                          ("DRAM MAE (W)", [k.replace("_step", "_dram") for k in steps])])
            + "</div>",
            TIMES[8], kicker="Deployment", notes=(
                "The model runs as a DaemonSet with a metrics endpoint that Prometheus scrapes, and picks its "
                "coefficients from the CPU model and board.\n\nYorick's pod split hands each pod its CPU share of the "
                "active watts and never more than the node has. Against Kepler's own per-pod numbers the error is "
                f"{v('pod_pkg_mae')} W per pod."))

    # 10 --------------------------------------------------------------- pitfall 5
    d.slide("⑤ A model does not travel",
            f'<p class="lead">Package MAE on two machines outside the lab; only the laptop has '
            f'{esc(v("laptop_train_min"))} min of its own data</p>'
            + hbar_chart(f, ["Laptop: own data", "Laptop: fallback", "Laptop: Xeon model", "i7-8700 server: fallback",
                             "i7-8700 server: Xeon model"],
                         ["laptop_own_mae", "laptop_fallback_mae", "laptop_xeon_mae", "zeus_fallback_package_mae",
                          "zeus_xeon_package_mae"], colors=[0, 2, 1, 2, 1], unit=" W"),
            TIMES[9], kicker="Pitfall ⑤ · new hardware", notes=(
                f"On {v('date_new_hardware')} we get {v('new_hardware_hours')} hours on hardware we have never seen, "
                "so we tried two machines of our own: Yorick's home server with an i7-8700 and a laptop.\n\nOur Xeon "
                f"model is off by {v('zeus_xeon_package_mae')} W on the server and {v('laptop_xeon_mae')} W on the "
                "laptop; scaling or shifting it does not help either, because the shape of the curve differs.\n\n"
                f"{v('laptop_train_min')} minutes of the laptop's own data, through the same pipeline, give "
                f"{v('laptop_own_mae')} W. A second test on the lab data says {v('cal_minutes_10')} minutes per "
                f"workload come close to all the data: {v('cal_def_10_refit_pkg')} W against "
                f"{v('cal_def_all_refit_pkg')} W."))

    # 11 --------------------------------------------------------------- where we stand
    d.slide("Where we stand",
            f'<p class="lead">Against RAPL, on data the model never trained on: {esc(v("improvement_package"))}× '
            "better than CPU time alone</p>" + table([
                ["", "Package MAE", "DRAM MAE", "Energy (package)"],
                ["Test rounds, default tuning", f"{v('now_package_mae')} W", f"{v('now_dram_mae')} W",
                 f"{v('now_package_energy')} %"],
                ["Test rounds, clean-room", f"{v('cr_package_mae')} W", f"{v('cr_dram_mae')} W", "–"],
                ["Blind: Hotel Reservation", f"{v('hotel_package_mae')} W", f"{v('hotel_dram_mae')} W",
                 f"{v('hotel_package_energy')} %"],
                ["CPU time only, for comparison", f"{v('cpu_only_package_mae')} W", f"{v('cpu_only_dram_mae')} W", "–"],
            ], highlight=(1,)),
            TIMES[10], kicker="Results", notes=(
                f"On {v('test_steps')} test steps the model is within {v('now_package_mae')} W on package and "
                f"{v('now_dram_mae')} W on DRAM, and {v('now_package_energy')} % on package energy over a run. That "
                f"is {v('improvement_package')} times better than CPU time alone.\n\nThe Hotel Reservation app, a "
                "multi-tier application we never trained on, was scored blind, once."))

    # 12 --------------------------------------------------------------- lessons
    d.slide("What we would tell the next team",
            '<div class="grid g2 mt-m">'
            + "".join(f'<div class="card card-accent"><h4>{esc(t)}</h4><p class="dim">{esc(x)}</p></div>' for t, x in [
                ("Check the labels before the model", "Our biggest error was in the ground truth, not the regression"),
                ("Keep blind data blind", "A registry with roles; locked data scored only at milestones"),
                ("Measure on the machine you predict", "Models do not transfer; calibration data does"),
                ("Make every step one command", "A lab run, a retrain, this deck")])
            + f'</div><p class="lede mt-l">Next: new hardware on {esc(v("date_new_hardware"))}, competition, report on '
            f'{esc(v("date_report"))}</p>',
            TIMES[11], kicker="Lessons", notes=(
                "Four lessons, each paid for with a pitfall.\n\nAnd what comes next: the slot on new hardware, the "
                "competition, and the report."))

    # 13 --------------------------------------------------------------- questions
    d.slide("Thank you. Questions?", f'<p class="lede mt-m">{esc(REPO)}</p>', TIMES[12], cover=True, kicker="Q & A")

    backup(d, f)
    return d


def backup(d, f):
    v = f.__getitem__

    def two(q, title, left, right):
        d.slide(title, '<div class="grid g2 mt-m">' + f"<div>{points(left, small=True)}</div>"
                + f"<div>{points(right, small=True)}</div></div>", question=q, kicker="Backup")

    def one(q, title, items):
        d.slide(title, points(items, small=True), question=q, kicker="Backup")

    def tab(q, title, lead, rows):
        d.slide(title, f'<p class="lead">{esc(lead)}</p>' + table(rows), question=q, kicker="Backup")

    tab("Why a linear model and not a neural network?", "Why linear regression",
        "Few inputs, each with a physical meaning; it extrapolates to loads it has not seen",
        [["Input", "Package (W per unit)", "DRAM (W per unit)"],
         ["Intercept", v("coef_package_intercept"), v("coef_dram_intercept")],
         ["CPU share", v("coef_package_ratio"), "–"],
         ["Awake", v("coef_package_awake"), v("coef_dram_awake")],
         ["Cache misses (GB/s)", v("coef_package_miss_gbps"), v("coef_dram_miss_gbps")],
         ["Disk busy (idle CPU) / disk busy", v("coef_package_disk_idle"), v("coef_dram_disk_busy")],
         ["Awake scale", v("coef_package_awake_scale"), v("coef_dram_awake_scale")]])

    tab("Which counters does it read, and does a VM see them?", "Inputs and where they come from",
        "All from node-exporter in the VM; hardware counters need a virtual PMU (confirmed by the course)",
        [["Input", "Metric", "In a VM"],
         ["CPU share, awake", "node_cpu_seconds_total", "yes"],
         ["Cache misses", "node_perf_cache_misses_total", "with vPMU"],
         ["Disk busy time", "node_disk_io_time_seconds_total", "yes (own disk)"],
         ["Tuning profile", "node_perf_cpucycles_total / ref", "with vPMU"],
         ["Per-pod CPU", "container_cpu_usage_seconds_total", "yes"]])

    two("What is your ground truth, and why not Kepler?", "Ground truth: RAPL",
        ["!RAPL energy counters", "Read by node-exporter on the bare-metal SUTs",
         "Package and DRAM, the zones these CPUs have", "The course scorer's zones are the same"],
        ["!Kepler compared",
         f"Lab default: repeats at {v('kepler_before_repeat')} % of steps, {v('kepler_before_mae')} W off",
         f"Staleness {v('kepler_stale_ours_s')} s: {v('kepler_after_repeat')} %, {v('kepler_after_mae')} W off",
         "Wall power exists only for another server"])

    one("How exact is RAPL itself?", "RAPL as the reference", [
        "We treat RAPL as truth, as the course scorer does",
        "We did not validate it against wall power: the SUTs have no wall meter",
        "Our error is error against RAPL, not against the socket"])

    two("How do you split power across pods?", "Per-pod split (Yorick)",
        ["!Rule", "Each pod gets its CPU share of the zone's active watts",
         "Denominator: node busy time or summed pod time, whichever is larger",
         "Never more than the node's active watts"],
        ["!Against Kepler's per-pod numbers",
         f"Package {v('pod_pkg_mae')} W (before {v('pod_pkg_mae_before')})",
         f"DRAM {v('pod_dram_mae')} W (before {v('pod_dram_mae_before')})",
         f"Energy {v('pod_pkg_energy')} % package", "No independent per-pod truth exists"])

    two("How do you avoid tuning on your test data?", "Train, test, locked",
        ["!snapshots/index.csv", f"Train: {v('steps_train')} steps", f"Test: {v('steps_test')} steps",
         f"Locked: {v('steps_locked')} steps, scored at milestones only"],
        ["!Held-out checks", "Every fit prints its error with each workload left out",
         "Blind workloads (image app, Hotel) scored once",
         "Every model version in this deck is replayed on the same test set"])

    tab("How good is it per workload?", "Error per workload",
        "Test rounds, default tuning; MAE against RAPL, energy over each run",
        [["Workload", "Package", "DRAM", "Energy (package)"]] +
        [[name, f"{v(f'job_{key}_package_mae')} W", f"{v(f'job_{key}_dram_mae')} W",
          f"{v(f'job_{key}_package_energy')} %"]
         for name, key in (("CPU-bound", "cpu_bound"), ("Memory-bound", "memory_bound"), ("I/O-bound", "io_bound"),
                           ("SQLite app", "sqlite_app"), ("Image app", "image_app"), ("Mixed", "mixed"))])

    one("Why is the energy error so much smaller than the MAE?", "Energy error vs MAE", [
        f"MAE: {v('now_package_mae')} W package per step",
        f"Energy over a run: {v('now_package_energy')} % package, {v('now_dram_energy')} % DRAM",
        "Step errors go both ways and cancel; the model is not biased",
        "For carbon accounting the energy is what counts"])

    one("Why is DRAM's relative error so high?", "DRAM in percent", [
        f"DRAM MAE {v('now_dram_mae')} W, that is {v('now_dram_mape')} % of a small number",
        f"Package MAE {v('now_package_mae')} W is {v('now_package_mape')} %",
        f"DRAM energy: sut-01 {v('node_sut_01_dram_energy')} %, sut-02 {v('node_sut_02_dram_energy')} %",
        "A VM cannot tell the two machines apart"])

    tab("Do the two lab machines differ?", "Error per machine", "Same model, both SUTs",
        [["Machine", "Package", "DRAM", "DRAM energy"]] +
        [[n, f"{v(f'node_{k}_package_mae')} W", f"{v(f'node_{k}_dram_mae')} W", f"{v(f'node_{k}_dram_energy')} %"]
         for n, k in (("sut-01", "sut_01"), ("sut-02", "sut_02"))])

    two("How exactly is the tuning profile detected?", "Profile detection",
        ["!Rule (powermodel.Profile)", f"Mean cycles per reference cycle over {v('detect_window_s')} s",
         f"Only steps with ≥ {v('detect_new_minload')} % CPU count",
         f"Below {v('detect_new_threshold')}: clean-room, else default", "Keeps its answer through idle"],
        ["!Measured", f"Default {v('cycles_default')}, clean-room {v('cycles_cleanroom')} (median)",
         f"Right on {v('detect_new_acc')} % of {v('detect_steps')} steps",
         f"Single steps reach {v('cycles_default_low')} on default: the window matters"])

    one("What if the tuning changes during a run?", "A tuning change", [
        f"The window covers the last {v('detect_window_s')} s of loaded steps",
        "After a change, the new profile wins once it holds the majority of the window",
        "Idle steps do not count, so idle cannot flip the profile",
        "Never seen in the lab: tuning is set per booking"])

    tab("Does it work at other sampling rates?", "Sampling rates",
        "Same coefficients, inputs averaged over the step; against RAPL over the same window",
        [["Step", "Package", "DRAM", "Energy (package)"]] +
        [[f"{v(k)} s", f"{v(k.replace('_step', '_pkg'))} W", f"{v(k.replace('_step', '_dram'))} W",
          f"{v(k.replace('_step', '_pkg') + '_energy')} %"] for k in sampling_steps(f)])

    one("How fast is one prediction?", "Latency", [
        f"Requirement: below {v('req_latency_ms')} ms",
        f"Fetch the inputs and predict one step: {v('latency_median_ms')} ms median, {v('latency_max_ms')} ms worst",
        "Measured on a laptop against a served snapshot; most of it is the Prometheus queries",
        f"Training: {v('train_seconds')} s per coefficient file, {v('train_reproduces')} "
        f"(limit {v('req_training_h')} h)"])

    two("What happens on hardware you have never seen?", "Unknown hardware",
        ["!Selection", "--cpu-model and --machine-type pick the file from hardware.json",
         f"{v('hardware_entries')} machines registered: the lab SUTs and the laptop",
         "Unknown: fallback model and a warning in the log"],
        ["!Laptop (i5-13500H)", f"Xeon model: {v('laptop_xeon_mae')} W, energy {v('laptop_xeon_energy')} %",
         f"Own data: {v('laptop_own_mae')} W, energy {v('laptop_own_energy')} %",
         "!Server (i7-8700, Yorick)",
         f"Xeon model: {v('zeus_xeon_package_mae')} W, energy {v('zeus_xeon_energy')} %",
         f"Fallback: {v('zeus_fallback_package_mae')} W"])

    tab("How much data does new hardware need?", "Calibration data",
        "The other tuning stands in for new hardware; first minutes of every training job; package MAE",
        [["Per job", "Clean-room target", "Default target"],
         ["None (other model)", f"{v('cal_cr_none_pkg')} W", f"{v('cal_def_none_pkg')} W"],
         *[[f"Refit on {v(f'cal_minutes_{m}')} min", f"{v(f'cal_cr_{m}_refit_pkg')} W",
            f"{v(f'cal_def_{m}_refit_pkg')} W"] for m in calibration_minutes(f)],
         ["Refit, all data", f"{v('cal_cr_all_refit_pkg')} W", f"{v('cal_def_all_refit_pkg')} W"]])

    one("Does it work on hybrid CPUs?", "Hybrid CPU: the laptop", [
        "i5-13500H: performance and efficiency cores, no DRAM domain in RAPL",
        f"Package only: {v('laptop_own_mae')} W on its test round",
        "Cache misses barely matter there; the awake term carries the model",
        "Memory-heavy load is its weak spot"])

    one("How did the blind test go?", "Blind test: Hotel Reservation", [
        "Multi-tier microservice app, never trained on, scored once",
        f"Package {v('hotel_package_mae')} W, energy {v('hotel_package_energy')} %",
        f"DRAM {v('hotel_dram_mae')} W, energy {v('hotel_dram_energy')} %",
        f"{v('hotel_steps')} steps"])

    one("Can we reproduce your numbers?", "Reproducing", [
        f"make setup, then make models: every coefficient file, {v('train_reproduces')}",
        "make eval: the test numbers in this deck",
        "make slides: this deck, every number computed from the repository",
        f"{v('unit_tests')} unit tests"])

    one("What would you do with more time?", "With more time", [
        "More hardware, more than one CPU vendor",
        "Per-core load spread as an input for DRAM",
        "CI that runs the tests and checks the coefficient files",
        "A workload set that calibrates new hardware in under an hour"])
    return d


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--refresh", action="store_true", help="recompute the lab facts even if their inputs did not change")
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()
    f = factsmod.build(refresh=a.refresh)
    d = build(f)
    with open(a.out, "w") as fh:
        fh.write(d.html())
    total = sum(d.main)
    print(f"wrote {a.out}: {len(d.main)} main slides ({total // 60} min {total % 60} s), {len(d.backup)} backup slides")


if __name__ == "__main__":
    main()
