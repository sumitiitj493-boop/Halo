"""Talking to other replicas over HTTP.

This file only knows HOW to reach a replica. coordinator.py decides
WHEN and WHICH replicas to contact. Keeping the two apart means I
can test the quorum logic with fakes instead of a real network
(see tests/test_quorum.py).
"""
from __future__ import annotations

import asyncio

import httpx

from .version import Record


class ReplicaClient:
    """Async wrapper around the /internal/* endpoints."""

    def __init__(self, timeout: float = 2.0):
        self.timeout = timeout
        self._client = httpx.AsyncClient(timeout=timeout)

    async def close(self) -> None:
        await self._client.aclose()

    async def put_record(self, base_url: str, record: Record,
                         delay_ms: int = 0) -> bool:
        """Send one record to a replica. True = ACK, False = anything
        went wrong (timeout, connection refused, bad status...)."""
        try:
            resp = await self._client.post(
                f"{base_url}/internal/put",
                json={**record.to_dict(), "delay_ms": delay_ms},
            )
            return resp.status_code == 200
        except (httpx.TimeoutException, httpx.ConnectError,
                httpx.NetworkError, httpx.HTTPError):
            return False

    async def get_record(self, base_url: str, key: str,
                         delay_ms: int = 0) -> Record | None:
        rec, _ok = await self.get_record_ex(base_url, key, delay_ms)
        return rec

    async def get_record_ex(self, base_url: str, key: str,
                            delay_ms: int = 0) -> tuple[Record | None, bool]:
        """Returns (record_or_None, responded).

        responded=True means the replica actually answered — either
        with the record (200) or with "don't have it" (404). Both
        count towards the read quorum. responded=False means timeout
        or connection failure: the replica never answered.
        """
        try:
            resp = await self._client.get(
                f"{base_url}/internal/get",
                params={"key": key, "delay_ms": delay_ms},
            )
            if resp.status_code == 200:
                return Record.from_dict(resp.json()), True
            if resp.status_code == 404:
                return None, True
            return None, False
        except (httpx.TimeoutException, httpx.ConnectError,
                httpx.NetworkError, httpx.HTTPError):
            return None, False


# Writes that outlive a quorum response (e.g. the slow 3rd replica
# after W=2 already succeeded) keep running here. The set holds a
# reference so asyncio doesn't garbage-collect them mid-flight.
_background: set[asyncio.Task] = set()


def spawn_background(coro) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _background.add(task)
    task.add_done_callback(_background.discard)
    return task
