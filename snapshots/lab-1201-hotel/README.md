# Hotel Reservation blind test on sut-01

Booking 237 ran one full DeathStarBench Hotel Reservation round on 1 December
2026. All 24 application pods ran on `sut-01` (Xeon Silver 4114, default CPU
tuning). The wrk2 load generator ran on `cp-01`. The observability addon
recorded Kepler with 5 s staleness and node-exporter with perf enabled on all
20 logical CPUs. The complete recording has role `locked` in the
[snapshot registry](../index.csv) for the final blind evaluation.

The Kubernetes Job ran from 15:05:50 to 15:20:26 UTC. The snapshot extends to
15:21:40 UTC. [Run metadata](run.json) · [Phase windows](windows.csv)

## Workload

The warmup ran for 30 s at a target of 200 requests/s. An idle minute preceded
and followed the eight 90 s load phases. The rates and phase boundaries come
from the [load-generator log](logs/r1-hotel-reservation.log). In total, wrk2
recorded 574,682 requests including warmup, with zero non-2xx/3xx responses
and zero socket errors.

| Load phase | Target requests/s | Achieved requests/s |
|---|---:|---:|
| Standard mix | 50 | 47.37 |
| Standard mix | 100 | 98.60 |
| Standard mix | 250 | 243.24 |
| Standard mix | 500 | 492.15 |
| Standard mix | 1,000 | 989.32 |
| Standard mix | 1,500 | 1,484.01 |
| Standard mix | 2,500 | 2,473.96 |
| 20% logins and reservations | 500 | 492.13 |

## Measurement coverage

All 88 ten-second grid timestamps in the Job window contain Kepler node and
pod reference series and node-exporter RAPL reference series for package and
DRAM. The Kepler pod records include all 24 Hotel pods during the round.
Node CPU time, container CPU time, disk I/O time and cache-miss counters
returned series at all 88 timestamps. Across the longer snapshot window,
`truth.csv` and `truth-rapl.csv` each cover 96 timestamps.

The cluster and central Prometheus metric inventories exposed no PDU or PSU
input-power series for `sut-01`. The power references in this snapshot cover
the CPU package and DRAM.

## Blind evaluation

The local branch `model/hotel-blind-20261201` freezes inference at commit
`e10fdff5f75f58e701dade7f90a7e3b3dd44636c`, before scoring. The run used
the lab deployment's `python/coef-perf.json` for default tuning with cache
and disk counters. The model was run once, on a replay copy of the snapshot.
The [predictions](blind-predictions.csv) cover the Job window above with a
10 s step. Its first reading initializes the counter deltas. All 87 complete
intervals were scored (870 s, 174 zone rows). The last 6 s of the Job fall
outside the grid. The registry retains the locked role to exclude this
evaluated recording from training and routine model selection.

| Metric | CPU package | DRAM |
|---|---:|---:|
| Node power MAE against RAPL | 2.095 W | 0.349 W |
| Predicted node energy | 9.250 Wh | 1.420 Wh |
| RAPL node energy | 9.662 Wh | 1.352 Wh |
| Signed node energy error | −4.26% | +5.04% |
| Per-pod power MAE against Kepler, all pods | 0.094 W | 0.011 W |
| Per-pod power MAE against Kepler, Hotel pods | 0.111 W | 0.013 W |
| Summed Hotel pod energy error against Kepler | −13.88% | −12.70% |

Across both measured zones the model predicted **10.671 Wh** against
**11.015 Wh** from RAPL (**−3.12%**). Energy is the sum of interval watts
multiplied by 10/3600. The pod comparison uses the scorer's union of
reference and predicted pods, assigning zero to an absent value. It covers
2,523 pod-interval pairs per zone, including 2,088 from the 24 application
pods in namespace `hotel-res`. Kepler supplies a modeled reference for pod
attribution. These results cover a single run on sut-01.
