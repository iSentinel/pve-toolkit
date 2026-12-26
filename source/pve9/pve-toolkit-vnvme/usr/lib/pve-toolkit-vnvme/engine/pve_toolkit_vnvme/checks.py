"""Checks that verify the configured devices and report the result."""

from __future__ import annotations

import os
from typing import Any

from .devices import _sorted_namespaces
from .qemu_args import VMArgs
from .volumes import UnusedVolume, _unused_for_path


def _args_checks(vm: VMArgs) -> list[dict[str, str]]:
    """Return structural checks that do not need VM configuration."""
    checks = []
    checks.append(_unique_check("controller-id", [item.id for item in vm.controllers]))
    checks.append(_unique_check("drive-id", [item.id for item in vm.drives]))
    euis = [item.eui64 for item in vm.namespaces if item.eui64]
    checks.append(_unique_check("eui64", euis))
    if vm.has_legacy_lbads():
        checks.append(_check("legacy-lbads", False, "Legacy lbads= detected", "warning"))
    for ns in vm.namespaces:
        if ns.needs_eui64_numeric_repair:
            checks.append(_check(
                f"nvme{ns.nvme_index}-eui64",
                False,
                f"nvme{ns.nvme_index}: EUI-64 must be serialized as a QEMU UINT64",
            ))
    if vm.has_incomplete_drives():
        checks.append(_check("drive-params", False, "Incomplete -drive parameters", "warning"))
    return checks


def _path_check(label: str, path: str, vm_state: str) -> dict[str, str]:
    """Classify an absent device path as inactive only for a stopped VM."""
    if os.path.exists(path):
        return _check(f"{label}-path", True, path)
    if path.startswith("/dev/") and vm_state == "stopped":
        return _check(
            f"{label}-path",
            False,
            f"{path} is inactive; it will be activated automatically before VM start",
            "warning",
        )
    return _check(
        f"{label}-path", False,
        f"{path} is inactive or missing; use Activate backing",
    )


def _device_checks(
    vm: VMArgs, unused: list[UnusedVolume], vm_state: str
) -> list[dict[str, str]]:
    """Validate every namespace and its backing volume link."""
    checks = []
    drives = {item.id: item for item in vm.drives}
    ctrls = {item.id: item for item in vm.controllers}
    for ns in _sorted_namespaces(vm):
        label = f"nvme{ns.nvme_index}"
        drive = drives.get(ns.drive)
        checks.append(_check(f"{label}-drive", bool(drive), f"{label}: drive link"))
        checks.append(_check(f"{label}-controller", ns.bus in ctrls, f"{label}: controller link"))
        if drive:
            checks.append(_path_check(label, drive.file, vm_state))
            link = _unused_for_path(unused, drive.file)
            checks.append(_check(
                f"{label}-unused", bool(link),
                f"{label}: backing volume is preserved as unusedN",
            ))
    return checks


def _unique_check(name: str, values: list[Any]) -> dict[str, str]:
    """Return a consistency result for unique identifiers."""
    ok = len(values) == len(set(values))
    return _check(name, ok, f"{name}: {'unique' if ok else 'duplicates found'}")


def _check(name: str, ok: bool, message: str, bad: str = "error") -> dict[str, str]:
    """Build one standard diagnostic record."""
    return {"id": name, "status": "ok" if ok else bad, "message": message}


def _verify_message(level: str, checks: list[dict[str, str]]) -> str:
    """Return a concise human-readable Verify summary for task logs."""
    if level == "ok":
        return "Virtual NVMe verification passed"
    selected = [item for item in checks if item["status"] == level]
    details = "; ".join(f"{item['id']}: {item['message']}" for item in selected[:8])
    if level == "error":
        return f"Virtual NVMe verification failed: {details}"
    return f"Virtual NVMe verification completed with warnings: {details}"


def _check_level(checks: list[dict[str, str]]) -> str:
    """Return overall diagnostics severity."""
    if any(item["status"] == "error" for item in checks):
        return "error"
    if any(item["status"] == "warning" for item in checks):
        return "warning"
    return "ok"
