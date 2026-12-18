#!/usr/bin/env python3
"""Check the deck: every number has a source, and the talk fits its slot. make slides-check.

    .venv/bin/python presentation/check.py [presentation/html/index.html] [--list]

Fails if
- build.py types a number into slide text (any digit in a string literal of build() or backup(),
  apart from names like sut-01, FR3 or a commit hash);
- the deck shows a number that no fact in presentation/facts.py produced, or a chart value
  that is not a fact's value;
- presentation/facts.json is stale: an input of the lab facts changed since it was computed
  (make slides recomputes it);
- the main part is not 11-13 minutes by its slides' data-seconds, or has more than 13 slides;
- the expected questions and the backup slides do not match one to one (20 of each).
--list prints every number on every slide with the fact and source behind it.
"""
import argparse
import ast
import os
import re
import subprocess
import sys
from html.parser import HTMLParser

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import facts as factsmod  # noqa: E402

NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
# Names that contain digits but are not numbers.
IDENTIFIERS = [r"\bsut-0\d\b", r"\bN?FR\d\b", r"\bXeon Silver \d+\b", r"\bi\d-\d+[A-Z]*\b", r"\b[0-9a-f]{7}\b"]
TAG = re.compile(r"<[^>]*>")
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
                text, _ = strip_identifiers(TAG.sub(" ", node.value))  # markup such as class="g2" is not text
                if re.search(r"\d", text):
                    found.append((node.lineno, node.value))
    return found


class Slides(HTMLParser):
    """Per <section class="slide">: its visible text and notes, data-seconds, data-question, chart values."""

    def __init__(self):
        super().__init__()
        self.slides = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "section" and "slide" in (a.get("class") or "").split():
            self.slides.append({"seconds": a.get("data-seconds"), "question": a.get("data-question"),
                                "text": [], "values": []})
        elif tag in ("script", "style"):
            self.skip += 1
        if self.slides and "data-value" in a:
            self.slides[-1]["values"].append(float(a["data-value"]))

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip -= 1

    def handle_data(self, data):
        if self.slides and not self.skip and data.strip():
            self.slides[-1]["text"].append(data.strip())


def deck_text(path):
    p = Slides()
    p.feed(open(path, encoding="utf-8").read())
    return p.slides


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
    slides = deck_text(deck)
    rows, hashes = [], set()
    for i, sl in enumerate(slides, 1):
        for text in sl["text"]:
            plain, hs = strip_identifiers(text)
            hashes.update(hs)
            for t in NUMBER.findall(plain):
                keys = tokens.get(t)
                rows.append((i, "text", t, keys))
                if not keys:
                    problems.append(f"slide {i}: {t} has no source in facts: {text[:80]!r}")
    fact_values = [it["value"] for it in f.items.values() if isinstance(it["value"], (int, float))]
    values = [(i, x) for i, sl in enumerate(slides, 1) for x in sl["values"]]
    for i, value in values:
        if not any(abs(value - x) <= 1e-9 * max(1.0, abs(x)) for x in fact_values):
            problems.append(f"slide {i} chart: value {value} is not a fact")
    for h in sorted(hashes):
        if subprocess.run(["git", "cat-file", "-e", h + "^{commit}"], cwd=factsmod.ROOT, capture_output=True).returncode:
            problems.append(f"commit {h} on a slide does not exist")

    timings = [int(sl["seconds"]) for sl in slides if sl["seconds"]]
    questions = [sl["question"] for sl in slides if sl["question"]]
    total = sum(timings)
    if not MAIN_SECONDS[0] <= total <= MAIN_SECONDS[1]:
        problems.append(f"main part takes {total} s by its slides, outside {MAIN_SECONDS[0]}-{MAIN_SECONDS[1]} s")
    if len(timings) > MAIN_SLIDES:
        problems.append(f"{len(timings)} main slides, more than {MAIN_SLIDES}")
    if len(questions) != QUESTIONS or len(set(questions)) != QUESTIONS:
        problems.append(f"{len(set(questions))} distinct backup questions on {len(questions)} slides, want {QUESTIONS}")

    if listing:
        for slide, where, t, keys in rows:
            src = f.items[keys[0]]["source"] if keys else "NO SOURCE"
            print(f"slide {slide:>2} {where:<6} {t:>8}  {(keys or ['-'])[0]:<28} {src}")
    sourced = sum(1 for *_, k in rows if k)
    print(f"{deck}: {len(rows)} numbers on {len(slides)} slides, {sourced} sourced, {len(rows) - sourced} unsourced; "
          f"{len(values)} chart values; main part {len(timings)} slides, {total // 60} min {total % 60} s; "
          f"{len(set(questions))} backup questions")
    return problems


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("deck", nargs="?", default=os.path.join(HERE, "html", "index.html"))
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
