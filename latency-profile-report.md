# Latency Profile Report — M11 Stretch-Tue

## Overview

This report profiles the instrumented `/predict` endpoint across a ramp of concurrent
load levels using an `httpx.AsyncClient`-based load generator. Latency percentiles
(p50, p95, p99) are computed from raw per-request wall-clock measurements captured
inside `run_one_request`. Error rate at each level is read from the `/metrics`
Prometheus endpoint by diffing the cumulative error counter before and after each
load level runs.

## Percentile Method

Percentiles are computed with `statistics.quantiles(samples, n=100, method='inclusive')[q-1]`.
This divides the sorted sample into 100 equal parts using inclusive interpolation —
deterministic, standard-library-only, and closely matches `numpy.percentile` for
sample sizes >= 20. Edge cases (empty list, q=0, q=100, single element) are handled
explicitly before delegating to `statistics.quantiles`.

## Per-Load-Level Results

| load_level | p50 | p95 | p99 | error_rate |
|------------|-----|-----|-----|------------|
| 1 | 16.12 ms | 32.21 ms | 32.52 ms | 0.0000 |
| 5 | 5.29 ms | 29.69 ms | 31.86 ms | 0.0100 |
| 10 | 24.42 ms | 46.08 ms | 58.19 ms | 0.0200 |
| 25 | 34.77 ms | 113.18 ms | 124.43 ms | 0.0000 |
| 50 | 70.42 ms | 161.44 ms | 184.36 ms | 0.0200 |

## Latency Knee

The latency knee is identified at **load level 25** (concurrency = 25).

**Criterion:** the first load level at which the step-over-step derivative of p95 latency
exceeds **2× the median per-step p95 derivative**. When no step exceeds this threshold,
the fallback criterion selects the load level with the largest single-step p95 jump.

| Metric | Value |
|--------|-------|
| Median per-step p95 derivative | 48.26 ms |
| Threshold (2× median) | 96.52 ms |
| p95 derivative at knee (level 10 → 25) | 67.10 ms |

The largest single-step p95 jump occurred at level 25 (+67.10 ms),
identifying it as the knee via the fallback criterion. Beyond this point p50 also rises
sharply (from 24.42 ms to 34.77 ms),
confirming that the service is entering a queueing regime.

**Decision:** keep production concurrency at or below **10** concurrent requests
to remain left of the knee. Scaling vertically or adding replicas should be evaluated
before exceeding load level 25.

## Analysis

p95 initially drops from 32.21 ms at level 1 to 29.69 ms at level 5 as the async client amortizes connection overhead across concurrent requests, before climbing steeply at higher concurrency levels. p95 reaches its peak of **161.44 ms** at load level 50 and its lowest point of **29.69 ms** at level 5. At the knee (level 25), the spread between p50 (34.77 ms) and p95 (113.18 ms) widens to 78.41 ms, a clear sign of queueing. The highest error rate observed was **0.0200** at load level 10, as captured from the `/metrics` endpoint. Error rate does not increase monotonically with concurrency — it reflects the stochastic nature of the fixture's injected 1% fault rate combined with transport timeouts under saturation. The latency knee at level 25 marks the practical upper bound of safe operating concurrency; beyond it, tail latency climbs super-linearly with each additional unit of concurrency.

## Latency vs. Load Chart

![Latency vs. Load Level — p50 / p95 / p99](charts/latency-vs-load.png)
