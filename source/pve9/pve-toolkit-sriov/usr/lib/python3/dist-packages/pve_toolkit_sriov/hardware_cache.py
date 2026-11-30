"""Short-lived shared Mellanox hardware inventory cache.

Slow MFT/PTP work is deliberately performed outside the shared state lock so
concurrent status requests do not queue behind a probe while reading cached data.
"""

from __future__ import annotations

import copy
import os
import threading
import time
from typing import Callable

from .inventory import list_adapters
from .mellanox import list_physical_cards, normalize_pci

DEFAULT_TTL_SECONDS = 30.0
DEFAULT_CONFIG_TTL_SECONDS = 300.0


class HardwareSnapshotCache:
    """Cache adapter/card inventory for a small bounded time window."""

    def __init__(
        self, ttl: float | None = None, config_ttl: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.ttl = _ttl_value(ttl)
        self.config_ttl = _config_ttl_value(config_ttl)
        self.clock = clock
        self._lock = threading.RLock()
        self._adapter_refresh = threading.Lock()
        self._card_refresh = threading.Lock()
        self._generation = 0
        self._reset_data(clear_config=True)

    def adapters(self) -> list[dict]:
        """Return cached PF inventory, refreshing without holding the state lock."""
        return self._section("adapters", self._adapter_refresh, list_adapters)

    def cards(self) -> list[dict]:
        """Return cached card inventory, refreshing without holding the state lock."""
        return self._section("cards", self._card_refresh, list_physical_cards)

    def adapter(self, pci: str) -> dict | None:
        """Return one cached PF record by normalized PCI address."""
        wanted = normalize_pci(pci)
        for item in self.adapters():
            if normalize_pci(str(item.get("pci") or "")) == wanted:
                return item
        return None

    def invalidate(self) -> None:
        """Discard all cached hardware state after a mutation."""
        with self._lock:
            self._generation += 1
            self._reset_data(clear_config=True)

    def stats(self) -> dict:
        """Return non-sensitive cache metadata for diagnostics/tests."""
        with self._lock:
            self._expire_if_needed()
            return {
                "ttl_seconds": self.ttl,
                "config_ttl_seconds": self.config_ttl,
                "adapters_cached": self._adapters is not None,
                "cards_cached": self._cards is not None,
                "config_entries": len(self._config_cache),
            }

    def _section(self, name: str, refresh_lock, loader) -> list[dict]:
        """Return one section while serializing only the expensive refresh work."""
        cached = self._cached(name)
        if cached is not None:
            return cached
        with refresh_lock:
            cached = self._cached(name)
            if cached is not None:
                return cached
            generation, config = self._refresh_seed()
            data = loader(config)
            return self._store(name, generation, config, data)

    def _cached(self, name: str) -> list[dict] | None:
        """Return a deep copy of one valid section, if available."""
        with self._lock:
            self._expire_if_needed()
            value = getattr(self, f"_{name}")
            return copy.deepcopy(value) if value is not None else None

    def _refresh_seed(self) -> tuple[int, dict]:
        """Copy shared query state before an unlocked hardware refresh."""
        with self._lock:
            return self._generation, dict(self._config_cache)

    def _store(self, name: str, generation: int, config: dict, data) -> list[dict]:
        """Publish a refresh unless a mutation invalidated it in the meantime."""
        with self._lock:
            if generation == self._generation:
                self._store_config(config)
                setattr(self, f"_{name}", data)
                self._touch()
            return copy.deepcopy(data)

    def _expire_if_needed(self) -> None:
        """Expire snapshots separately from the slower firmware query cache."""
        now = self.clock()
        config_expired = self._expired(self._config_updated_at, self.config_ttl, now)
        snapshot_expired = self._expired(self._updated_at, self.ttl, now)
        if not config_expired and not snapshot_expired:
            return
        self._generation += 1
        if config_expired:
            self._reset_data(clear_config=True)
        else:
            self._reset_data(clear_config=False)

    @staticmethod
    def _expired(updated_at: float | None, ttl: float, now: float) -> bool:
        """Return whether one cache timestamp has exceeded its TTL."""
        return updated_at is not None and now - updated_at >= ttl

    def _store_config(self, config: dict) -> None:
        """Publish firmware queries and start their independent TTL."""
        if config != self._config_cache:
            self._config_cache.update(config)
            self._config_updated_at = self.clock()

    def _touch(self) -> None:
        """Start the bounded snapshot TTL at the first hardware read."""
        if self._updated_at is None:
            self._updated_at = self.clock()

    def _reset_data(self, clear_config: bool) -> None:
        """Reset snapshots and optionally discard expensive firmware state."""
        self._updated_at = None
        self._adapters: list[dict] | None = None
        self._cards: list[dict] | None = None
        if clear_config or not hasattr(self, "_config_cache"):
            self._config_cache: dict = {}
            self._config_updated_at: float | None = None


def _config_ttl_value(value: float | None) -> float:
    """Return the bounded TTL used for expensive firmware configuration probes."""
    if value is None:
        raw = os.environ.get(
            "PVETK_SRIOV_FIRMWARE_CACHE_TTL", str(DEFAULT_CONFIG_TTL_SECONDS)
        )
        try:
            value = float(raw)
        except ValueError:
            value = DEFAULT_CONFIG_TTL_SECONDS
    return max(30.0, min(float(value), 600.0))


def _ttl_value(value: float | None) -> float:
    """Return a safe TTL from an explicit value or environment override."""
    if value is None:
        raw = os.environ.get("PVETK_SRIOV_HARDWARE_CACHE_TTL", str(DEFAULT_TTL_SECONDS))
        try:
            value = float(raw)
        except ValueError:
            value = DEFAULT_TTL_SECONDS
    return max(1.0, min(float(value), 60.0))


hardware_cache = HardwareSnapshotCache()
