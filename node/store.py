"""Local storage for one Quorix node.

Two parts:
  - a dict in RAM, so reads are fast
  - an append-only log on disk, so nothing is lost on restart

Every write goes to the log first (and gets flushed), then into the
dict. That order matters — if the process dies in between, the log
still has the write and replay will bring it back. The reverse order
would lose data.

On startup I replay the whole log to rebuild the dict. Replay uses
the same "newer wins" rule as live writes, so if a line somehow got
written twice it can't roll the value backwards.

One thing to remember: in Docker, DATA_DIR has to be a volume or
the data dies with the container. I set that up in docker-compose.yml.
fsync is off by default because it's slow; turn it on with FSYNC=true
if you want the stronger guarantee.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

from .version import Record


class Store:
    def __init__(self, data_dir: str | Path, fsync: bool = False):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = self.data_dir / "quorix.log"
        self.fsync = fsync
        self._lock = threading.RLock()
        self._data: dict[str, Record] = {}
        self._log_file = open(self.log_path, "a", encoding="utf-8")
        self._replay()

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------
    def _replay(self) -> None:
        # Rebuild state from the log, oldest line first.
        if not self.log_path.exists():
            return
        with open(self.log_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = Record.from_dict(json.loads(line))
                except (json.JSONDecodeError, KeyError):
                    # Half-written last line after a crash — just skip it.
                    continue
                self._apply_in_memory(rec)

    def _append_log(self, rec: Record) -> None:
        self._log_file.write(json.dumps(rec.to_dict()) + "\n")
        self._log_file.flush()
        if self.fsync:
            import os

            os.fsync(self._log_file.fileno())

    def _apply_in_memory(self, rec: Record) -> bool:
        # Only apply if this record actually wins. A stale replica
        # write arriving late should never overwrite a newer value.
        current = self._data.get(rec.key)
        if current is not None and not rec.is_newer_than(current):
            return False
        self._data[rec.key] = rec
        return True

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def put(self, key: str, value: str, timestamp: int, node_id: str) -> Record:
        rec = Record(key=key, value=value, timestamp=timestamp,
                     node_id=node_id, tombstone=False)
        return self.apply_record(rec)

    def delete(self, key: str, timestamp: int, node_id: str) -> Record:
        # Delete = write a tombstone with a newer timestamp. The key
        # stays in the dict (marked deleted) so an old copy sitting
        # on some offline replica can't resurrect it later.
        rec = Record(key=key, value=None, timestamp=timestamp,
                     node_id=node_id, tombstone=True)
        return self.apply_record(rec)

    def apply_record(self, rec: Record) -> Record:
        """Persist + apply a record. Used for client writes, replica
        writes and read repair — all three go through the same path."""
        with self._lock:
            current = self._data.get(rec.key)
            if current is not None and not rec.is_newer_than(current):
                return current
            self._append_log(rec)
            self._data[rec.key] = rec
            return rec

    def get_record(self, key: str) -> Record | None:
        """Raw record, tombstones included. None if never seen."""
        with self._lock:
            return self._data.get(key)

    def get(self, key: str) -> str | None:
        """The live value, or None if missing / deleted."""
        rec = self.get_record(key)
        if rec is None or rec.tombstone:
            return None
        return rec.value

    def keys(self) -> list[str]:
        with self._lock:
            return list(self._data.keys())

    def __len__(self) -> int:
        with self._lock:
            return len(self._data)

    def stats(self) -> dict:
        with self._lock:
            tombstones = sum(1 for r in self._data.values() if r.tombstone)
            return {
                "total_records": len(self._data),
                "live_keys": len(self._data) - tombstones,
                "tombstones": tombstones,
                "log_path": str(self.log_path),
            }

    def close(self) -> None:
        with self._lock:
            try:
                self._log_file.flush()
                self._log_file.close()
            except Exception:
                pass
