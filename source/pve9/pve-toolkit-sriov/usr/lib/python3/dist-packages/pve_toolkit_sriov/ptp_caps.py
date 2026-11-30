"""Read and cache PTP Hardware Clock capabilities for PCI NIC functions."""

from __future__ import annotations

import copy
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from .constants import SYSFS_PCI_DEV
from .discovery import get_netdevs
from .system import CommandError, run

_PCI_RE = re.compile(r"^(?:0000:)?[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.[0-7]$")
DEFAULT_PTP_TTL_SECONDS = 60.0
DEFAULT_PTP_WORKERS = 8


class PtpCapabilityCache:
    """Cache read-only host PTP metadata per PCI function."""

    def __init__(
        self,
        ttl: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.ttl = _ttl_value(ttl)
        self.clock = clock
        self._lock = threading.RLock()
        self._entries: dict[str, dict] = {}

    def get(self, pci: str, *, force: bool = False) -> dict:
        """Return one capability record without probing under the cache lock."""
        key = _normalize_pci(pci)
        return self.get_many([key], force=force)[key]

    def get_many(self, pcis: list[str], *, force: bool = False) -> dict[str, dict]:
        """Return multiple records, probing cache misses in parallel and unlocked."""
        keys = list(dict.fromkeys(_normalize_pci(item) for item in pcis))
        missing = self._missing(keys, force)
        if missing:
            values = self._probe_many(missing)
            self._store_many(missing, values)
        with self._lock:
            return {
                key: copy.deepcopy(self._entries[key]["data"])
                for key in keys if key in self._entries
            }

    def _probe_many(self, keys: list[str]) -> list[dict]:
        """Probe PCI functions outside the shared cache lock."""
        workers = min(DEFAULT_PTP_WORKERS, len(keys))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            return list(pool.map(_probe_pci_ptp_capabilities, keys))

    def _store_many(self, keys: list[str], values: list[dict]) -> None:
        """Store freshly probed PTP records with one short critical section."""
        with self._lock:
            for key, value in zip(keys, values, strict=False):
                self._entries[key] = {
                    "updated_at": self.clock(), "data": value,
                }

    def invalidate(self, pci: str | None = None) -> None:
        """Discard cached metadata after VF/driver/runtime changes."""
        with self._lock:
            if pci is None:
                self._entries.clear()
                return
            self._entries.pop(_normalize_pci(pci), None)

    def stats(self) -> dict:
        """Return bounded non-sensitive cache diagnostics."""
        with self._lock:
            valid = sum(not self._expired(item) for item in self._entries.values())
        return {"ttl_seconds": self.ttl, "cached_entries": valid}

    def _missing(self, keys: list[str], force: bool) -> list[str]:
        """Return PCI keys requiring a fresh probe."""
        with self._lock:
            return [
                key for key in keys
                if force or self._expired(self._entries.get(key))
            ]

    def _probe_entry(self, key: str) -> dict:
        """Probe one PCI function and timestamp the result."""
        return {
            "updated_at": self.clock(),
            "data": _probe_pci_ptp_capabilities(key),
        }

    def _expired(self, entry: dict | None) -> bool:
        """Return whether a cache entry is missing or outside its TTL."""
        if not entry:
            return True
        return self.clock() - float(entry["updated_at"]) >= self.ttl


def pci_ptp_capabilities(pci: str) -> dict:
    """Return uncached PHC and timestamping information for one PCI function."""
    return _probe_pci_ptp_capabilities(_normalize_pci(pci))


def _probe_pci_ptp_capabilities(pci: str) -> dict:
    """Probe one PCI function without consulting the shared cache."""
    phcs = _phcs_for_pci(pci)
    netdevs = get_netdevs(pci)
    stamps = [_timestamping(iface) for iface in netdevs]
    driver = _driver_name(pci)
    state, note = _capability_state(driver, netdevs)
    return {
        "ptp_capable": bool(phcs) or any(item["ptp_capable"] for item in stamps),
        "phcs": phcs,
        "phc_device": phcs[0]["device"] if phcs else "",
        "phc_clock_name": phcs[0]["clock_name"] if phcs else "",
        "ptp_hw_tx": any(item["hw_tx"] for item in stamps),
        "ptp_hw_rx": any(item["hw_rx"] for item in stamps),
        "timestamping": stamps,
        "capability_state": state,
        "capability_note": note,
        "driver": driver,
    }


def _capability_state(driver: str, netdevs: list[str]) -> tuple[str, str]:
    """Describe when host-side PTP probing is unavailable by design."""
    if driver == "vfio-pci" and not netdevs:
        return (
            "guest-owned",
            "VF is bound to vfio-pci; host PTP capability is unavailable.",
        )
    if not netdevs:
        return "unavailable", "No host network interface is available for probing."
    return "available", ""


def _phcs_for_pci(pci: str) -> list[dict]:
    target = Path(SYSFS_PCI_DEV.format(pci=pci))
    try:
        target = target.resolve()
    except OSError:
        return []
    rows = []
    for phc in sorted(Path("/sys/class/ptp").glob("ptp*")):
        try:
            parent = (phc / "device").resolve()
        except OSError:
            continue
        if target != parent and target not in parent.parents:
            continue
        rows.append({
            "device": f"/dev/{phc.name}",
            "clock_name": _read(phc / "clock_name"),
        })
    return rows


def _timestamping(iface: str) -> dict:
    data = {"iface": iface, "ptp_capable": False, "hw_tx": False, "hw_rx": False}
    try:
        text = run(["ethtool", "-T", iface], timeout=8).stdout
    except (CommandError, FileNotFoundError):
        return data
    lower = text.lower()
    data["hw_tx"] = "hardware-transmit" in lower
    data["hw_rx"] = "hardware-receive" in lower
    match = re.search(r"PTP Hardware Clock:\s*(-?\d+)", text, re.IGNORECASE)
    phc_index = int(match.group(1)) if match else -1
    data["phc_index"] = phc_index
    data["ptp_capable"] = phc_index >= 0 or data["hw_tx"] or data["hw_rx"]
    return data


def _driver_name(pci: str) -> str:
    """Return the currently bound host driver name."""
    path = Path(SYSFS_PCI_DEV.format(pci=pci)) / "driver"
    try:
        return path.resolve().name
    except OSError:
        return ""


def _normalize_pci(pci: str) -> str:
    value = str(pci).strip()
    if not _PCI_RE.fullmatch(value):
        return value.removeprefix("0000:")
    return value.removeprefix("0000:")


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _ttl_value(value: float | None) -> float:
    """Return a bounded PTP cache TTL from config or environment."""
    if value is None:
        raw = os.environ.get("PVETK_SRIOV_PTP_CACHE_TTL", str(DEFAULT_PTP_TTL_SECONDS))
        try:
            value = float(raw)
        except ValueError:
            value = DEFAULT_PTP_TTL_SECONDS
    return max(1.0, min(float(value), 300.0))


ptp_cache = PtpCapabilityCache()
