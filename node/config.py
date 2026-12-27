"""Node configuration. Everything comes from environment variables
so the same image can run as any of the 5 nodes — docker-compose.yml
just sets different values per service.

Running one node locally without Docker:

    NODE_ID=node-1 NODE_PORT=8001 DATA_DIR=./data/node-1 uvicorn node.app:app --port 8001

If PEERS is not set at all, the node runs standalone (only itself
on the ring, N=R=W=1). That's handy for trying things out quickly.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _parse_peers(raw: str) -> dict[str, str]:
    peers: dict[str, str] = {}
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        if ":" not in part:
            raise ValueError(f"Bad PEERS entry: {part!r} (want node-id:http://host:port)")
        node_id, url = part.split(":", 1)
        peers[node_id.strip()] = url.strip().rstrip("/")
    return peers


def _default_local_peers() -> dict[str, str]:
    return {f"node-{i}": f"http://127.0.0.1:{8000 + i}" for i in range(1, 6)}


@dataclass
class Config:
    node_id: str = "node-1"
    port: int = 8001
    data_dir: str = "./data/node-1"
    vnodes: int = 150
    replication_factor: int = 3
    read_quorum: int = 2
    write_quorum: int = 2
    peers: dict[str, str] = field(default_factory=_default_local_peers)
    request_timeout: float = 2.0   # seconds to wait for one replica
    fsync: bool = False            # fsync every log append (slower, safer)
    inject_delay_ms: int = 0       # chaos hook: fake a slow replica

    @property
    def node_ids(self) -> list[str]:
        return sorted(self.peers.keys())

    @property
    def effective_n(self) -> int:
        # Actual replica count. In standalone mode the ring has 1
        # node, so N collapses to 1 and R/W=1 — no config needed.
        return min(self.replication_factor, len(self.node_ids))

    @classmethod
    def from_env(cls) -> "Config":
        node_id = os.getenv("NODE_ID", "node-1")
        port = int(os.getenv("NODE_PORT", "8001"))
        peers_raw = os.getenv("PEERS", "")
        if peers_raw:
            peers = _parse_peers(peers_raw)
            if node_id not in peers:
                raise ValueError(f"NODE_ID={node_id} not in PEERS {list(peers)}")
            default_n, default_r, default_w = 3, 2, 2
        else:
            # Standalone dev mode: only this node on the ring.
            peers = {node_id: f"http://127.0.0.1:{port}"}
            default_n, default_r, default_w = 1, 1, 1
        return cls(
            node_id=node_id,
            port=port,
            data_dir=os.getenv("DATA_DIR", f"./data/{node_id}"),
            vnodes=int(os.getenv("VNODES", "150")),
            replication_factor=int(os.getenv("REPLICATION_FACTOR", str(default_n))),
            read_quorum=int(os.getenv("READ_QUORUM", str(default_r))),
            write_quorum=int(os.getenv("WRITE_QUORUM", str(default_w))),
            peers=peers,
            request_timeout=float(os.getenv("REQUEST_TIMEOUT", "2.0")),
            fsync=os.getenv("FSYNC", "false").lower() in ("1", "true", "yes"),
            inject_delay_ms=int(os.getenv("INJECT_DELAY_MS", "0")),
        )

    def validate_quorums(self, r: int | None = None, w: int | None = None) -> tuple[int, int]:
        r = self.read_quorum if r is None else r
        w = self.write_quorum if w is None else w
        n = self.effective_n
        if not (1 <= r <= n):
            raise ValueError(f"R={r} out of range 1..N={n}")
        if not (1 <= w <= n):
            raise ValueError(f"W={w} out of range 1..N={n}")
        return r, w
