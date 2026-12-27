"""Quorix node API.

Two kinds of endpoints:

Client-facing (quorum-based, any node can serve any request):
  PUT    /kv/{key}          write, needs W acks
  GET    /kv/{key}          read, needs R responses (+ read repair)
  DELETE /kv/{key}          delete via tombstone
  GET    /cluster/status    is every node up?
  GET    /cluster/ring      which nodes own this key?

Internal (replica-to-replica, single node only):
  POST   /internal/put      apply one record locally
  GET    /internal/get      fetch one raw record locally
  GET    /health            liveness probe

You can override quorums per request with ?r=1&w=1 etc. — handy
for experiments without restarting anything.
"""
from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .config import Config
from .coordinator import Coordinator
from .replication import ReplicaClient
from .ring import HashRing
from .store import Store

config = Config.from_env()
store = Store(config.data_dir, fsync=config.fsync)
ring = HashRing(config.node_ids, vnodes=config.vnodes)
coordinator = Coordinator(config, store, ring)
START_TIME = time.time()


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    await coordinator.client.close()
    store.close()


app = FastAPI(title="Quorix", version="0.1.0", lifespan=lifespan)


# ----------------------------------------------------------------------
# Models
# ----------------------------------------------------------------------
class PutBody(BaseModel):
    value: str


class InternalPutBody(BaseModel):
    key: str
    value: str | None = None
    timestamp: int
    node_id: str
    tombstone: bool = False
    delay_ms: int = 0


# ----------------------------------------------------------------------
# Health
# ----------------------------------------------------------------------
@app.get("/health")
async def health():
    return {
        "node_id": config.node_id,
        "status": "ok",
        "uptime_s": round(time.time() - START_TIME, 1),
        "quorums": {"N": config.replication_factor,
                    "R": config.read_quorum, "W": config.write_quorum},
        "store": store.stats(),
    }


@app.get("/")
async def root():
    return {
        "service": "quorix",
        "node_id": config.node_id,
        "tagline": "Distribute intelligently. Replicate reliably. Survive failures.",
        "docs": "/docs",
    }


# ----------------------------------------------------------------------
# Internal replica endpoints
# ----------------------------------------------------------------------
@app.post("/internal/put")
async def internal_put(body: InternalPutBody):
    if body.delay_ms > 0:
        await asyncio.sleep(body.delay_ms / 1000)
    from .version import Record
    rec = Record(key=body.key, value=body.value, timestamp=body.timestamp,
                 node_id=body.node_id, tombstone=body.tombstone)
    winner = store.apply_record(rec)
    return {"ack": True, "record": winner.to_dict()}


@app.get("/internal/get")
async def internal_get(key: str, delay_ms: int = 0):
    if delay_ms > 0:
        await asyncio.sleep(delay_ms / 1000)
    rec = store.get_record(key)
    if rec is None:
        return JSONResponse(status_code=404, content={"found": False})
    return rec.to_dict()


# ----------------------------------------------------------------------
# Client-facing coordinated endpoints
# ----------------------------------------------------------------------
def _quorum_params(r: int | None, w: int | None):
    try:
        return config.validate_quorums(r, w)
    except ValueError as e:
        return JSONResponse(status_code=400, content={"error": str(e)})


@app.put("/kv/{key:path}")
async def kv_put(key: str, body: PutBody,
                 r: int | None = Query(default=None),
                 w: int | None = Query(default=None)):
    err = _quorum_params(r, w)
    if isinstance(err, JSONResponse):
        return err
    result = await coordinator.write(key, body.value, tombstone=False, r=r, w=w)
    if not result.ok:
        return JSONResponse(status_code=503, content={
            "error": "write quorum not reached",
            "acks": result.acks, "needed": result.needed,
            "replicas": result.replicas,
        })
    return {"ok": True, "key": key, "acks": result.acks,
            "needed": result.needed, "replicas": result.replicas}


@app.get("/kv/{key:path}")
async def kv_get(key: str,
                 r: int | None = Query(default=None),
                 w: int | None = Query(default=None)):
    err = _quorum_params(r, w)
    if isinstance(err, JSONResponse):
        return err
    result = await coordinator.read(key, r=r, w=w)
    if not result.ok:
        return JSONResponse(status_code=503, content={
            "error": "read quorum not reached",
            "responses": result.responses, "needed": result.needed,
            "replicas": result.replicas,
        })
    if result.record is None or result.record.tombstone:
        return JSONResponse(status_code=404, content={"found": False, "key": key})
    return {"key": key, "value": result.record.value,
            "timestamp": result.record.timestamp,
            "node_id": result.record.node_id,
            "replicas": result.replicas}


@app.delete("/kv/{key:path}")
async def kv_delete(key: str,
                    r: int | None = Query(default=None),
                    w: int | None = Query(default=None)):
    err = _quorum_params(r, w)
    if isinstance(err, JSONResponse):
        return err
    result = await coordinator.write(key, None, tombstone=True, r=r, w=w)
    if not result.ok:
        return JSONResponse(status_code=503, content={
            "error": "write quorum not reached",
            "acks": result.acks, "needed": result.needed,
            "replicas": result.replicas,
        })
    return {"ok": True, "key": key, "deleted": True,
            "acks": result.acks, "replicas": result.replicas}


# ----------------------------------------------------------------------
# Cluster inspection
# ----------------------------------------------------------------------
@app.get("/cluster/status")
async def cluster_status():
    async def check(node_id: str, base: str):
        if node_id == config.node_id:
            return {"node_id": node_id, "status": "ok", "self": True}
        try:
            async with ReplicaClient(timeout=1.0) as c:
                resp = await c._client.get(f"{base}/health")
                if resp.status_code == 200:
                    return {"node_id": node_id, "status": "ok",
                            "store": resp.json().get("store")}
        except Exception:
            pass
        return {"node_id": node_id, "status": "unreachable"}

    nodes = await asyncio.gather(
        *[check(n, config.peers[n]) for n in config.node_ids])
    online = sum(1 for n in nodes if n["status"] == "ok")
    return {"coordinator": config.node_id, "online": online,
            "total": len(nodes), "nodes": list(nodes)}


@app.get("/cluster/ring")
async def cluster_ring(key: str | None = None):
    out = {
        "node_id": config.node_id,
        "vnodes_per_node": config.vnodes,
        "ring_size": len(ring),
        "replication_factor": config.replication_factor,
        "quorums": {"R": config.read_quorum, "W": config.write_quorum},
    }
    if key is not None:
        out["key"] = key
        out["replicas"] = ring.get_replicas(key, n=config.replication_factor)
        out["primary"] = ring.get_primary(key)
    return out
