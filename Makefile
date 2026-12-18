# Short names for the steps in WORKFLOW.md. Run from the repository root;
# `make help` lists the targets. Variables go after the target, e.g.
#   make lab-run SUT=sut-02 NAME=lab-1215-cpu ROLE=train JOBS="workloads/cpu-bound.yaml"

PY := .venv/bin/python
CPU := Intel(R) Xeon(R) Silver 4114 CPU @ 2.20GHz
BOARD := X11SPi-TF
TRAIN := --perf --disk --truth rapl --awake-scale dram=0.009 --holdout job

# lab-run
SUT ?= sut-02
TUNING ?= default
HOURS ?= 2
ROUNDS ?= 1
DEPLOY ?=
# serve / predict / score
SNAPSHOT ?= lab-1201-kepler10
NODE ?= sut-02
# slides: the TUM master (myTUM, corporate design); default presentation/template.pptx
TEMPLATE ?=

.PHONY: help setup test models eval lab-run serve predict score slides slides-check

help:  ## list the targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | sed 's/:.*## /\t/'

setup:  ## create .venv with numpy, scikit-learn and python-pptx (once per clone)
	uv venv --python 3.13 .venv
	uv pip install --python .venv numpy scikit-learn python-pptx

test:  ## run all unit tests
	$(PY) -m unittest discover -s python -q
	$(PY) -m unittest discover -s experiments -q
	$(PY) -m unittest discover -s presentation -q

models:  ## retrain coef-perf, coef-perf-cleanroom and coef-auto from snapshots/index.csv
	$(PY) python/train.py --select "node=sut-01,sut-02 tuning=default perf=yes role=train" $(TRAIN) --out python/coef-perf.json
	$(PY) python/train.py --select "node=sut-01,sut-02 tuning=clean-room perf=yes role=train" $(TRAIN) --out python/coef-perf-cleanroom.json
	$(PY) python/train.py --combine default=python/coef-perf.json clean-room=python/coef-perf-cleanroom.json \
		--out python/coef-auto.json --register-hardware "$(CPU)" $(BOARD)

eval:  ## score coef-auto.json on all test data against RAPL
	$(PY) tools/lab_eval.py --coef python/coef-auto.json --select "node=sut-01,sut-02 role=test perf=yes" --truth rapl

lab-run:  ## book, run JOBS, (DEPLOY=tag: build and deploy the model), fetch as NAME with ROLE
	@test -n "$(NAME)" -a -n "$(ROLE)" -a -n "$(JOBS)" || { \
		echo 'make lab-run needs three variables:'; \
		echo '  NAME  name of the new snapshot, e.g. lab-1215-cpu'; \
		echo '  ROLE  train, test or locked'; \
		echo '  JOBS  one or more job files, in quotes:'; \
		ls workloads/*.yaml | sed 's/^/          /'; \
		echo 'optional: SUT=sut-01|sut-02 (now $(SUT)), TUNING=default|clean-room (now $(TUNING)),'; \
		echo '          HOURS=$(HOURS), ROUNDS=$(ROUNDS), DEPLOY=<image tag> to build and deploy the model'; \
		echo 'example:'; \
		echo '  make lab-run NAME=lab-1215-cpu ROLE=train JOBS="workloads/cpu-bound.yaml workloads/io-bound.yaml"'; \
		exit 2; }
	tools/lab_run.sh --sut $(SUT) --tuning $(TUNING) --hours $(HOURS) --rounds $(ROUNDS) \
		--name $(NAME) --role $(ROLE) $(if $(DEPLOY),--deploy $(DEPLOY)) $(JOBS)

serve:  ## serve SNAPSHOT as a local Prometheus on :19090 (keep it running)
	tools/prom.sh $(CURDIR)/snapshots/$(SNAPSHOT)

predict:  ## offline predictions for SNAPSHOT on NODE (needs `make serve`), picked by the hardware flags
	$(PY) python/powermodel.py --mode offline --prometheus http://127.0.0.1:19090 --node $(NODE) \
		--cpu-model "$(CPU)" --machine-type $(BOARD) --range "$$(cat snapshots/$(SNAPSHOT)/span.txt)"

score:  ## score predictions.csv against SNAPSHOT's truth.csv
	$(PY) tools/score.py predictions.csv --truth snapshots/$(SNAPSHOT)/truth.csv

slides:  ## build presentation/presentation.pptx on the TUM master; every number computed from the repo
	$(PY) presentation/build.py $(if $(TEMPLATE),--template "$(TEMPLATE)")

slides-check:  ## every number on the deck has a source, the talk fits 11-13 min, 20 backup questions
	$(PY) presentation/check.py --list
