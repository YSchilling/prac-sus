#!/usr/bin/env python3
"""Check the deck: every number has a source, and the talk fits its slot. make slides-check.

    .venv/bin/python presentation/check.py [presentation/presentation.pptx] [--list]

Fails if
- build.py types a number into slide text (any digit in a string literal of build() or backup(),
  apart from names like sut-01, FR3 or a commit hash);
- the deck shows a number that no fact in presentation/facts.py produced, or a chart value
  that is not a fact's value;
- presentation/facts.json is stale: an input of the lab facts changed since it was computed
  (make slides recomputes it);
- the main part is not 11-13 minutes by its speaker-note timings, or has more than 13 slides;
- the expected questions and the backup slides do not match one to one (20 of each).
--list prints every number on every slide with the fact and source behind it.
"""
import argparse
import ast
import os
import re
import subprocess
import sys

from pptx import Presentation

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import facts as factsmod  # noqa: E402

NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
# Names that contain digits but are not numbers.
IDENTIFIERS = [r"\bsut-0\d\b", r"\bN?FR\d\b", r"\bXeon Silver \d+\b", r"\bi\d-\d+[A-Z]*\b", r"\b[0-9a-f]{7}\b"]
TIMING = re.compile(r"^⏱ (\d+) s$", re.M)
BACKUP = re.compile(r"^Backup for: (.+)$", re.M)
NOT_TEXT_KWARGS = {"number_format"}
MAIN_SECONDS = (11 * 60, 13 * 60)
MAIN_SLIDES = 13
QUESTIONS = 20


def strip_identifiers(text):
    hashes = []
    for pattern in IDENTIFIERS:
        for m in re.finditer(pattern, text):
            if re.fullmatch(r"[0-9a-f]{7}", m.group(0)):
                hashes.append(m.group(0))
        text = re.sub(pattern, " ", text)
    return text, hashes


def typed_numbers(path=os.path.join(HERE, "build.py")):
    """Digits in string literals that end up on slides: build(), backup() and the text constants."""
    tree = ast.parse(open(path).read())
    found = []
    skip = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg in NOT_TEXT_KWARGS:
            skip.add(id(node.value))
    scopes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ("build", "backup")]
    scopes += [n for n in tree.body if isinstance(n, ast.Assign) and any(
        isinstance(t, ast.Name) and t.id in ("AUTHORS", "COURSE", "REPO") for t in n.targets)]
    for scope in scopes:
        doc = ast.get_docstring(scope) if isinstance(scope, ast.FunctionDef) else None
        for node in ast.walk(scope):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip:
                if node.value == doc or re.fullmatch(r"[a-z][a-z0-9_]*", node.value):
                    continue  # a docstring, or a fact key such as v0_label: never shown
                text, _ = strip_identifiers(node.value)
                if re.search(r"\d", text):
                    found.append((node.lineno, node.value))
    return found


def deck_text(prs):
    """[(slide number, where, text)] for every text the audience or the speaker sees, and chart values."""
    out, values = [], []
    for i, s in enumerate(prs.slides, 1):
        for shape in s.shapes:
            if shape.name == "slide-number":
                continue
            if shape.has_text_frame:
                out.append((i, "text", shape.text_frame.text))
            if shape.has_table:
                for row in shape.table.rows:
                    for cell in row.cells:
                        out.append((i, "table", cell.text))
            if shape.has_chart:
                for plot in shape.chart.plots:
                    out.append((i, "chart", " | ".join(str(c) for c in plot.categories)))
                    for ser in plot.series:
                        out.append((i, "chart", ser.name))
                        values += [(i, ser.name, v) for v in ser.values]
        notes = s.notes_slide.notes_text_frame.text if s.has_notes_slide else ""
        out.append((i, "notes", TIMING.sub("", BACKUP.sub("", notes))))
    return out, values


def check(deck, f, listing=False):
    problems = []
    for line, text in typed_numbers():
        problems.append(f"build.py:{line}: number typed into slide text: {text!r}")
    if factsmod.lab_inputs() != factsmod.stored().get("lab_inputs"):
        problems.append("presentation/facts.json is stale: an input changed since the lab facts were computed (make slides)")

    tokens = {}
    for key, item in f.items.items():
        for t in NUMBER.findall(strip_identifiers(item["text"])[0]):
            tokens.setdefault(t, []).append(key)
    prs = Presentation(deck)
    texts, values = deck_text(prs)
    rows, hashes = [], set()
    for slide, where, text in texts:
        plain, hs = strip_identifiers(text)
        hashes.update(hs)
        for t in NUMBER.findall(plain):
            keys = tokens.get(t)
            rows.append((slide, where, t, keys))
            if not keys:
                problems.append(f"slide {slide} ({where}): {t} has no source in facts: {text[:80]!r}")
    fact_values = [it["value"] for it in f.items.values() if isinstance(it["value"], (int, float))]
    for slide, series, value in values:
        if not any(abs(value - x) <= 1e-9 * max(1.0, abs(x)) for x in fact_values):
            problems.append(f"slide {slide} chart {series!r}: value {value} is not a fact")
    for h in sorted(hashes):
        if subprocess.run(["git", "cat-file", "-e", h + "^{commit}"], cwd=factsmod.ROOT, capture_output=True).returncode:
            problems.append(f"commit {h} on a slide does not exist")

    timings, questions = [], []
    for s in prs.slides:
        notes = s.notes_slide.notes_text_frame.text if s.has_notes_slide else ""
        timings += [int(t) for t in TIMING.findall(notes)]
        questions += BACKUP.findall(notes)
    total = sum(timings)
    if not MAIN_SECONDS[0] <= total <= MAIN_SECONDS[1]:
        problems.append(f"main part takes {total} s by its notes, outside {MAIN_SECONDS[0]}-{MAIN_SECONDS[1]} s")
    if len(timings) > MAIN_SLIDES:
        problems.append(f"{len(timings)} main slides, more than {MAIN_SLIDES}")
    if len(questions) != QUESTIONS or len(set(questions)) != QUESTIONS:
        problems.append(f"{len(set(questions))} distinct backup questions on {len(questions)} slides, want {QUESTIONS}")

    if listing:
        for slide, where, t, keys in rows:
            src = f.items[keys[0]]["source"] if keys else "NO SOURCE"
            print(f"slide {slide:>2} {where:<6} {t:>8}  {(keys or ['-'])[0]:<28} {src}")
    sourced = sum(1 for *_, k in rows if k)
    print(f"{deck}: {len(rows)} numbers on {len(prs.slides)} slides, {sourced} sourced, {len(rows) - sourced} unsourced; "
          f"{len(values)} chart values; main part {len(timings)} slides, {total // 60} min {total % 60} s; "
          f"{len(set(questions))} backup questions")
    return problems


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("deck", nargs="?", default=os.path.join(HERE, "presentation.pptx"))
    ap.add_argument("--list", action="store_true", help="print every number with its fact and source")
    a = ap.parse_args()
    if not os.path.exists(a.deck):
        sys.exit(f"{a.deck} does not exist: make slides first")
    problems = check(a.deck, factsmod.load(), a.list)
    for p in problems:
        print("FAIL", p)
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
