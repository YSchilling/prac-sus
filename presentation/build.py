#!/usr/bin/env python3
"""Build the 12 Jan presentation from the repository: make slides.

    .venv/bin/python presentation/build.py --template ~/Downloads/TUM_Praesentation.pptx
    .venv/bin/python presentation/build.py --draft          # no TUM master: plain layouts, for tests

Every number on a slide is a fact from presentation/facts.py (computed from
snapshots, coefficient files, git history and committed results); this file
types none (presentation/check.py fails if it does). The TUM master is not in
the repository, which is public: pass it with --template, or put it at
presentation/template.pptx (git-ignored). Writes presentation/presentation.pptx
(git-ignored as well, since it carries the master).
"""
import argparse
import copy
import io
import os
import sys

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION, XL_LABEL_POSITION
from pptx.enum.text import PP_ALIGN
from pptx.util import Pt, Emu

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import facts as factsmod  # noqa: E402

TEMPLATE = os.path.join(HERE, "template.pptx")
OUT = os.path.join(HERE, "presentation.pptx")
# TUM corporate design palette (the master's "Farben" slide): primary blue, then secondary blues, accent orange.
BLUE = RGBColor(0x00, 0x65, 0xBD)
DARK = RGBColor(0x00, 0x52, 0x93)
LIGHT = RGBColor(0x98, 0xC6, 0xEA)
MID = RGBColor(0x64, 0xA0, 0xC8)
ORANGE = RGBColor(0xE3, 0x72, 0x22)
GREY = RGBColor(0x99, 0x99, 0x99)
BLACK = RGBColor(0x00, 0x00, 0x00)
FONT = "Arial"
# Not slide text (check.py skips these names): chart label format, the "No Style, No Grid" table style, the XML namespace.
NUMBER_FORMAT = "0.0"
TABLE_STYLE = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"
A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
AUTHORS = "Richard Mayer, Yorick Schilling"
COURSE = "Praktikum Sustainable Software"
REPO = "github.com/YSchilling/prac-sus"
# Seconds per main slide, in order; check.py wants their sum within the talk's slot.
TIMES = [30, 60, 75, 60, 60, 75, 60, 75, 60, 75, 60, 45, 10]


class Deck:
    """The template, its layouts by role, and helpers that keep every slide alike."""

    def __init__(self, template, f):
        self.f = f
        self.tum = template is not None
        self.prs = Presentation(template) if self.tum else Presentation()
        self.tower = None
        if self.tum:
            # The clock-tower drawing on the master's example title slide is part of the TUM design.
            for shape in self.prs.slides[1].shapes:
                if shape.shape_type == 13:
                    self.tower = (shape.image.blob, shape.left, shape.top, shape.width, shape.height)
            ids = self.prs.slides._sldIdLst
            for sld in list(ids):
                self.prs.part.drop_rel(sld.rId)
                ids.remove(sld)
        self.W, self.H = self.prs.slide_width, self.prs.slide_height
        self.main = []     # (slide, seconds)
        self.backup = []   # (slide, question)

    def layout(self, role):
        if not self.tum:
            return self.prs.slide_layouts[{"title": 0, "content": 1, "lead": 1, "two": 3, "section": 2}[role]]
        want = {"title": ("Start", 0), "content": ("Inhalt", 3), "lead": ("Inhalt + Text", 3),
                "two": ("zwei Inhalte", 3), "section": ("Kapiteltrenner", 4)}[role]
        return [l for l in self.prs.slide_masters[want[1]].slide_layouts if l.name == want[0]][0]

    def slide(self, role, title, seconds=None, question=None, notes=""):
        s = self.prs.slides.add_slide(self.layout(role))
        s.shapes.title.text = title
        if seconds is not None:
            self.main.append((s, seconds))
        if question is not None:
            self.backup.append((s, question))
        marker = f"⏱ {seconds} s\n" if seconds is not None else f"Backup for: {question}\n" if question else ""
        s.notes_slide.notes_text_frame.text = marker + notes
        if role not in ("title", "section"):
            self.footer(s)
        return s

    def ph(self, s, role):
        if not self.tum and role == "lead":
            box = getattr(s, "_lead", None) or s.shapes.add_textbox(Emu(int(self.W * 0.05)), Emu(int(self.H * 0.2)),
                                                                    Emu(int(self.W * 0.9)), Pt(40))
            s._lead = box
            return box
        idx = ({"body": 1, "lead": 13, "left": 14, "right": 15, "sub": 10} if self.tum
               else {"body": 1, "lead": 1, "left": 1, "right": 2, "sub": 1})[role]
        for p in s.placeholders:
            if p.placeholder_format.idx == idx:
                return p
        raise KeyError(role)

    def area(self, s, role):
        p = self.ph(s, role)
        return p.left, p.top, p.width, p.height

    def drop(self, s, role):
        p = self.ph(s, role)
        geo = p.left, p.top, p.width, p.height
        p._element.getparent().remove(p._element)
        return geo

    def footer(self, s):
        size = Pt(8)
        box = s.shapes.add_textbox(Emu(int(self.W * 0.033)), Emu(int(self.H * 0.935)), Emu(int(self.W * 0.75)), Pt(14))
        run = box.text_frame.paragraphs[0].add_run()
        run.text = f"{AUTHORS} (TUM) | {COURSE} | {self.f['date_presentation']}"
        run.font.size, run.font.name = size, FONT
        box.name = "footer"
        n = s.shapes.add_textbox(Emu(int(self.W * 0.85)), Emu(int(self.H * 0.935)), Emu(int(self.W * 0.115)), Pt(14))
        n.name = "slide-number"
        p = n.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.RIGHT
        r = p.add_run()
        r.text = str(len(self.prs.slides))
        r.font.size, r.font.name = size, FONT

    def bullets(self, frame, items, size=18):
        """items: strings or (level, string); a string starting with '!' is set bold."""
        tf = frame.text_frame
        tf.clear()
        tf.word_wrap = True
        first = True
        for item in items:
            level, text = item if isinstance(item, tuple) else (0, item)
            p = tf.paragraphs[0] if first else tf.add_paragraph()
            first = False
            p.level = level
            bold = text.startswith("!")
            r = p.add_run()
            r.text = text.lstrip("!")
            r.font.size = Pt(size - 3 * level)
            r.font.name = FONT
            r.font.bold = bold
            if bold:
                r.font.color.rgb = BLUE
        return tf

    def text(self, s, geo, lines, size=16, color=None, bold=False, align=None):
        box = s.shapes.add_textbox(*geo)
        tf = box.text_frame
        tf.word_wrap = True
        for i, line in enumerate(lines):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            if align:
                p.alignment = align
            r = p.add_run()
            r.text = line
            r.font.size, r.font.name, r.font.bold = Pt(size), FONT, bold
            if color is not None:
                r.font.color.rgb = color
        return box

    def table(self, s, geo, rows, widths=None, size=14, highlight=()):
        """rows[0] is the header. A table without fill or grid, as the master's 'Tabelle – Beispiel 1'."""
        x, y, w, h = geo
        t = s.shapes.add_table(len(rows), len(rows[0]), x, y, w, Emu(min(h, Pt(26) * len(rows)))).table
        t._tbl.tblPr.find(A_NS + "tableStyleId").text = TABLE_STYLE
        if widths:
            for i, frac in enumerate(widths):
                t.columns[i].width = Emu(int(w * frac))
        for i, row in enumerate(rows):
            for j, value in enumerate(row):
                c = t.cell(i, j)
                c.text = value
                c.margin_left = c.margin_right = Pt(4)
                for p in c.text_frame.paragraphs:
                    if j > 0:
                        p.alignment = PP_ALIGN.RIGHT
                    for r in p.runs:
                        r.font.size, r.font.name = Pt(size), FONT
                        r.font.bold = i == 0 or i in highlight
                        r.font.color.rgb = BLUE if i == 0 or i in highlight else BLACK
        return t

    def split(self, s, lead, items, size=17, left=0.44):
        """Lead line on top, bullets on the left, and the area on the right returned for a chart."""
        self.bullets(self.ph(s, "lead"), lead if isinstance(lead, list) else [lead], size=16)
        x, y, w, h = self.drop(s, "body")
        lw = int(w * left)
        box = s.shapes.add_textbox(x, y, Emu(lw), h)
        self.bullets(box, items, size=size)
        return x + Emu(lw), y, Emu(w - lw), h

    def flow(self, s, geo, labels, fill=BLUE, size=12, sub=None):
        """Boxes left to right joined by arrows: a pipeline drawn in the TUM blues."""
        from pptx.enum.shapes import MSO_SHAPE
        x, y, w, h = geo
        n = len(labels)
        gap = int(w * 0.04)
        bw = (w - gap * (n - 1)) // n
        for i, label in enumerate(labels):
            bx = x + i * (bw + gap)
            box = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, bx, y, bw, h)
            box.fill.solid()
            box.fill.fore_color.rgb = fill if not isinstance(fill, list) else fill[i]
            box.line.fill.background()
            tf = box.text_frame
            tf.word_wrap = True
            lines = [label] + ([sub[i]] if sub else [])
            for j, line in enumerate(lines):
                p = tf.paragraphs[0] if j == 0 else tf.add_paragraph()
                p.alignment = PP_ALIGN.CENTER
                r = p.add_run()
                r.text = line
                r.font.size, r.font.name, r.font.bold = Pt(size if j == 0 else size - 2), FONT, j == 0
                r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
            if i < n - 1:
                a = s.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, bx + bw + gap // 6, y + h // 2 - gap // 3, gap * 2 // 3, gap * 2 // 3)
                a.fill.solid()
                a.fill.fore_color.rgb = GREY
                a.line.fill.background()

    def chart(self, s, geo, kind, categories, series, colors, number_format=None, labels=True, legend=True, size=12,
              axis_title=None):
        """series: [(name, [fact keys])]: every plotted value is a fact."""
        number_format = number_format or NUMBER_FORMAT
        data = CategoryChartData(number_format=number_format)
        data.categories = categories
        for name, keys in series:
            data.add_series(name, [self.f.value(k) for k in keys])
        gf = s.shapes.add_chart(kind, *geo, data)
        ch = gf.chart
        ch.font.name, ch.font.size = FONT, Pt(size)
        ch.has_title = False
        ch.has_legend = legend and len(series) > 1
        if ch.has_legend:
            ch.legend.position = XL_LEGEND_POSITION.TOP
            ch.legend.include_in_layout = False
        for plot in ch.plots:
            if labels:
                plot.has_data_labels = True
                plot.data_labels.number_format = number_format
                plot.data_labels.number_format_is_linked = False
                plot.data_labels.font.size = Pt(size - 1)
            for ser, color in zip(plot.series, colors):
                fmt = ser.format
                if kind in (XL_CHART_TYPE.LINE_MARKERS, XL_CHART_TYPE.LINE):
                    fmt.line.color.rgb = color
                    fmt.line.width = Pt(2.5)
                    ser.marker.format.fill.solid()
                    ser.marker.format.fill.fore_color.rgb = color
                    ser.marker.format.line.color.rgb = color
                    ser.smooth = False
                else:
                    fmt.fill.solid()
                    fmt.fill.fore_color.rgb = color
            if labels and kind in (XL_CHART_TYPE.LINE_MARKERS,):
                plot.data_labels.position = XL_LABEL_POSITION.ABOVE
        va = ch.value_axis
        va.has_major_gridlines = False
        va.tick_labels.font.size = Pt(size - 1)
        va.format.line.color.rgb = GREY
        if axis_title:
            va.has_title = True
            va.axis_title.text_frame.text = axis_title
            va.axis_title.text_frame.paragraphs[0].runs[0].font.size = Pt(size - 1)
            va.axis_title.text_frame.paragraphs[0].runs[0].font.bold = False
        ca = ch.category_axis
        ca.tick_labels.font.size = Pt(size - 1)
        ca.format.line.color.rgb = GREY
        return ch


def sampling_steps(f):
    """Fact keys of the sampling steps, shortest first."""
    return sorted((k for k in f.items if k.startswith("sampling_") and k.endswith("_step")), key=f.value)


def calibration_minutes(f):
    return [k.removeprefix("cal_minutes_") for k in sorted((k for k in f.items if k.startswith("cal_minutes_")), key=f.value)]


def build(f, template=None, out=OUT):
    d = Deck(template, f)
    W, H = d.W, d.H
    v = f.__getitem__

    # 1 ---------------------------------------------------------------- title
    s = d.slide("title", "Predicting server power from inside a VM", TIMES[0], notes=(
        "We built a model that tells a Kubernetes node how many watts it draws, using only what a virtual machine "
        "can see. This talk is the story of how we got there, and mostly of what we got wrong on the way."))
    d.bullets(d.ph(s, "sub"), [AUTHORS, f"{COURSE} · TUM School of CIT", f"{v('date_presentation')}"], size=16)
    if d.tower:
        blob, x, y, w, h = d.tower
        s.shapes.add_picture(io.BytesIO(blob), x, y, w, h)

    # 2 ---------------------------------------------------------------- the question
    s = d.slide("content", "The question", TIMES[1], notes=(
        "Cloud tenants cannot read power counters: RAPL and the BMC sit below the hypervisor. So we predict the "
        "node's package and DRAM power from counters a VM does see, and split it across pods. The ISE lab gives us "
        "bare-metal truth to learn from: two Xeon servers whose RAPL counters we record next to the VM-visible ones."))
    d.bullets(d.ph(s, "body"), [
        "!A VM cannot read its power: RAPL is below the hypervisor",
        "Predict package and DRAM watts per node, then split them across pods",
        "Inputs: only counters a VM sees, CPU time, cache misses, disk busy time",
        "Truth: RAPL on bare metal, two Xeon Silver 4114 servers (sut-01, sut-02), Kubernetes with Prometheus",
        f"Online and offline, inference below {v('req_latency_ms')} ms, "
        f"sampling every {v('req_sampling_lo')}–{v('req_sampling_hi')} s",
    ], size=17)
    d.flow(s, (Emu(int(W * 0.035)), Emu(int(H * 0.68)), Emu(int(W * 0.93)), Emu(int(H * 0.15))),
           ["VM counters", "Linear model", "Node watts", "Pod watts"],
           sub=["CPU, cache, disk", "per zone", "package, DRAM", "CPU share"], fill=[MID, BLUE, BLUE, DARK])

    # 3 ---------------------------------------------------------------- the journey
    versions = factsmod.lineage()
    per_day = {}
    for i, (h, day, _) in enumerate(versions):
        per_day[day] = i  # the last version of each day
    idx = list(per_day.values())
    s = d.slide("lead", "Our journey in one chart", TIMES[2], notes=(
        f"Every version of the model we ever committed, {v('model_versions')} of them, replayed on today's test set: "
        f"{v('test_steps')} ten-second steps the models never trained on, scored against RAPL. Shown is the last "
        "version of each day. The circled numbers are the pitfalls of the next slides. Note the bumps: the "
        f"VM-compatible model of {v('v1_label')} was no better than the one that read the clock, and DRAM got worse "
        f"on {v('v3_label')}, a feature fitted on one machine and on lagging labels."))
    tf = d.bullets(d.ph(s, "lead"), [
        f"!Mean absolute error of every model version, replayed on the same {v('test_steps')} test steps",
        f"① {v('v6_label')} cache misses · ② {v('v7_label')} RAPL labels · ③ ④ {v('v8_label')} disk input, "
        "tuning profiles",
    ], size=15)
    geo = d.drop(s, "body")
    d.chart(s, geo, XL_CHART_TYPE.LINE_MARKERS, [v(f"v{i}_label") for i in idx],
            [("Package (W)", [f"v{i}_package_mae" for i in idx]), ("DRAM (W)", [f"v{i}_dram_mae" for i in idx])],
            [BLUE, ORANGE], axis_title="MAE (W)")

    # 4 ---------------------------------------------------------------- how we worked
    s = d.slide("two", "How we worked", TIMES[3], notes=(
        "Two things made the journey measurable. First, every step is one command, so a lab run is booked, recorded, "
        "fetched and registered without hand work. Second, a registry says for every job whether it is training, "
        "test or locked data, so we could not quietly tune on our test set. Blind data was looked at exactly once."))
    left = d.area(s, "left")
    right = d.area(s, "right")
    d.drop(s, "left")
    d.drop(s, "right")
    x, y = left[0], left[1]
    w = right[0] + right[2] - x
    d.text(s, (x, y, w, Pt(24)), ["One command per step"], size=17, color=BLUE, bold=True)
    d.flow(s, (x, y + Pt(30), w, Pt(70)), ["Record", "Fetch", "Train", "Evaluate", "Deploy"],
           sub=["make lab-run", "make lab-run", "make models", "make eval", "kubectl apply"],
           fill=[MID, MID, BLUE, BLUE, DARK], size=13)
    box = s.shapes.add_textbox(x, y + Pt(125), Emu(w), Pt(200))
    d.bullets(box, [
        "!Data with roles",
        f"{v('lab_snapshots')} lab runs, {v('lab_hours')} h of jobs, {v('workloads')} workloads, both tunings",
        f"Train {v('steps_train')} steps · test {v('steps_test')} · locked {v('steps_locked')}",
        "Locked data is scored only at milestones; blind data once",
        f"{v('commits')} commits since {v('first_commit')}: Richard {v('commits_richard')}, Yorick {v('commits_yorick')}",
    ], size=17)

    # 5 ---------------------------------------------------------------- pitfall 1
    s = d.slide("lead", "① CPU time is not enough", TIMES[4], notes=(
        f"Our first model on {v('v0_label')} used the CPU clock frequency, which a VM cannot read, so it had to go. "
        f"The CPU-only model that replaced it misses everything memory does: DRAM is off by {v('cpu_only_dram_mae')} W. "
        f"Cache misses, readable in a VM with a virtual PMU, which the course confirmed, cut the error on "
        f"{v('v6_label')} to {v('v6_package_mae')} W package and {v('v6_dram_mae')} W DRAM."))
    d.bullets(d.ph(s, "lead"), ["!Memory traffic is invisible in CPU time; cache misses make it visible"], size=16)
    geo = d.drop(s, "body")
    d.chart(s, geo, XL_CHART_TYPE.COLUMN_CLUSTERED,
            ["CPU + clock (not in a VM)", "CPU time only", "+ cache misses"],
            [("Package (W)", ["v0_package_mae", "v1_package_mae", "v6_package_mae"]),
             ("DRAM (W)", ["v0_dram_mae", "v1_dram_mae", "v6_dram_mae"])],
            [BLUE, ORANGE], axis_title="MAE (W)")

    # 6 ---------------------------------------------------------------- pitfall 2
    s = d.slide("lead", "② Our ground truth was lagging", TIMES[5], notes=(
        f"Until {v('v7_label')} we trained on Kepler, the course's power exporter. Its cache lived "
        f"{v('kepler_stale_lab_s')} s, longer than the {v('kepler_scrape_s')} s scrape, so it repeated its previous "
        f"value at {v('kepler_before_repeat')} % of steps and lagged every load change. We even adopted a smoothing "
        "step that fitted this lag, and dropped it once we compared against the RAPL counters themselves. "
        f"With staleness {v('kepler_stale_ours_s')} s Kepler matches RAPL. Lesson: check the labels before the model."))
    geo = d.split(s, "!Kepler served cached values; RAPL counters did not", [
        f"Lab setting {v('kepler_stale_lab_s')} s, scrape {v('kepler_scrape_s')} s",
        f"So Kepler repeated itself at {v('kepler_before_repeat')} % of steps",
        "We fitted a smoothing step to that lag, then threw it out",
        f"Fix: RAPL labels, staleness {v('kepler_stale_ours_s')} s",
        f"Model: {v('v7_package_mae')} W package, {v('v7_dram_mae')} W DRAM",
    ], size=16)
    d.chart(s, geo, XL_CHART_TYPE.COLUMN_CLUSTERED, ["Lab setting", "Our setting"],
            [("Kepler vs RAPL, package (W)", ["kepler_before_mae", "kepler_after_mae"])],
            [BLUE], legend=False, axis_title="Kepler vs RAPL, MAE (W)", number_format="0.00")

    # 7 ---------------------------------------------------------------- pitfall 3
    s = d.slide("lead", "③ Idle is not zero, light load is not idle", TIMES[6], notes=(
        "At idle, CPU share is near zero for everything, so the model could not tell an idle server from one "
        "waiting on its disk, as the SQLite app does. Two inputs fixed it: an awake term, one minus e to the minus "
        "CPU share over a scale, for the jump out of deep sleep, and disk busy time, which only counts when the CPU "
        "is close to idle."))
    d.bullets(d.ph(s, "lead"), [
        "!Awake term for the wake-up, disk busy time for I/O waits",
    ], size=16)
    geo = d.drop(s, "body")
    d.chart(s, geo, XL_CHART_TYPE.COLUMN_CLUSTERED, ["Idle phases", "SQLite app"],
            [("Before disk input (W)", ["idle_before_package", "sqlite_before_package"]),
             ("After (W)", ["idle_after_package", "sqlite_after_package"])],
            [LIGHT, BLUE], axis_title="Package MAE (W)")

    # 8 ---------------------------------------------------------------- pitfall 4
    s = d.slide("lead", "④ One machine, two power curves", TIMES[7], notes=(
        f"The lab runs the same servers in two tunings. Clean-room pins every core at one frequency: idle package "
        f"{v('tuning_idle_cleanroom')} W instead of {v('tuning_idle_default')} W. A VM is not told which one it runs on. "
        f"Cycles per reference cycle tell: {v('cycles_default')} on default, {v('cycles_cleanroom')} on clean-room. "
        f"Our first rule averaged every step with {v('detect_old_minload')} % CPU or more and misfired on light load; "
        f"averaging only steps with {v('detect_new_minload')} % CPU over {v('detect_window_s')} s fixed it."))
    geo = d.split(s, "!A VM is not told its tuning; its cycle counters tell", [
        f"Cycles per reference cycle: {v('cycles_default')} default, {v('cycles_cleanroom')} clean-room",
        f"First rule (load ≥ {v('detect_old_minload')} %): right on {v('detect_old_acc')} % of steps",
        f"Load ≥ {v('detect_new_minload')} %, {v('detect_window_s')} s window: {v('detect_new_acc')} %",
        f"Clean-room test: {v('cr_package_mae')} W package",
    ], size=16)
    d.chart(s, geo, XL_CHART_TYPE.COLUMN_CLUSTERED, ["Idle", "Full load"],
            [("Default (W)", ["tuning_idle_default", "tuning_full_default"]),
             ("Clean-room (W)", ["tuning_idle_cleanroom", "tuning_full_cleanroom"])],
            [BLUE, LIGHT], axis_title="Package power, median (W)", number_format="0")

    # 9 ---------------------------------------------------------------- online
    steps = sampling_steps(f)
    s = d.slide("lead", "Online in the cluster", TIMES[8], notes=(
        "The model runs as a DaemonSet with a metrics endpoint that Prometheus scrapes, and picks its coefficients "
        "from the CPU model and board. Yorick's pod split hands each pod its CPU share of the active watts and never "
        f"more than the node has. Against Kepler's own per-pod numbers the error is {v('pod_pkg_mae')} W per pod."))
    geo = d.split(s, "!A DaemonSet with /metrics; coefficients picked by CPU model and board", [
        f"One step: {v('latency_median_ms')} ms median, {v('latency_max_ms')} ms worst "
        f"(limit {v('req_latency_ms')} ms)",
        f"Per pod (Yorick): {v('pod_pkg_mae')} W package, {v('pod_dram_mae')} W DRAM against Kepler",
        f"Pods above the node's active watts: {v('pod_over_before')} → {v('pod_over_after')} steps",
    ], size=16)
    d.chart(s, geo, XL_CHART_TYPE.LINE_MARKERS, [f"{v(k)} s" for k in steps],
            [("Package (W)", [k.replace("_step", "_pkg") for k in steps]),
             ("DRAM (W)", [k.replace("_step", "_dram") for k in steps])],
            [BLUE, ORANGE], axis_title="MAE by sampling step (W)", number_format="0.00")

    # 10 --------------------------------------------------------------- pitfall 5
    s = d.slide("lead", "⑤ A model does not travel", TIMES[9], notes=(
        f"On {v('date_new_hardware')} we get {v('new_hardware_hours')} hours on hardware we have never seen, so we "
        f"tried two machines of our own: Yorick's home server with an i7-8700 and a laptop. Our Xeon model is off by "
        f"{v('zeus_xeon_package_mae')} W on the server and {v('laptop_xeon_mae')} W on the laptop; scaling or shifting "
        f"it does not help either, because the shape of the curve differs. {v('laptop_train_min')} minutes of the laptop's own "
        f"data, through the same pipeline, give {v('laptop_own_mae')} W. A second test on the lab data says "
        f"{v('cal_minutes_10')} minutes per workload come close to all the data: {v('cal_def_10_refit_pkg')} W against "
        f"{v('cal_def_all_refit_pkg')} W."))
    d.bullets(d.ph(s, "lead"), [
        f"!Package MAE on two machines outside the lab; only the laptop has {v('laptop_train_min')} min of its own data",
    ], size=16)
    geo = d.drop(s, "body")
    d.chart(s, geo, XL_CHART_TYPE.BAR_CLUSTERED,
            ["Laptop: own data", "Laptop: fallback", "Laptop: Xeon model", "i7-8700 server: fallback",
             "i7-8700 server: Xeon model"],
            [("Package MAE (W)", ["laptop_own_mae", "laptop_fallback_mae", "laptop_xeon_mae",
                                  "zeus_fallback_package_mae", "zeus_xeon_package_mae"])],
            [BLUE], legend=False, axis_title="MAE (W)")

    # 11 --------------------------------------------------------------- where we stand
    s = d.slide("lead", "Where we stand", TIMES[10], notes=(
        f"On {v('test_steps')} test steps the model is within {v('now_package_mae')} W on package and "
        f"{v('now_dram_mae')} W on DRAM, and {v('now_package_energy')} % on package energy over a run. That is "
        f"{v('improvement_package')} times better than CPU time alone. The Hotel Reservation app, a multi-tier "
        "application we never trained on, was scored blind, once."))
    d.bullets(d.ph(s, "lead"), [f"!Against RAPL, on data the model never trained on: {v('improvement_package')}× "
                                 "better than CPU time alone"], size=16)
    geo = d.area(s, "body")
    d.drop(s, "body")
    d.table(s, geo, [
        ["", "Package MAE", "DRAM MAE", "Energy (package)"],
        ["Test rounds, default tuning", f"{v('now_package_mae')} W", f"{v('now_dram_mae')} W", f"{v('now_package_energy')} %"],
        ["Test rounds, clean-room", f"{v('cr_package_mae')} W", f"{v('cr_dram_mae')} W", ""],
        ["Blind: Hotel Reservation", f"{v('hotel_package_mae')} W", f"{v('hotel_dram_mae')} W", f"{v('hotel_package_energy')} %"],
        ["CPU time only, for comparison", f"{v('cpu_only_package_mae')} W", f"{v('cpu_only_dram_mae')} W", ""],
    ], widths=[0.43, 0.19, 0.17, 0.21], size=14, highlight=(1,))

    # 12 --------------------------------------------------------------- lessons
    s = d.slide("content", "What we would tell the next team", TIMES[11], notes=(
        "Four lessons, each paid for with a pitfall. And what comes next: the slot on new hardware, the competition, "
        "and the report."))
    d.bullets(d.ph(s, "body"), [
        "!Check the labels before the model",
        (1, "Our biggest error was in the ground truth, not the regression"),
        "!Keep blind data blind",
        (1, "A registry with roles, locked data scored only at milestones"),
        "!Measure on the machine you predict",
        (1, "Models do not transfer; calibration data does"),
        "!Make every step one command",
        (1, "A lab run, a retrain, this deck"),
        f"Next: new hardware on {v('date_new_hardware')}, competition, report on {v('date_report')}",
    ], size=17)

    # 13 --------------------------------------------------------------- questions
    s = d.slide("section", "Thank you. Questions?", TIMES[12], notes="")
    d.text(s, (Emu(int(W * 0.035)), Emu(int(H * 0.55)), Emu(int(W * 0.9)), Pt(60)),
           [REPO, AUTHORS], size=18, color=RGBColor(0xFF, 0xFF, 0xFF))

    backup(d, f)
    return d


def backup(d, f):
    v = f.__getitem__

    def two(q, title, left, right, notes=""):
        s = d.slide("two", title, question=q, notes=notes)
        d.bullets(d.ph(s, "left"), left, size=15)
        d.bullets(d.ph(s, "right"), right, size=15)

    def one(q, title, items, notes=""):
        s = d.slide("content", title, question=q, notes=notes)
        d.bullets(d.ph(s, "body"), items, size=16)

    def table(q, title, lead, rows, widths, notes=""):
        s = d.slide("lead", title, question=q, notes=notes)
        d.bullets(d.ph(s, "lead"), [lead], size=14)
        geo = d.area(s, "body")
        d.drop(s, "body")
        d.table(s, geo, rows, widths=widths, size=12)

    d.slide("section", "Backup", notes="Questions we expect, one slide each.")

    table("Why a linear model and not a neural network?", "Why linear regression",
          "Few inputs, each with a physical meaning; it extrapolates to loads it has not seen",
          [["Input", "Package (W per unit)", "DRAM (W per unit)"],
           ["Intercept", v("coef_package_intercept"), v("coef_dram_intercept")],
           ["CPU share", v("coef_package_ratio"), "–"],
           ["Awake", v("coef_package_awake"), v("coef_dram_awake")],
           ["Cache misses (GB/s)", v("coef_package_miss_gbps"), v("coef_dram_miss_gbps")],
           ["Disk busy (idle CPU) / disk busy", v("coef_package_disk_idle"), v("coef_dram_disk_busy")],
           ["Awake scale", v("coef_package_awake_scale"), v("coef_dram_awake_scale")]],
          [0.5, 0.25, 0.25])

    table("Which counters does it read, and does a VM see them?", "Inputs and where they come from",
          "All from node-exporter in the VM; hardware counters need a virtual PMU (confirmed by the course)",
          [["Input", "Metric", "In a VM"],
           ["CPU share, awake", "node_cpu_seconds_total", "yes"],
           ["Cache misses", "node_perf_cache_misses_total", "with vPMU"],
           ["Disk busy time", "node_disk_io_time_seconds_total", "yes (own disk)"],
           ["Tuning profile", "node_perf_cpucycles_total / ref", "with vPMU"],
           ["Per-pod CPU", "container_cpu_usage_seconds_total", "yes"]],
          [0.25, 0.53, 0.22])

    two("What is your ground truth, and why not Kepler?", "Ground truth: RAPL",
        ["!RAPL energy counters",
         "Read by node-exporter on the bare-metal SUTs",
         "Package and DRAM, the zones these CPUs have",
         "The course scorer's zones are the same"],
        ["!Kepler compared",
         f"Lab default: repeats at {v('kepler_before_repeat')} % of steps, {v('kepler_before_mae')} W off",
         f"Staleness {v('kepler_stale_ours_s')} s: {v('kepler_after_repeat')} %, {v('kepler_after_mae')} W off",
         "Wall power exists only for another server"])

    one("How exact is RAPL itself?", "RAPL as the reference", [
        "We treat RAPL as truth, as the course scorer does",
        "We did not validate it against wall power: the SUTs have no wall meter",
        "Our error is error against RAPL, not against the socket"])

    two("How do you split power across pods?", "Per-pod split (Yorick)",
        ["!Rule",
         "Each pod gets its CPU share of the zone's active watts",
         "Denominator: node busy time or summed pod time, whichever is larger",
         "Never more than the node's active watts"],
        ["!Against Kepler's per-pod numbers",
         f"Package {v('pod_pkg_mae')} W (before {v('pod_pkg_mae_before')})",
         f"DRAM {v('pod_dram_mae')} W (before {v('pod_dram_mae_before')})",
         f"Energy {v('pod_pkg_energy')} % package",
         "No independent per-pod truth exists"])

    two("How do you avoid tuning on your test data?", "Train, test, locked",
        ["!snapshots/index.csv",
         f"Train: {v('steps_train')} steps",
         f"Test: {v('steps_test')} steps",
         f"Locked: {v('steps_locked')} steps, scored at milestones only"],
        ["!Held-out checks",
         "Every fit prints its error with each workload left out",
         "Blind workloads (image app, Hotel) scored once",
         "Every model version in this deck is replayed on the same test set"])

    table("How good is it per workload?", "Error per workload (test rounds, default tuning)",
          "MAE against RAPL; energy error over each run",
          [["Workload", "Package", "DRAM", "Energy (package)"]] +
          [[name, f"{v(f'job_{key}_package_mae')} W", f"{v(f'job_{key}_dram_mae')} W", f"{v(f'job_{key}_package_energy')} %"]
           for name, key in (("CPU-bound", "cpu_bound"), ("Memory-bound", "memory_bound"), ("I/O-bound", "io_bound"),
                             ("SQLite app", "sqlite_app"), ("Image app", "image_app"), ("Mixed", "mixed"))],
          [0.4, 0.2, 0.2, 0.2])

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

    table("Do the two lab machines differ?", "Error per machine", "Same model, both SUTs",
          [["Machine", "Package", "DRAM", "DRAM energy"]] +
          [[n, f"{v(f'node_{k}_package_mae')} W", f"{v(f'node_{k}_dram_mae')} W", f"{v(f'node_{k}_dram_energy')} %"]
           for n, k in (("sut-01", "sut_01"), ("sut-02", "sut_02"))],
          [0.4, 0.2, 0.2, 0.2])

    two("How exactly is the tuning profile detected?", "Profile detection",
        ["!Rule (powermodel.Profile)",
         f"Mean cycles per reference cycle over {v('detect_window_s')} s",
         f"Only steps with ≥ {v('detect_new_minload')} % CPU count",
         f"Below {v('detect_new_threshold')}: clean-room, else default",
         "Keeps its answer through idle"],
        ["!Measured",
         f"Default {v('cycles_default')}, clean-room {v('cycles_cleanroom')} (median)",
         f"Right on {v('detect_new_acc')} % of {v('detect_steps')} steps",
         f"Single steps reach {v('cycles_default_low')} on default: the window matters"])

    one("What if the tuning changes during a run?", "A tuning change", [
        f"The window covers the last {v('detect_window_s')} s of loaded steps",
        "After a change, the new profile wins once it holds the majority of the window",
        "Idle steps do not count, so idle cannot flip the profile",
        "Never seen in the lab: tuning is set per booking"])

    table("Does it work at other sampling rates?", "Sampling rates",
          "Same coefficients, inputs averaged over the step; against RAPL over the same window",
          [["Step", "Package", "DRAM", "Energy (package)"]] +
          [[f"{v(k)} s", f"{v(k.replace('_step', '_pkg'))} W", f"{v(k.replace('_step', '_dram'))} W",
            f"{v(k.replace('_step', '_pkg') + '_energy')} %"] for k in sampling_steps(f)],
          [0.25, 0.25, 0.25, 0.25])

    one("How fast is one prediction?", "Latency", [
        f"Requirement: below {v('req_latency_ms')} ms",
        f"Fetch the inputs and predict one step: {v('latency_median_ms')} ms median, {v('latency_max_ms')} ms worst",
        "Measured on a laptop against a served snapshot; most of it is the Prometheus queries",
        f"Training: {v('train_seconds')} s per coefficient file, {v('train_reproduces')} (limit {v('req_training_h')} h)"])

    two("What happens on hardware you have never seen?", "Unknown hardware",
        ["!Selection",
         "--cpu-model and --machine-type pick the file from hardware.json",
         f"{v('hardware_entries')} machines registered: the lab SUTs and the laptop",
         "Unknown: fallback model and a warning in the log"],
        ["!Laptop (i5-13500H)",
         f"Xeon model: {v('laptop_xeon_mae')} W, energy {v('laptop_xeon_energy')} %",
         f"Fallback: {v('laptop_fallback_mae')} W",
         f"Own data: {v('laptop_own_mae')} W, energy {v('laptop_own_energy')} %",
         "!Server (i7-8700, Yorick)",
         f"Xeon model: {v('zeus_xeon_package_mae')} W, energy {v('zeus_xeon_energy')} %",
         f"Fallback: {v('zeus_fallback_package_mae')} W"])

    table("How much data does new hardware need?", "Calibration data",
          "The other tuning stands in for new hardware; first minutes of every training job; package MAE",
          [["Per job", "Clean-room target", "Default target"],
           ["None (other model)", f"{v('cal_cr_none_pkg')} W", f"{v('cal_def_none_pkg')} W"],
           *[[f"Refit on {v(f'cal_minutes_{m}')} min", f"{v(f'cal_cr_{m}_refit_pkg')} W", f"{v(f'cal_def_{m}_refit_pkg')} W"]
             for m in calibration_minutes(f)],
           ["Refit, all data", f"{v('cal_cr_all_refit_pkg')} W", f"{v('cal_def_all_refit_pkg')} W"]],
          [0.4, 0.3, 0.3])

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
    ap.add_argument("--template", default=os.environ.get("TUM_TEMPLATE", TEMPLATE if os.path.exists(TEMPLATE) else None))
    ap.add_argument("--draft", action="store_true", help="build without the TUM master (plain layouts)")
    ap.add_argument("--refresh", action="store_true", help="recompute the lab facts even if their inputs did not change")
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()
    if not a.template and not a.draft:
        sys.exit("no TUM master: pass --template <TUM_Praesentation.pptx> (myTUM, corporate design) or --draft")
    f = factsmod.build(refresh=a.refresh)
    d = build(f, None if a.draft else os.path.expanduser(a.template), a.out)
    d.prs.save(a.out)
    total = sum(t for _, t in d.main)
    print(f"wrote {a.out}: {len(d.main)} main slides ({total // 60} min {total % 60} s), {len(d.backup)} backup slides")


if __name__ == "__main__":
    main()
