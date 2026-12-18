# Presentation (12 Jan)

`make slides` builds `presentation/presentation.pptx`: 13 slides for a
12-minute talk, then 20 backup slides, one per question we expect. Every
number on it is computed from this repository when it is built.

```sh
make setup                                            # once: adds python-pptx
make slides TEMPLATE=~/Downloads/TUM_Praesentation.pptx
make slides-check                                     # every number with its source
```

## The TUM master

The official master (`TUM_Praesentation_p_v1`) is on myTUM (corporate
design) behind the login, and this repository is public, so it is not
committed. Pass it with `TEMPLATE=`, or copy it to
`presentation/template.pptx`; both that and the built deck are in
`.gitignore`. The build uses its layouts as they are (Start, Inhalt,
Inhalt + Text, zwei Inhalte, Kapiteltrenner), Arial and the TUM colours.
`presentation/build.py --draft` builds without it, with plain layouts; the
unit test does that.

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
(`git show <commit>:python/coef*.json`) on today's test set, so the
model's history is one consistent curve. The first version read the CPU
clock, which a VM cannot; `facts.py` supplies that input for the replay only.

Some facts are read from committed result tables rather than recomputed:
the per-pod split (Yorick, `python/README.md`), the sampling rates
(`python/README.md`) and the calibration study (`experiments/README.md`).
Their source line says so.

## What `make slides-check` proves

- `build.py` has no digit in any slide string (names such as `sut-01`,
  `FR3` or a commit hash aside), so no number is typed by hand;
- every number in the deck's text, tables, chart labels and speaker notes is
  the text of a fact, and every chart value is a fact's value;
- `facts.json` is current for the repository as it is;
- the speaker-note timings of the main part sum to 11–13 minutes, with at
  most 13 slides, and the 20 expected questions have one backup slide each.

`python -m unittest discover -s presentation` runs the same check on a draft
deck (part of `make test`).
