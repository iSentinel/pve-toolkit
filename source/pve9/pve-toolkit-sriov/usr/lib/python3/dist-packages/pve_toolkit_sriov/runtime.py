"""Apply and restore persisted SR-IOV state through sysfs and iproute2."""

from .writer_lock import mutating, guard_write

import os
import time
from pathlib import Path

from loguru import logger

from .audit import write_event
from .constants import SYSFS_NET_DEVICE, SYSFS_NUMVFS, SYSFS_TOTALVFS
from .discovery import get_netdevs
from .mac import build_vf_mac
from .state import PersistedAdapterConfig, list_configs
from .system import CommandError, read_sysfs, run, write_sysfs
from .validation import require_physical_interface, validate_vf_count
from .vm_vf import running_vf_owners

DEFAULT_RESTORE_ATTEMPTS = 12
DEFAULT_RESTORE_RETRY_SECONDS = 1.0


@mutating
def apply_runtime(
    config: PersistedAdapterConfig,
    *,
    protect_running_vms: bool = True,
    execution_guard=None,
    force_macs=False,
) -> dict:
    """Apply one desired adapter configuration and return change metadata."""
    if execution_guard is not None:
        execution_guard()
    guard_write()
    iface = _resolve_iface(config)
    device = require_physical_interface(iface)
    maximum = _read_max_vfs(device)
    validate_vf_count(config.vf_count, maximum)
    current = int(read_sysfs(SYSFS_NUMVFS.format(iface=iface)) or 0)
    from . import runtime_recovery
    retained=runtime_recovery.read(config.pci)
    if retained and retained['phase']!='VERIFIED' and execution_guard is None:
        raise RuntimeError('Interrupted reviewed VF restore requires fresh Review & restore; automatic restore is blocked')
    if force_macs and execution_guard is None:raise RuntimeError('MAC recovery requires reviewed execution guard')
    if current == config.vf_count and not force_macs:
        return _apply_result(config, iface, current, changed=False)
    _guard_running_vfs(config, current, protect_running_vms)
    if execution_guard is None:
        _set_vf_count(iface, config.vf_count, config.reset_vfs)
    else:
        _set_vf_count(iface, config.vf_count, config.reset_vfs, execution_guard=execution_guard)
    if config.vf_count:
        if execution_guard is None:
            _assign_macs(iface, config.mac_prefix, config.vf_count)
        else:
            _assign_macs(iface, config.mac_prefix, config.vf_count, execution_guard=execution_guard)
    logger.success("Applied SR-IOV runtime state for {} ({})", config.pci, iface)
    return _apply_result(config, iface, current, changed=True)


@mutating
def restore_all(*, protect_running_vms: bool = True) -> dict:
    """Restore every persisted PF and aggregate failures after all attempts."""
    _settle_udev()
    results = [
        _restore_one(config, protect_running_vms=protect_running_vms)
        for config in list_configs()
    ]
    if any(item.get("changed") for item in results):
        from .hardware_cache import hardware_cache
        from .vf_cache import vf_cache
        hardware_cache.invalidate()
        vf_cache.invalidate()
    return _restore_summary(results)


@mutating
def disable_runtime(iface: str) -> None:
    """Remove all active VFs from a Physical Function."""
    require_physical_interface(iface)
    path = SYSFS_NUMVFS.format(iface=iface)
    current = read_sysfs(path)
    if current not in (None, "0"):
        guard_write()
        write_sysfs(path, "0")


def _restore_one(config, *, protect_running_vms: bool) -> dict:
    """Wait for one PF, apply it, and convert any failure to result data."""
    attempts, delay = _restore_settings()
    for attempt in range(1, attempts + 1):
        ready, iface, reason = _runtime_readiness(config)
        if ready:
            return _attempt_apply(config, iface, attempt, protect_running_vms)
        _log_retry(config, iface, attempt, attempts, reason)
        if attempt < attempts:
            time.sleep(delay)
    return _restore_failure(config, iface, attempts, reason)


def _attempt_apply(config, iface, attempt: int, protect_running_vms: bool) -> dict:
    """Apply one ready PF and distinguish mutation from an idempotent check."""
    try:
        result = apply_runtime(
            config, protect_running_vms=protect_running_vms
        )
    except Exception as exc:  # noqa: BLE001 - aggregate restore failures
        return _restore_failure(config, iface, attempt, str(exc))
    changed = bool(result.get("changed"))
    result.update({
        "status": "applied" if changed else "verified",
        "attempts": attempt,
    })
    _audit_restore_success(config, iface, attempt, changed)
    return result


def _audit_restore_success(config, iface, attempt: int, changed: bool) -> None:
    """Audit a real restore mutation separately from an idempotent verification."""
    action = "restore.applied" if changed else "restore.verified"
    message = (
        "Persisted SR-IOV state restored"
        if changed else "Persisted SR-IOV state already matches runtime"
    )
    write_event(
        "INFO", action, message, pci=config.pci, iface=iface,
        desired_vfs=config.vf_count, changed=changed, attempts=attempt,
    )


def _runtime_readiness(config) -> tuple[bool, str, str]:
    """Return whether PF netdev and SR-IOV sysfs controls are ready."""
    iface = _resolve_iface(config)
    device = Path(SYSFS_NET_DEVICE.format(iface=iface))
    if not device.is_symlink():
        return False, iface, f"interface {iface} is not ready"
    numvfs = Path(SYSFS_NUMVFS.format(iface=iface))
    totalvfs = Path(SYSFS_TOTALVFS.format(iface=iface))
    if not numvfs.exists():
        return False, iface, f"{numvfs} is not ready"
    if config.vf_count and not totalvfs.exists():
        return False, iface, f"{totalvfs} is not ready"
    return True, iface, ""


def _guard_running_vfs(config, current: int, enabled: bool) -> None:
    """Block disruptive VF-count changes while current VFs back running VMs."""
    if not enabled or current <= 0:
        return
    owners = running_vf_owners(config.pci)
    if not owners:
        return
    vmids = sorted({str(item.get("vmid")) for item in owners if item.get("vmid")})
    joined = ", ".join(vmids) or "unknown"
    raise RuntimeError(
        f"Cannot change {config.pci} VF runtime state while assigned VFs "
        f"are used by running VM(s): {joined}."
    )


def _resolve_iface(config: PersistedAdapterConfig) -> str:
    """Prefer PCI discovery so interface renames do not break persistence."""
    interfaces = get_netdevs(config.pci)
    return interfaces[0] if interfaces else config.iface_hint


def _read_max_vfs(device) -> int | None:
    """Read sriov_totalvfs from a validated PCI PF path."""
    path = device / "sriov_totalvfs"
    if not path.exists():
        return None
    return int(path.read_text(encoding="utf-8").strip())


def _set_vf_count(iface: str, count: int, reset: bool, *, execution_guard=lambda: None) -> None:
    """Set the active VF count with an optional reset to zero first."""
    path = SYSFS_NUMVFS.format(iface=iface)
    current = int(read_sysfs(path) or 0)
    if reset and current and current != count:
        execution_guard()
        guard_write()
        write_sysfs(path, "0")
        current = 0
    if current != count:
        execution_guard()
        guard_write()
        write_sysfs(path, str(count))
    run(["udevadm", "settle"])
    execution_guard()
    guard_write()
    run(["ip", "link", "set", iface, "up"])


def _assign_macs(iface: str, prefix: str, count: int, *, execution_guard=lambda: None) -> None:
    """Assign deterministic VF MAC addresses through iproute2."""
    for index in range(count):
        mac = build_vf_mac(prefix, index)
        execution_guard()
        guard_write()
        run(["ip", "link", "set", iface, "vf", str(index), "mac", mac])


def _apply_result(config, iface: str, previous: int, changed: bool) -> dict:
    """Build one adapter restore result."""
    return {
        "pci": config.pci,
        "iface": iface,
        "desired_vfs": config.vf_count,
        "previous_vfs": previous,
        "changed": changed,
    }


def _restore_settings() -> tuple[int, float]:
    """Read bounded restore retry settings from the service environment."""
    attempts = _bounded_int(os.getenv("PVETK_SRIOV_RESTORE_ATTEMPTS"), 1, 60)
    delay = _bounded_float(os.getenv("PVETK_SRIOV_RESTORE_RETRY_SECONDS"), 0.1, 10.0)
    return attempts, delay


def _bounded_int(value: str | None, low: int, high: int) -> int:
    """Return a bounded integer setting or the project default."""
    try:
        parsed = int(str(value))
    except (TypeError, ValueError):
        parsed = DEFAULT_RESTORE_ATTEMPTS
    return max(low, min(parsed, high))


def _bounded_float(value: str | None, low: float, high: float) -> float:
    """Return a bounded floating-point retry delay or the project default."""
    try:
        parsed = float(str(value))
    except (TypeError, ValueError):
        parsed = DEFAULT_RESTORE_RETRY_SECONDS
    return max(low, min(parsed, high))


def _settle_udev() -> None:
    """Give udev a bounded chance to publish PF netdev/sysfs state."""
    try:
        run(["udevadm", "settle", "--timeout=10"], check=False, timeout=12)
    except CommandError as exc:
        write_event(
            "WARNING", "restore.udev-settle",
            "udevadm settle was unavailable; continuing with bounded PF retry",
            error=str(exc),
        )


def _log_retry(config, iface, attempt: int, total: int, reason: str) -> None:
    """Audit one retry while waiting for a PF to become ready."""
    write_event(
        "WARNING", "restore.retry", "Waiting for SR-IOV PF readiness",
        pci=config.pci, iface=iface, desired_vfs=config.vf_count,
        attempt=attempt, max_attempts=total, reason=reason,
    )


def _restore_failure(config, iface, attempts: int, error: str) -> dict:
    """Audit and return one adapter restore failure without stopping others."""
    write_event(
        "ERROR", "restore.failed", "Persisted SR-IOV restore failed",
        pci=config.pci, iface=iface, desired_vfs=config.vf_count,
        attempts=attempts, error=error,
    )
    return {
        "pci": config.pci,
        "iface": iface,
        "desired_vfs": config.vf_count,
        "changed": False,
        "status": "failed",
        "attempts": attempts,
        "error": error,
    }


def _restore_summary(results: list[dict]) -> dict:
    """Return aggregate restore status after every PF has been attempted."""
    failed = [item for item in results if item.get("status") == "failed"]
    applied = [item["pci"] for item in results if item.get("status") == "applied"]
    verified = [item["pci"] for item in results if item.get("status") == "verified"]
    return {
        "ok": not failed,
        "applied": applied,
        "verified": verified,
        "changed": bool(applied),
        "failed": failed,
        "results": results,
    }
