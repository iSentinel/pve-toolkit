"""Short-lived shared VM/VF ownership and usage cache.

The Proxmox UI opens VM SR-IOV, health and assignment views close together.
Those views need the same VM configs and VF ownership information.  Keeping a
small node-local snapshot avoids repeatedly spawning one ``pvesh`` process per
VM while mutations still perform an uncached final validation.
"""

from __future__ import annotations

import copy
import os
import threading
import time
from typing import Callable

from .ptp_caps import ptp_cache
from .vm_vf import build_vf_snapshot, build_vf_usage

DEFAULT_TTL_SECONDS = 30.0


class VfSnapshotCache:
    """Cache per-node VF inventory with lazy detailed usage rows."""

    def __init__(
        self,
        ttl: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.ttl = _ttl_value(ttl)
        self.clock = clock
        self._lock = threading.RLock()
        self._entries: dict[str, dict] = {}

    def snapshot(self, node: str, *, force: bool = False) -> dict:
        """Return one ownership snapshot, refreshing after TTL or on request."""
        key = _node_key(node)
        with self._lock:
            entry = self._refresh(key) if force else self._entry(key)
            return copy.deepcopy(entry["snapshot"])

    def usage(self, node: str, *, force: bool = False) -> list[dict]:
        """Return detailed VF usage rows built from the shared snapshot."""
        key = _node_key(node)
        with self._lock:
            entry = self._refresh(key) if force else self._entry(key)
            if entry["usage"] is None:
                entry["usage"] = build_vf_usage(entry["snapshot"])
            return copy.deepcopy(entry["usage"])

    def invalidate(self, node: str | None = None) -> None:
        """Discard cached VF state after VM or VF mutations."""
        with self._lock:
            if node is None:
                self._entries.clear()
                ptp_cache.invalidate()
                return
            self._entries.pop(_node_key(node), None)
            ptp_cache.invalidate()

    def stats(self, node: str) -> dict:
        """Return non-sensitive cache metadata for diagnostics/tests."""
        key = _node_key(node)
        with self._lock:
            entry = self._entries.get(key)
            valid = bool(entry) and not self._expired(entry)
            return {
                "node": key,
                "ttl_seconds": self.ttl,
                "snapshot_cached": valid,
                "usage_cached": bool(valid and entry.get("usage") is not None),
            }

    def _entry(self, key: str) -> dict:
        """Return a valid cache entry, creating one when missing or expired."""
        entry = self._entries.get(key)
        if entry is None or self._expired(entry):
            entry = self._refresh(key)
        return entry

    def _refresh(self, key: str) -> dict:
        """Build and store one fresh node snapshot."""
        entry = {
            "updated_at": self.clock(),
            "snapshot": build_vf_snapshot(key),
            "usage": None,
        }
        self._entries[key] = entry
        return entry

    def _expired(self, entry: dict | None) -> bool:
        """Return whether an entry is outside the bounded TTL."""
        if not entry:
            return True
        return self.clock() - float(entry["updated_at"]) >= self.ttl


def _node_key(node: str) -> str:
    """Normalize one local Proxmox node name."""
    return str(node or "").strip()


def _ttl_value(value: float | None) -> float:
    """Return a safe TTL from an explicit value or environment override."""
    if value is None:
        raw = os.environ.get("PVETK_SRIOV_VF_CACHE_TTL", str(DEFAULT_TTL_SECONDS))
        try:
            value = float(raw)
        except ValueError:
            value = DEFAULT_TTL_SECONDS
    return max(1.0, min(float(value), 120.0))


vf_cache = VfSnapshotCache()
