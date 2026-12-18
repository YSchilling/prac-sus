# Presentation (12 Jan)

`make slides` builds `presentation/html/index.html`: 15 slides for a
12-minute talk (title, contents, question, system diagram, model, the journey
through five pitfalls, deployment, results, learnings). There are no backup
slides: answers to likely questions, and what only we need (commands, step
counts, commits), are in the speaker notes (S). Every number on it is
computed from this repository when it is built.

```sh
make slides          # then open presentation/html/index.html in a browser
make slides-check    # every number with its source
```

In the browser: ← → navigate, **S** opens the presenter window (current and
next slide, speaker notes, timer), **F** fullscreen, **O** overview, **T**
cycles themes (`tum` first: TUM blues). It needs no network; the charts are
inline SVG, and only the web fonts fall back to the system's without it.

The deck is built on the presenter-mode-reveal template of the html-ppt skill
(github.com/lewislulu/html-ppt-skill, MIT, `html/assets/LICENSE-html-ppt`);
its runtime, base CSS and themes are copied to `html/assets/`, our styles are
in `html/style.css`, and `html/assets/themes/tum.css` is its corporate-clean
theme with the TUM corporate-design colours.

## Where the numbers come from

| File | What |
| --- | --- |
| `facts.py` | every fact: value, the text a slide shows, and its source |
| `facts.json` | the lab facts (scored on snapshots, about two minutes), with a hash of their inputs |
| `course.json` | the course's requirements and dates, checked against `../01_Kickoff.pdf` when it is there |
| `build.py` | the slides; it types no number (check.py fails if it does) |
| `check.py` | the proof: see below |

Lab facts are recomputed whenever an input changes: a coefficient file,
`snapshots/index.csv`, a snapshot's truth or windows, the model or scoring
code, or the git history of the default coefficient file. The headline chart
replays **every** committed version of that file
(`git show <commit>:python/coef*.json`) on today's test set, so the model's
history is one consistent curve. The first version read the CPU clock, which
a VM cannot; `facts.py` supplies that input for the replay only.

Some facts are read from committed result tables rather than recomputed:
the per-pod split (Yorick, `python/README.md`), the sampling rates
(`python/README.md`) and the calibration study (`experiments/README.md`).
Their source line says so.

## What `make slides-check` proves

- `build.py` has no digit in any slide string (markup and names such as
  `sut-01`, `FR3` or a commit hash aside), so no number is typed by hand;
- every number in the deck's text, tables, chart labels and speaker notes is
  the text of a fact, and every chart value (`data-value`) is a fact's value;
  charts have value labels and no axis numbers, so nothing is unsourced;
- `facts.json` is current for the repository as it is;
- every slide has its `data-seconds`, and they sum to 11–13 minutes on at
  most 15 slides.

`python -m unittest discover -s presentation` runs the same check on a fresh
build (part of `make test`).
