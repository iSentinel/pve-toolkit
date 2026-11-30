"""Detect host time-sync capabilities exposed to Proxmox guests."""

from __future__ import annotations

import shutil
from pathlib import Path

from .system import run


def inspect_capabilities() -> dict:
    """Return VMClock and host PHC capabilities without changing the host."""
    binary = _qemu_binary()
    return {
        "qemu_binary": binary or "",
        "vmclock_supported": _vmclock_supported(binary),
        "hardware_phcs": list_host_phcs(),
    }


def list_host_phcs() -> list[dict]:
    """Enumerate host PTP Hardware Clock class devices."""
    rows = []
    for item in sorted(Path("/sys/class/ptp").glob("ptp*")):
        name = _read(item / "clock_name")
        device = f"/dev/{item.name}"
        pci = _pci_ancestor(item)
        netdevs = _netdevs_for_device(item)
        rows.append({
            "device": device,
            "clock_name": name,
            "pci": pci,
            "netdevs": netdevs,
            "virtual": _is_virtual_clock(name),
        })
    return rows


def _qemu_binary() -> str | None:
    for name in ("kvm", "qemu-system-x86_64"):
        path = shutil.which(name)
        if path:
            return path
    return None


def _vmclock_supported(binary: str | None) -> bool:
    if not binary:
        return False
    result = run([binary, "-device", "help"], check=False, timeout=10)
    text = f"{result.stdout}\n{result.stderr}".lower()
    return any("vmclock" in line for line in text.splitlines())


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _pci_ancestor(ptp: Path) -> str:
    try:
        resolved = (ptp / "device").resolve()
    except OSError:
        return ""
    for part in reversed(resolved.parts):
        if len(part) == 12 and part[4] == ":" and part[7] == ":" and part[10] == ".":
            return part
    return ""


def _netdevs_for_device(ptp: Path) -> list[str]:
    try:
        target = (ptp / "device").resolve()
    except OSError:
        return []
    rows = []
    for netdev in Path("/sys/class/net").glob("*"):
        try:
            if (netdev / "device").resolve() == target:
                rows.append(netdev.name)
        except OSError:
            continue
    return rows


def _is_virtual_clock(name: str) -> bool:
    value = name.lower()
    return "kvm virtual ptp" in value or "vmclock" in value or "virtual machine" in value
