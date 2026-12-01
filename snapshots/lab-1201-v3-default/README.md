# lab-1201-v3-default: live check of image v3 on default tuning (1 Dec 2026)

The sqlite app and cpu-bound on **sut-02** in default tuning (booking 240,
19:23–20:06 UTC), run with `tools/lab_repeat.sh --perf`, with the lab
overlay's DaemonSet on image `registry.lab:5010/prac-sus/powermodel:v3`
(`coef-auto.json`: clean-room coefficients from both machines, detection at
10 % CPU and threshold 0.90). Role **test**.

The check: the first detection setting (5 % CPU, 0.88) took light-load
default runs for clean-room. Here the live pod's `powermodel_node_watts`
match the default coefficients on all 250 scraped steps and the clean-room
ones on none, through the sqlite app's light load and cpu-bound. Lowest
cycles per reference cycle on a step with at least 10 % CPU: 0.92 (median
0.96), so the margin to 0.90 is small.

| Live pod against RAPL | package | DRAM |
| --- | --- | --- |
| sqlite app | 1.83 W, −6.5 % | 0.80 W, −8.9 % |
| cpu-bound | 1.60 W, +0.7 % | 0.95 W, −13.8 % |
