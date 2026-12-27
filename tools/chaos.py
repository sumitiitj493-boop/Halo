"""Failure injection — I kill real containers instead of mocking
failures, because a mocked failure always behaves better than the
real thing.

  stop/start   docker compose stop/start one node
  scenario     ready-made failure setups (1 replica down, 2 down)
  traffic      hammer the cluster with reads/writes for N seconds
               while you inject faults

Usage:
  python -m tools.chaos stop node-3
  python -m tools.chaos start node-3
  python -m tools.chaos scenario one-replica-down
  python -m tools.chaos traffic --base http://127.0.0.1:8001 --seconds 10
"""
from __future__ import annotations

import argparse
import asyncio
import subprocess
import sys
import time


def compose(*args: str) -> None:
    print(f"$ docker compose {' '.join(args)}")
    subprocess.run(["docker", "compose", *args], check=True)


def stop(node: str) -> None:
    compose("stop", node)


def start(node: str) -> None:
    compose("start", node)


async def traffic(base: str, seconds: int) -> None:
    import httpx

    async with httpx.AsyncClient(timeout=5.0) as client:
        ok = fail = 0
        deadline = time.time() + seconds
        i = 0
        while time.time() < deadline:
            i += 1
            try:
                r = await client.put(f"{base}/kv/chaos:{i % 50}",
                                     json={"value": f"v{i}"})
                if r.status_code == 200:
                    ok += 1
                else:
                    fail += 1
                r = await client.get(f"{base}/kv/chaos:{i % 50}")
                if r.status_code in (200, 404):
                    ok += 1
                else:
                    fail += 1
            except Exception:
                fail += 1
        print(f"traffic: {ok} ok, {fail} failed in {seconds}s")


def scenario(name: str) -> None:
    if name == "one-replica-down":
        print("Scenario: 1 replica down — R=2/W=2 must still succeed "
              "for keys whose replica set includes node-3.")
        stop("node-3")
        print("Now run:  python -m tools.bench live --ops 200")
        print("Recover:  python -m tools.chaos start node-3")
    elif name == "two-replicas-down":
        print("Scenario: 2 replicas down — keys placed on {node-3,node-4} "
              "lose quorum (503), other keys still work.")
        stop("node-3")
        stop("node-4")
        print("Recover:  python -m tools.chaos start node-3 node-4")
    else:
        raise SystemExit(f"unknown scenario: {name}")


def main() -> None:
    p = argparse.ArgumentParser(prog="chaos")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("stop"); s.add_argument("node")
    st = sub.add_parser("start"); st.add_argument("node")
    sc = sub.add_parser("scenario"); sc.add_argument("name")
    t = sub.add_parser("traffic")
    t.add_argument("--base", default="http://127.0.0.1:8001")
    t.add_argument("--seconds", type=int, default=10)
    args = p.parse_args()

    if args.cmd == "stop":
        stop(args.node)
    elif args.cmd == "start":
        start(args.node)
    elif args.cmd == "scenario":
        scenario(args.name)
    elif args.cmd == "traffic":
        asyncio.run(traffic(args.base, args.seconds))


if __name__ == "__main__":
    main()
