"""Benchmarks I use to check Quorix actually behaves the way the
design says it should.

  hashing  modulo vs consistent hashing: how many keys change owner
           when the cluster grows 5 -> 6 nodes (100k keys)
  vnodes   how evenly keys spread for 1 / 10 / 100 / 200 virtual nodes
  live     latency percentiles + throughput against a running cluster

Usage:
  python -m tools.bench hashing --keys 100000
  python -m tools.bench vnodes
  python -m tools.bench live --base http://127.0.0.1:8001 --ops 1000
"""
from __future__ import annotations

import argparse
import asyncio
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from node.ring import HashRing, reassignment_fraction  # noqa: E402

NODES5 = [f"node-{i}" for i in range(1, 6)]
NODES6 = NODES5 + ["node-6"]


def bench_hashing(n_keys: int) -> None:
    keys = [f"key:{i}" for i in range(n_keys)]
    ring_frac = reassignment_fraction(keys, NODES5, NODES6, vnodes=150, use_ring=True)
    mod_frac = reassignment_fraction(keys, NODES5, NODES6, use_ring=False)
    print(f"Keys: {n_keys:,}   Cluster: 5 -> 6 nodes")
    print(f"  Modulo hashing:        {mod_frac:.1%} reassigned")
    print(f"  Consistent hashing:    {ring_frac:.1%} reassigned")
    print(f"  Theory: modulo ~83.3%, consistent ~16.7%")


def bench_vnodes() -> None:
    keys = [f"key:{i}" for i in range(10_000)]
    print(f"{'vnodes':>8} | {'min':>8} {'max':>8} {'spread':>8}  (primary keys per node, 10k keys)")
    for v in (1, 10, 100, 200):
        counts = HashRing(NODES5, vnodes=v).distribution(keys)
        vals = list(counts.values())
        print(f"{v:>8} | {min(vals):>8} {max(vals):>8} {max(vals)-min(vals):>8}")


async def bench_live(base: str, ops: int) -> None:
    import httpx

    async with httpx.AsyncClient(timeout=5.0) as client:
        await client.put(f"{base}/kv/warmup", json={"value": "1"})

        write_lat, read_lat = [], []
        errors = 0
        start = time.perf_counter()
        for i in range(ops):
            t0 = time.perf_counter()
            r = await client.put(f"{base}/kv/bench:{i % 100}",
                                 json={"value": f"v{i}"})
            write_lat.append((time.perf_counter() - t0) * 1000)
            if r.status_code != 200:
                errors += 1

            t0 = time.perf_counter()
            r = await client.get(f"{base}/kv/bench:{i % 100}")
            read_lat.append((time.perf_counter() - t0) * 1000)
            if r.status_code not in (200, 404):
                errors += 1
        elapsed = time.perf_counter() - start

    def pct(data, p):
        s = sorted(data)
        return s[min(len(s) - 1, int(p / 100 * len(s)))]

    print(f"Ops: {ops} reads + {ops} writes in {elapsed:.2f}s "
          f"({2 * ops / elapsed:.0f} ops/s), errors: {errors}")
    for name, data in (("write", write_lat), ("read", read_lat)):
        print(f"  {name}: P50={pct(data, 50):.1f}ms "
              f"P95={pct(data, 95):.1f}ms P99={pct(data, 99):.1f}ms "
              f"mean={statistics.mean(data):.1f}ms")


def main() -> None:
    p = argparse.ArgumentParser(prog="bench")
    sub = p.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("hashing")
    h.add_argument("--keys", type=int, default=100_000)
    sub.add_parser("vnodes")
    l = sub.add_parser("live")
    l.add_argument("--base", default="http://127.0.0.1:8001")
    l.add_argument("--ops", type=int, default=500)
    args = p.parse_args()

    if args.cmd == "hashing":
        bench_hashing(args.keys)
    elif args.cmd == "vnodes":
        bench_vnodes()
    elif args.cmd == "live":
        asyncio.run(bench_live(args.base, args.ops))


if __name__ == "__main__":
    main()
