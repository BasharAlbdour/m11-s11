"""Synthetic load generator for the M11-instrumented `api`.

Ramps concurrent requests across a sequence of load levels, captures per-level
latency samples, and queries `/metrics` for error counts. Writes a structured
results JSON consumable by `report_writer.py`.

Honors Track — TODO implementations required. See README.md for the contract.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
from dataclasses import asdict, dataclass
from typing import Iterable
import time
import httpx


@dataclass
class LoadLevelResult:
    """Per-load-level summary of one ramp step."""

    load_level: int
    requests_attempted: int
    p50_ms: float
    p95_ms: float
    p99_ms: float
    error_rate: float


def percentile(samples: list[float], q: float) -> float:
    """Return the q-th percentile (q in [0, 100]) of a samples list.

    TODO: implement. Use a defensible method — e.g.,
    statistics.quantiles(samples, n=100, method='inclusive')[q - 1], or
    numpy.percentile. Document your choice in the report.
    """
    if not samples:
        raise ValueError("percentile() called with an empty samples list")
    if not (0 <= q <= 100):
        raise ValueError(f"q must be in [0, 100], got {q}")

    sorted_samples = sorted(samples)
    if len(sorted_samples) == 1:
        return sorted_samples[0]
    if q == 0:
        return sorted_samples[0]
    if q == 100:
        return sorted_samples[-1]

    q_int = round(q)
    return statistics.quantiles(sorted_samples, n=100, method="inclusive")[q_int - 1]


DEFAULT_REQUEST_TIMEOUT_S = 5.0


async def run_one_request(client, base_url: str) -> tuple[float, bool]:
    """Issue one request to `{base_url}/predict` and return (latency_ms, was_error).

    TODO: implement.
    - Send a POST with a small JSON body (any payload your fixture/API accepts).
    - Measure wall-clock latency in milliseconds.
    - Return was_error = True for non-2xx responses or transport exceptions.
    """
    start = time.perf_counter()
    try:
        response = await client.post(
            f"{base_url}/predict",
            json={},
            timeout=DEFAULT_REQUEST_TIMEOUT_S,
        )
        latency_ms = (time.perf_counter() - start) * 1000
        was_error = not (200 <= response.status_code < 300)
        return latency_ms, was_error
    except httpx.HTTPError:
        latency_ms = (time.perf_counter() - start) * 1000
        return latency_ms, True

async def _read_metrics_error_count(client: httpx.AsyncClient, base_url: str) -> float:
    """Read /metrics and return the current cumulative error request count.

    Parses the Prometheus text exposition looking for:
        requests_total{status="error"} <value>
    Returns 0.0 if the line is absent or the endpoint is unreachable.
    """
    try:
        response = await client.get(
            f"{base_url}/metrics", timeout=DEFAULT_REQUEST_TIMEOUT_S
        )
        for line in response.text.splitlines():
            if line.startswith('requests_total{status="error"}'):
                return float(line.split()[-1])
    except httpx.HTTPError:
        pass
    return 0.0

async def run_level(
    base_url: str,
    concurrency: int,
    requests_per_level: int,
) -> LoadLevelResult:
    """Drive `requests_per_level` requests at `concurrency` in-flight.

    TODO: implement.
    - Use an asyncio.Semaphore or similar to bound in-flight to `concurrency`.
    - Collect latency samples; count errors.
    - Aggregate via percentile() and return a LoadLevelResult.
    """
    semaphore = asyncio.Semaphore(concurrency)

    async def _bounded_request(client: httpx.AsyncClient) -> tuple[float, bool]:
        async with semaphore:
            return await run_one_request(client, base_url)

    async with httpx.AsyncClient() as client:
        # Snapshot /metrics error count before this level
        errors_before = await _read_metrics_error_count(client, base_url)

        tasks = [_bounded_request(client) for _ in range(requests_per_level)]
        outcomes = await asyncio.gather(*tasks)

        # Snapshot /metrics error count after this level
        errors_after = await _read_metrics_error_count(client, base_url)

    latencies = [latency_ms for latency_ms, _ in outcomes]
    errors_from_metrics = errors_after - errors_before
    error_rate = max(0.0, errors_from_metrics) / requests_per_level

    return LoadLevelResult(
        load_level=concurrency,
        requests_attempted=requests_per_level,
        p50_ms=percentile(latencies, 50),
        p95_ms=percentile(latencies, 95),
        p99_ms=percentile(latencies, 99),
        error_rate=error_rate,
    )



async def run_load_profile(
    base_url: str,
    load_levels: Iterable[int],
    requests_per_level: int,
) -> list[LoadLevelResult]:
    """Run each load level in sequence and return the aggregated results.

    TODO: implement.
    - For each level in load_levels, call run_level and append the result.
    - Return the ordered list.
    """
    results: list[LoadLevelResult] = []
    for level in load_levels:
        result = await run_level(base_url, level, requests_per_level)
        results.append(result)
    return results


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="M11 Stretch-Tue load generator")
    p.add_argument("--base-url", required=True, help="Target API base URL")
    p.add_argument(
        "--load-levels",
        default="1,5,10,25,50",
        help="Comma-separated concurrency levels to ramp through",
    )
    p.add_argument("--requests-per-level", type=int, default=100)
    p.add_argument("--output", default="latency_results.json")
    return p.parse_args()


def main() -> None:
    args = parse_args()
    levels = [int(x) for x in args.load_levels.split(",")]
    results = asyncio.run(
        run_load_profile(args.base_url, levels, args.requests_per_level)
    )
    with open(args.output, "w") as f:
        json.dump({"results": [asdict(r) for r in results]}, f, indent=2)
    print(f"Wrote {args.output} ({len(results)} levels)")


if __name__ == "__main__":
    main()
