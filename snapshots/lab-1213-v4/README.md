# lab-1213-v4: first `make lab-run`, image v4 (13 Dec 2026)

One round of the image app on **sut-02**, default tuning (booking 258,
18:32–18:41 UTC), recorded with

    make lab-run SUT=sut-02 HOURS=1 NAME=lab-1213-v4 ROLE=test JOBS="workloads/image-app.yaml" DEPLOY=v4

which booked, waited for the cluster, started `tools/lab_repeat.sh --perf`,
built and deployed `registry.lab:5010/prac-sus/powermodel:v4`, waited,
cancelled the booking and fetched this snapshot (19:30–19:43 local time, no
manual step). Role **test**.

With the lab overlay no longer setting `POWERMODEL_COEF`, the live pod logged
`coef-auto.json (matched CPU model and machine type)`: the hardware flags pick
the coefficients (FR3). Offline, `coef-auto.json` scores 1.99 W package
(−4.9 % energy) and 1.08 W DRAM (−14.6 %) against RAPL on this run.
