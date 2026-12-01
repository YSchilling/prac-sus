# lab-1130-mixed

Complete replacement for the partial mixed recording in booking 223. At 23:34:32 UTC the package energy counter decreased. The RAPL reference omits that package interval and retains its DRAM reading.

Node `sut-01`, default tuning, perf enabled. The registered jobs have role `locked` in [the snapshot registry](../index.csv). Job windows use UTC and reference power is exported on a 10-second grid. See [run metadata](run.json) and [phase windows](windows.csv).
