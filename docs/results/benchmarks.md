# Benchmark Results

All measurements below were run on a live 5-node local cluster (`127.0.0.1:8001–8005`, `N=3`, 150 vnodes/node). No Docker or multi-host network delay was used in this run.

## 1. Key reassignment (100k keys, 5 → 6 nodes, 10 seeds)

| Strategy | Mean | Min | Max | Theory |
|---|---:|---:|---:|---:|
| Consistent hashing (150 vnodes) | 16.82% | 15.17% | 19.09% | ~16.67% |
| Modulo hashing | 83.47% | 83.47% | 83.47% | ~83.33% |

*(The earlier single-seed run of 13.7% was on the low end of normal virtual-node variance.)*

## 2. Availability — predicted vs measured (200 keys/config)

| Nodes down | Config (R, W) | Predicted W / R | Measured W | Measured R | Failed W P50 |
|---:|---|---:|---:|---:|---:|
| 0 | (1, 1) | 100% / 100% | 100.0% | 100.0% | — |
| 0 | (2, 2) | 100% / 100% | 100.0% | 100.0% | — |
| 0 | (1, 3) | 100% / 100% | 100.0% | 100.0% | — |
| 0 | (3, 1) | 100% / 100% | 100.0% | 100.0% | — |
| 0 | (3, 3) | 100% / 100% | 100.0% | 100.0% | — |
| 1 | (1, 1) | 100% / 100% | 100.0% | 100.0% | — |
| 1 | (2, 2) | 100% / 100% | 100.0% | 100.0% | — |
| 1 | (1, 3) | ~40% / 100% | 39.0% | 100.0% | 4.0 ms |
| 1 | (3, 1) | 100% / ~40% | 100.0% | 39.0% | — |
| 1 | (3, 3) | ~40% / ~40% | 39.0% | 39.0% | 3.9 ms |
| 2 | (1, 1) | 100% / 100% | 100.0% | 100.0% | — |
| 2 | (2, 2) | ~70% / ~70% | 70.0% | 70.0% | 3.7 ms |
| 2 | (1, 3) | ~10% / 100% | 7.0% | 100.0% | 3.6 ms |
| 2 | (3, 1) | 100% / ~10% | 100.0% | 7.0% | — |
| 2 | (3, 3) | ~10% / ~10% | 7.0% | 7.0% | 3.9 ms |

## 3. Latency (200 ops/run × 3 runs, warmup=20, median ms)

| Config (R, W) | W P50 | W P95 | W P99 | R P50 | R P95 | R P99 |
|---|---:|---:|---:|---:|---:|---:|
| (1, 1) | 3.33 | 6.79 | 7.90 | 4.97 | 7.65 | 9.89 |
| (2, 2) | 5.14 | 7.21 | 8.41 | 4.91 | 7.19 | 9.11 |
| (1, 3) | 4.41 | 6.23 | 8.89 | 4.22 | 5.68 | 8.09 |
| (3, 1) | 3.15 | 6.60 | 7.18 | 4.74 | 7.00 | 9.44 |

## 4. Stale reads (100 fresh keys/config, healthy cluster, no delay)

- `(R=1, W=1)`: **0 stale reads in 100 trials**
- `(R=1, W=3)`: **0 stale reads in 100 trials**
- `(R=3, W=1)`: **0 stale reads in 100 trials**
- `(R=2, W=2)`: **0 stale reads in 100 trials**

Note: absence of stale reads in healthy, low-latency trials is **not** a proof of strong consistency. With delay injected on replicas, `(1, 1)` can serve stale reads while `R + W > N` configs still overlap.
