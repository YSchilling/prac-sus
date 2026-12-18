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
TIMES = [20, 20, 45, 55, 65, 50, 55, 45, 55, 45, 55, 55, 45, 55, 35, 10]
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


def line_chart(f, categories, series, unit="", marks=None):
    """marks: {category index: label} drawn above the first series' point, e.g. the pitfall numbers."""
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
        for c, ((x, y), k) in enumerate(zip(pts, keys)):
            if s == 0 and marks and c in marks:
                out.append(f'<text class="mark" x="{x:.1f}" y="{y - 58:.1f}" text-anchor="middle">{esc(marks[c])}</text>')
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

    def slide(self, title, body, seconds=None, question=None, notes="", kicker="", cover=False, logo=True):
        attrs = f' data-title="{html.escape(title)}"' + ("" if logo else " data-no-logo")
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
                '</head>\n<body class="tpl-presenter-mode-reveal" data-logo="logo-ise.png" data-logo-position="top-right" '
                'data-logo-size="64px" data-logo-alt="TUM ISE">\n<div class="deck">\n'
                + "\n".join(self.slides)
                + '\n<span class="slide-number deck-counter"></span>'  # one counter: runtime.js updates the first
                '\n</div>\n<script src="assets/runtime.js"></script>\n</body>\n</html>\n')


def sampling_steps(f):
    """Fact keys of the sampling steps, shortest first."""
    return sorted((k for k in f.items if k.startswith("sampling_") and k.endswith("_step")), key=f.value)


def diagram(nodes, edges, groups=(), width=1700, height=600):
    """A graph drawn as SVG. nodes: {id: (x, y, w, h, title, subtitle, style)} with style n0-n3 (n3 outlined);
    edges: [(from, to, label)], straight right/left or down/up between the boxes, labelled near their start;
    (from, to, label, y) runs as an elbow through height y instead; groups: [(x, y, w, h, label)]."""
    out = [f'<svg class="diagram" viewBox="0 0 {width} {height}" role="img">'
           '<defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
           'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" class="arrowhead"/></marker></defs>']
    for x, y, w, h, label in groups:
        out.append(f'<rect class="grp" x="{x}" y="{y}" width="{w}" height="{h}" rx="14"/>'
                   f'<text class="g" x="{x + 18}" y="{y + 32}">{esc(label)}</text>')
    for a, b, label, *elbow in edges:
        ax, ay, aw, ah = nodes[a][:4]
        bx, by, bw, bh = nodes[b][:4]
        if elbow:
            x1, x2, mid = ax + aw / 2, bx + bw / 2, elbow[0]
            y1, y2 = (ay + ah, by) if by > ay else (ay, by + bh)
            out.append(f'<polyline class="edge" style="fill:none" points="{x1:.0f},{y1:.0f} {x1:.0f},{mid} {x2:.0f},{mid} '
                       f'{x2:.0f},{y2:.0f}" marker-end="url(#arr)"/>')
            if label:
                out.append(f'<text class="el" x="{(x1 + x2) / 2:.0f}" y="{mid - 12}" text-anchor="middle">{esc(label)}</text>')
            continue
        if bx >= ax + aw:
            x1, y1, x2, y2 = ax + aw, ay + ah / 2, bx, by + bh / 2
        elif bx + bw <= ax:
            x1, y1, x2, y2 = ax, ay + ah / 2, bx + bw, by + bh / 2
        elif by >= ay + ah:
            x1, y1, x2, y2 = ax + aw / 2, ay + ah, bx + bw / 2, by
        else:
            x1, y1, x2, y2 = ax + aw / 2, ay, bx + bw / 2, by + bh
        out.append(f'<line class="edge" x1="{x1:.0f}" y1="{y1:.0f}" x2="{x2:.0f}" y2="{y2:.0f}" marker-end="url(#arr)"/>')
        if label:
            mx, my = x1 + (x2 - x1) * 0.3, y1 + (y2 - y1) * 0.3
            out.append(f'<text class="el" x="{mx:.0f}" y="{my - 10:.0f}" text-anchor="middle">{esc(label)}</text>')
    for x, y, w, h, title, sub, style in nodes.values():
        out.append(f'<rect class="node {style}" x="{x}" y="{y}" width="{w}" height="{h}" rx="10"/>'
                   f'<text class="t {style}" x="{x + w / 2}" y="{y + (h / 2 if not sub else h / 2 - 6)}" '
                   f'text-anchor="middle" dominant-baseline="middle">{esc(title)}</text>')
        if sub:
            out.append(f'<text class="s {style}" x="{x + w / 2}" y="{y + h / 2 + 24}" text-anchor="middle" '
                       f'dominant-baseline="middle">{esc(sub)}</text>')
    return "".join(out) + "</svg>"


def system_diagram():
    """Training on bare metal above, inference in a VM below."""
    nodes = {
        "jobs": (40, 90, 270, 96, "Workloads", "Kubernetes Jobs", "n2"),
        "ne": (390, 90, 300, 96, "node-exporter", "counters + RAPL", "n0"),
        "snap": (770, 90, 270, 96, "Prometheus", "snapshot + truth", "n0"),
        "train": (1120, 90, 250, 96, "train.py", "fit per zone", "n1"),
        "coef": (1430, 90, 230, 96, "Coefficients", "per CPU, board", "n1"),
        "vm": (390, 400, 300, 96, "node-exporter", "VM counters only", "n3"),
        "pm": (770, 400, 360, 96, "Power model", "DaemonSet", "n0"),
        "out": (1210, 400, 450, 96, "Node and pod watts", "/metrics", "n1"),
    }
    edges = [("jobs", "ne", ""), ("ne", "snap", ""), ("snap", "train", ""), ("train", "coef", ""),
             ("vm", "pm", ""), ("pm", "out", ""), ("coef", "pm", "picked by CPU model and board", 300)]
    groups = [(20, 40, 1660, 170, "Bare metal in the lab: learn"), (20, 350, 1660, 170, "Any VM: predict")]
    return diagram(nodes, edges, groups, height=540)


def model_diagram(f):
    """Inputs as rows, the two zones as columns, each fitted weight where they meet."""
    v = f.__getitem__
    zones = [("Package", f"base {v('coef_package_intercept')} W", "z0"), ("DRAM", f"base {v('coef_dram_intercept')} W", "z1")]
    rows = [("CPU share", "busy time per core", ["coef_package_ratio", None]),
            ("Awake", "wake-up from deep sleep", ["coef_package_awake", "coef_dram_awake"]),
            ("Cache misses", "GB/s, virtual PMU", ["coef_package_miss_gbps", "coef_dram_miss_gbps"]),
            ("Disk busy time", "I/O waits", ["coef_package_disk_idle", "coef_dram_disk_busy"])]
    cells = ['<div></div>'] + [f'<div class="zone {c}"><b>{esc(n)}</b><span>{esc(sub)}</span></div>' for n, sub, c in zones]
    for name, sub, keys in rows:
        cells.append(f'<div class="inp"><b>{esc(name)}</b><span>{esc(sub)}</span></div>')
        cells += [f'<div class="w {zones[i][2]}">+ {esc(v(k))} W</div>' if k else '<div class="w none">–</div>'
                  for i, k in enumerate(keys)]
    return '<div class="mgrid">' + "".join(cells) + "</div>"


def build(f):
    d = Deck(f)
    v = f.__getitem__
    t = iter(TIMES)

    # ---------------------------------------------------------------- title
    d.slide("Predicting server power from inside a VM",
            '<p class="lede mt-m">A linear power model for Kubernetes nodes, and what we got wrong on the way</p>'
            f'<div class="speaker"><div class="av"></div><div><b>{esc(AUTHORS)}</b>'
            f'<span>{esc(COURSE)} · TUM School of CIT · {esc(v("date_presentation"))}</span></div></div>'
            '<img class="cover-logo" src="logo-ise.png" alt="TUM ISE">',
            next(t), cover=True, logo=False, notes=(
                "We built a model that tells a Kubernetes node how many watts it draws, using only what a virtual "
                "machine can see.\n\nThis talk is the story of how we got there, and mostly of what we got wrong on "
                "the way: five pitfalls, each with the number that showed it."))

    # ---------------------------------------------------------------- contents
    d.slide("Contents", '<div class="stack mt-m">' + "".join(
        f'<div class="agenda-row"><span class="num">→</span><span class="t">{esc(a)}</span>'
        f'<span class="d">{esc(b)}</span></div>' for a, b in [
            ("The question and our setup", "goal, lab, pipeline"),
            ("The model", "inputs, zones, training and testing"),
            ("The journey: five pitfalls", "inputs, labels, idle, tuning, hardware"),
            ("In the cluster", "online, per pod"),
            ("Results and learnings", "test data, blind test")]) + "</div>",
        next(t), notes="Five parts. The middle one, the pitfalls, is the main part of the talk.")

    # ---------------------------------------------------------------- the question
    d.slide("The question", points([
        "!A VM cannot read its power: RAPL is below the hypervisor",
        "Predict package and DRAM watts per node, then split them across pods",
        "Learn on bare metal: two Xeon Silver 4114 servers with Kubernetes, RAPL as truth",
        f"Online and offline, inference below {v('req_latency_ms')} ms, sampling every "
        f"{v('req_sampling_lo')}–{v('req_sampling_hi')} s",
    ]), next(t), notes=(
        "Cloud tenants cannot read power counters: RAPL and the BMC sit below the hypervisor.\n\n"
        "So we predict the node's package and DRAM power from counters a VM does see, and split it across pods.\n\n"
        "The ISE lab gives us bare-metal truth to learn from: sut-01 and sut-02, whose RAPL counters we record "
        "next to the VM-visible ones."))

    # ---------------------------------------------------------------- system
    d.slide("Learn on bare metal, predict in any VM", system_diagram(), next(t), notes=(
        "Top row: in the lab we run workloads as Kubernetes Jobs, record node-exporter's counters and RAPL in "
        "Prometheus, take a snapshot, and fit one coefficient file per CPU and board.\n\n"
        "Bottom row: in a VM, the model runs as a DaemonSet, reads only the counters the VM sees, picks its "
        "coefficients by CPU model and board, and serves node and pod watts on /metrics.\n\n"
        f"For us: every step is one command (make lab-run, make models, make eval). Data: {v('lab_snapshots')} lab "
        f"runs, {v('lab_hours')} h of jobs, {v('workloads')} workloads. Train {v('steps_train')} steps, test "
        f"{v('steps_test')}, locked {v('steps_locked')}; locked data only at milestones, blind data once. "
        f"{v('commits')} commits since {v('first_commit')}: Richard {v('commits_richard')}, Yorick {v('commits_yorick')}."))

    # ---------------------------------------------------------------- the model
    d.slide("The model", model_diagram(f)
            + f'<p class="dim mt-s">Linear per zone; weights in W per unit of input; awake = 1 − e^(−r/s) with s = '
            f'{esc(v("coef_package_awake_scale"))} (package), {esc(v("coef_dram_awake_scale"))} (DRAM)</p>',
            next(t), notes=(
                "Four inputs, two zones, one linear model per zone. The numbers on the edges are the fitted weights "
                "of the default profile.\n\nAwake models the jump out of deep sleep: for DRAM the scale is so small "
                "that it is almost an on/off switch for self-refresh.\n\nWhy linear: few inputs with a physical "
                "meaning, it extrapolates to loads it has not seen, and it fits in seconds "
                f"({v('train_seconds')} s per file, {v('train_reproduces')}; limit {v('req_training_h')} h).\n\n"
                "If asked about the VM: CPU share and disk busy time come from node-exporter in any VM; cache misses "
                "and cycles need a virtual PMU, which the course confirmed."))

    # ---------------------------------------------------------------- training and testing
    d.slide("Training and testing",
            '<p class="lead">Fitted on RAPL labels; scored only on data it never saw</p>'
            '<div class="grid g3 mt-s">' + "".join(
                f'<div class="card kpi"><p class="eyebrow">{esc(a)}</p><div class="big">{esc(b)}</div>'
                f'<p class="dim">{esc(c)}</p></div>' for a, b, c in [
                    ("Train", v("steps_train"), "ten-second steps, both machines"),
                    ("Test", v("steps_test"), "held out, scored at every change"),
                    ("Locked", v("steps_locked"), "blind workloads, scored once")])
            + '</div><div class="grid g2 mt-m">' + "".join(
                f'<div class="card kpi"><p class="eyebrow">{esc(a)}</p><div class="big">{esc(b)}</div>'
                f'<p class="dim">{esc(c)}</p></div>' for a, b, c in [
                    ("Training", f"{v('train_seconds')} s", f"per coefficient file (limit {v('req_training_h')} h)"),
                    ("Inference", f"{v('latency_median_ms')} ms", f"per step (limit {v('req_latency_ms')} ms)")])
            + "</div>",
            next(t), notes=(
                "Every lab job has a role in our registry: training, test or locked. We fit only on training data, "
                "score every change on test data, and looked at the locked, blind workloads once.\n\nEvery fit also "
                "prints its error with each workload left out in turn: that is the number for a workload the model "
                f"has never seen.\n\nTraining takes {v('train_seconds')} s per coefficient file and reproduces the "
                f"committed files {v('train_reproduces')}. One online step takes {v('latency_median_ms')} ms median, "
                f"{v('latency_max_ms')} ms worst, measured on a laptop against a served snapshot."))

    # ---------------------------------------------------------------- the journey
    versions = factsmod.lineage()
    per_day = {}
    for i, (_, day, _) in enumerate(versions):
        per_day[day] = i  # the last version of each day
    idx = list(per_day.values())
    labels = [v(f"v{i}_label") for i in idx]
    d.slide("Our journey in one chart",
            f'<p class="lead">Mean absolute error of every model version, replayed on the same '
            f'{esc(v("test_steps"))} test steps</p>'
            + line_chart(f, labels, [("Package MAE (W)", [f"v{i}_package_mae" for i in idx]),
                                     ("DRAM MAE (W)", [f"v{i}_dram_mae" for i in idx])],
                         marks={labels.index(v("v6_label")): "①", labels.index(v("v7_label")): "②",
                                labels.index(v("v8_label")): "③ ④"})
            + '<p class="dim mt-s">① cache misses · ② RAPL labels · ③ disk input · ④ tuning profiles · '
            "⑤ new hardware, after the lab</p>",
            next(t), notes=(
                f"Every version of the model we ever committed, {v('model_versions')} of them, replayed on today's "
                f"test set: {v('test_steps')} ten-second steps the models never trained on, scored against RAPL. "
                "Shown is the last version of each day.\n\nThe circled numbers are the pitfalls of the next slides.\n\n"
                f"Note the bumps: the VM-compatible model of {v('v1_label')} was no better than the one that read the "
                f"clock, and DRAM got worse on {v('v3_label')}, a feature fitted on one machine and on lagging labels."))

    # ---------------------------------------------------------------- pitfall 1
    d.slide("① CPU time is not enough",
            '<p class="lead">Memory traffic is invisible in CPU time; cache misses make it visible</p>'
            + bar_chart(f, ["CPU + clock (not in a VM)", "CPU time only", "+ cache misses"],
                        [("Package MAE (W)", ["v0_package_mae", "v1_package_mae", "v6_package_mae"]),
                         ("DRAM MAE (W)", ["v0_dram_mae", "v1_dram_mae", "v6_dram_mae"])]),
            next(t), notes=(
                f"Our first model on {v('v0_label')} used the CPU clock frequency, which a VM cannot read, so it had "
                f"to go.\n\nThe CPU-only model that replaced it misses everything memory does: DRAM is off by "
                f"{v('cpu_only_dram_mae')} W.\n\nCache misses, readable in a VM with a virtual PMU, cut the error on "
                f"{v('v6_label')} to {v('v6_package_mae')} W package and {v('v6_dram_mae')} W DRAM."))

    # ---------------------------------------------------------------- pitfall 2
    d.slide("② Our ground truth was lagging",
            '<p class="lead">Kepler served cached values; RAPL counters did not</p><div class="split">'
            + points([f"Kepler kept values {v('kepler_stale_lab_s')} s, we scraped every {v('kepler_scrape_s')} s",
                      f"So it repeated itself at {v('kepler_before_repeat')} % of steps",
                      "We fitted a smoothing step to that lag, then threw it out",
                      "!Fix: train on RAPL, set Kepler's cache ourselves"], small=True)
            + bar_chart(f, ["Lab setting", "Our setting"],
                        [("Kepler vs RAPL, package MAE (W)", ["kepler_before_mae", "kepler_after_mae"])])
            + "</div>",
            next(t), notes=(
                f"Until {v('v7_label')} we trained on Kepler, the course's power exporter. Its cache lived "
                f"{v('kepler_stale_lab_s')} s, longer than the {v('kepler_scrape_s')} s scrape, so it repeated its "
                f"previous value at {v('kepler_before_repeat')} % of steps and lagged every load change.\n\n"
                "We even adopted a smoothing step that fitted this lag, and dropped it once we compared against the "
                f"RAPL counters themselves.\n\nWith staleness {v('kepler_stale_ours_s')} s Kepler matches RAPL "
                f"({v('kepler_after_repeat')} % repeats). On RAPL labels the model went to {v('v7_package_mae')} W "
                f"package and {v('v7_dram_mae')} W DRAM.\n\nLesson: check the labels before the model. If asked about "
                "RAPL itself: we treat it as truth, as the course scorer does; the SUTs have no wall meter."))

    # ---------------------------------------------------------------- pitfall 3
    d.slide("③ Idle is not zero, light load is not idle",
            '<p class="lead">Awake term for the wake-up, disk busy time for I/O waits</p>'
            + bar_chart(f, ["Idle phases", "SQLite app"],
                        [("Package MAE before the disk input (W)", ["idle_before_package", "sqlite_before_package"]),
                         ("After (W)", ["idle_after_package", "sqlite_after_package"])]),
            next(t), notes=(
                "At idle, CPU share is near zero for everything, so the model could not tell an idle server from one "
                "waiting on its disk, as the SQLite app does.\n\nTwo inputs fixed it: the awake term for the jump out "
                "of deep sleep, and disk busy time, which only counts when the CPU is close to idle."))

    # ---------------------------------------------------------------- pitfall 4
    d.slide("④ One machine, two power curves",
            '<p class="lead">A VM is not told its tuning; its cycle counters tell</p><div class="split">'
            + points([f"Cycles per reference cycle: {v('cycles_default')} default, {v('cycles_cleanroom')} clean-room",
                      f"First rule: right on {v('detect_old_acc')} % of steps",
                      f"!Only loaded steps, {v('detect_window_s')} s window: {v('detect_new_acc')} %",
                      f"Clean-room test: {v('cr_package_mae')} W package"], small=True)
            + bar_chart(f, ["Idle", "Full load"],
                        [("Default, package (W)", ["tuning_idle_default", "tuning_full_default"]),
                         ("Clean-room (W)", ["tuning_idle_cleanroom", "tuning_full_cleanroom"])])
            + "</div>",
            next(t), notes=(
                f"The lab runs the same servers in two tunings. Clean-room pins every core at one frequency: idle "
                f"package {v('tuning_idle_cleanroom')} W instead of {v('tuning_idle_default')} W. A VM is not told "
                f"which one it runs on.\n\nCycles per reference cycle tell: {v('cycles_default')} on default, "
                f"{v('cycles_cleanroom')} on clean-room.\n\nOur first rule averaged every step with "
                f"{v('detect_old_minload')} % CPU or more and misfired on light load; averaging only steps with "
                f"{v('detect_new_minload')} % CPU over {v('detect_window_s')} s, threshold "
                f"{v('detect_new_threshold')}, fixed it ({v('detect_steps')} steps scored).\n\nIf asked: single steps "
                f"reach {v('cycles_default_low')} on default, that is why we average; idle steps do not count, so "
                "idle cannot flip the profile; after a change the new profile wins once it holds the window."))

    # ---------------------------------------------------------------- pitfall 5
    d.slide("⑤ A model does not travel",
            f'<p class="lead">Package MAE on two machines outside the lab; only the laptop has '
            f'{esc(v("laptop_train_min"))} min of its own data</p>'
            + hbar_chart(f, ["Laptop: own data", "Laptop: fallback", "Laptop: Xeon model", "i7-8700 server: fallback",
                             "i7-8700 server: Xeon model"],
                         ["laptop_own_mae", "laptop_fallback_mae", "laptop_xeon_mae", "zeus_fallback_package_mae",
                          "zeus_xeon_package_mae"], colors=[0, 2, 1, 2, 1], unit=" W"),
            next(t), notes=(
                f"On {v('date_new_hardware')} we get {v('new_hardware_hours')} hours on hardware we have never seen, "
                "so we tried two machines of our own: Yorick's home server with an i7-8700 and a laptop.\n\nOur Xeon "
                f"model is off by {v('zeus_xeon_package_mae')} W on the server and {v('laptop_xeon_mae')} W on the "
                "laptop; scaling or shifting it does not help either, because the shape of the curve differs.\n\n"
                f"{v('laptop_train_min')} minutes of the laptop's own data, through the same pipeline, give "
                f"{v('laptop_own_mae')} W. A second test on the lab data says {v('cal_minutes_10')} minutes per "
                f"workload come close to all the data: {v('cal_def_10_refit_pkg')} W against "
                f"{v('cal_def_all_refit_pkg')} W.\n\nIf asked: the laptop is a hybrid CPU without a DRAM domain, so "
                "package only; unknown hardware gets a fallback model and a warning in the log."))

    # ---------------------------------------------------------------- online
    steps = sampling_steps(f)
    d.slide("Online in the cluster",
            '<p class="lead">A DaemonSet with /metrics; coefficients picked by CPU model and board</p><div class="split">'
            + points(["!Per pod: its CPU share of the active watts",
                      "Never more than the node has",
                      f"Against Kepler per pod: {v('pod_pkg_mae')} W package, {v('pod_dram_mae')} W DRAM",
                      "Same coefficients at every sampling step"], small=True)
            + line_chart(f, [f"{v(k)} s" for k in steps],
                         [("Package MAE (W)", [k.replace("_step", "_pkg") for k in steps]),
                          ("DRAM MAE (W)", [k.replace("_step", "_dram") for k in steps])])
            + "</div>",
            next(t), notes=(
                "The model runs as a DaemonSet with a metrics endpoint that Prometheus scrapes, and picks its "
                "coefficients from the CPU model and board.\n\nYorick's pod split hands each pod its CPU share of the "
                f"active watts and never more than the node has (steps above it: {v('pod_over_before')} before, "
                f"{v('pod_over_after')} after). Against Kepler's own per-pod numbers the error is "
                f"{v('pod_pkg_mae')} W per pod; there is no independent per-pod truth.\n\nLatency: "
                f"{v('latency_median_ms')} ms median, {v('latency_max_ms')} ms worst, measured on a laptop against a "
                "served snapshot, mostly Prometheus queries."))

    # ---------------------------------------------------------------- where we stand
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
            next(t), notes=(
                f"On {v('test_steps')} test steps the model is within {v('now_package_mae')} W on package and "
                f"{v('now_dram_mae')} W on DRAM, and {v('now_package_energy')} % on package energy over a run. That "
                f"is {v('improvement_package')} times better than CPU time alone.\n\nThe Hotel Reservation app, a "
                "multi-tier application we never trained on, was scored blind, once.\n\nIf asked why energy beats "
                "MAE: step errors go both ways and cancel. Why DRAM's percent is high: "
                f"{v('now_dram_mape')} % of a small number. Per workload, package: CPU {v('job_cpu_bound_package_mae')}, "
                f"memory {v('job_memory_bound_package_mae')}, I/O {v('job_io_bound_package_mae')}, SQLite "
                f"{v('job_sqlite_app_package_mae')}, image app {v('job_image_app_package_mae')}, mixed "
                f"{v('job_mixed_package_mae')} W. Per machine: sut-01 {v('node_sut_01_package_mae')}, sut-02 "
                f"{v('node_sut_02_package_mae')} W."))

    # ---------------------------------------------------------------- learnings
    d.slide("Learnings",
            '<div class="grid g2 mt-m">'
            + "".join(f'<div class="card card-accent"><h4>{esc(a)}</h4><p class="dim">{esc(b)}</p></div>' for a, b in [
                ("Check the labels before the model", "Our biggest error was in the ground truth, not the regression"),
                ("Keep test data untouched", "Every job has a role; blind data is scored once"),
                ("Measure on the machine you predict", "Models do not transfer; a little calibration data does"),
                ("Automate every step", "A lab run, a retrain and this deck are one command each")])
            + "</div>",
            next(t), notes=(
                "Four learnings, each paid for with a pitfall.\n\nWhat comes next, if asked: the slot on new hardware "
                f"on {v('date_new_hardware')}, the competition, and the report on {v('date_report')}.\n\nFor us: {v('unit_tests')} unit tests; make models reproduces every "
                "coefficient file byte for byte; make slides builds this deck from the repository."))

    # ---------------------------------------------------------------- questions
    d.slide("Thank you. Questions?", f'<p class="lede mt-m">{esc(REPO)}</p>', next(t), cover=True)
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
    print(f"wrote {a.out}: {len(d.main)} slides ({total // 60} min {total % 60} s)")


if __name__ == "__main__":
    main()
