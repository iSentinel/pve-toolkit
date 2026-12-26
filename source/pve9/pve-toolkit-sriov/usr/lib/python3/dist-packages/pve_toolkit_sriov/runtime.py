"""Apply and restore persisted SR-IOV state through sysfs and iproute2."""

from .writer_lock import mutating, guard_write

import json
import os
import re
import time
from pathlib import Path

from loguru import logger

from dataclasses import asdict

from .audit import write_event
from .cluster import local_node
from .constants import MAX_VF_COUNT, SYSFS_NET_DEVICE, SYSFS_NUMVFS, SYSFS_TOTALVFS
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
    allow_changes: bool = True,
    on_write=lambda: None,
) -> dict:
    """Apply one desired adapter configuration and return change metadata.

    ``on_write`` is called once, right before the first change of the
    adapter. An error without this call means that nothing was changed.
    """
    if execution_guard is not None:
        execution_guard()
    guard_write()
    config.validate()
    _check_retained_receipt(config, execution_guard)
    iface = _resolve_iface(config)
    device = require_physical_interface(iface)
    maximum = _read_max_vfs(device)
    if maximum is None or config.vf_count > maximum:
        raise RuntimeError("Runtime VF capacity unavailable or insufficient")
    current = _vf_count(iface)
    if force_macs and execution_guard is None:
        raise RuntimeError('MAC recovery requires reviewed execution guard')
    if current == config.vf_count and not force_macs:
        verify_runtime(config, iface)
        return _apply_result(config, iface, current, changed=False)
    if not allow_changes:
        raise RuntimeError("Reviewed no-op cannot become a runtime write")
    _vf_identity(config, iface, current)
    _guard_running_vfs(config, current, protect_running_vms)
    guard = execution_guard or (lambda: None)
    on_write()
    _set_vf_count(iface, config.vf_count, config.reset_vfs, execution_guard=guard)
    if config.vf_count:
        _assign_macs(iface, config.mac_prefix, config.vf_count, execution_guard=guard)
    verify_runtime(config, iface)
    logger.success("Applied SR-IOV runtime state for {} ({})", config.pci, iface)
    return _apply_result(config, iface, current, changed=True)


def _check_retained_receipt(config, execution_guard) -> None:
    """Reject foreign-node evidence and unfinished restores.

    A VERIFIED record of this node describes a finished restore. It does not
    limit later changes of the desired configuration.
    """
    from . import runtime_recovery

    retained = runtime_recovery.read(config.pci)
    if retained is None:
        return
    if retained.get("node") != local_node():
        raise RuntimeError("Retained VF restore identity requires manual review")
    if retained['phase'] == 'VERIFIED':
        return
    if retained.get("desired") != asdict(config):
        raise RuntimeError("Retained VF restore identity requires manual review")
    if execution_guard is None:
        raise RuntimeError("Interrupted reviewed VF restore requires fresh Review & restore")


def _vf_count(iface: str) -> int:
    """Read a known, bounded VF count without treating missing data as zero."""
    raw = read_sysfs(SYSFS_NUMVFS.format(iface=iface))
    if raw is None or not re.fullmatch(r"[0-9]{1,3}", raw):
        raise RuntimeError("Runtime VF count is unknown")
    count = int(raw)
    if count > MAX_VF_COUNT:
        raise RuntimeError("Runtime VF count exceeds supported range")
    return count


def _vf_identity(config, iface: str, count: int) -> tuple[str, ...]:
    """Verify indexed VF PCI identities and reciprocal PF links from sysfs."""
    device = require_physical_interface(iface).resolve(strict=True)
    expected = config.pci.lower().removeprefix("0000:")
    if device.name.lower() != "0000:" + expected:
        raise RuntimeError("Physical interface identity changed")
    if _vf_count(iface) != count:
        raise RuntimeError("Runtime VF count changed")
    links = list(device.glob("virtfn*"))
    if {link.name for link in links} != {f"virtfn{i}" for i in range(count)}:
        raise RuntimeError("Incomplete indexed VF topology")
    identities = []
    for index in range(count):
        link = device / f"virtfn{index}"
        if not link.is_symlink():
            raise RuntimeError("Invalid VF topology link")
        vf = link.resolve(strict=True)
        if not re.fullmatch(r"0000:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]", vf.name):
            raise RuntimeError("Invalid VF PCI identity")
        if not (vf / "physfn").is_symlink() or (vf / "physfn").resolve(strict=True) != device:
            raise RuntimeError("VF belongs to a different PF")
        identities.append(vf.name)
    if len(set(identities)) != count:
        raise RuntimeError("Duplicate VF PCI identity")
    return tuple(identities)


def _observed_macs(payload: object, iface: str, count: int) -> dict[int, str]:
    """Reject missing, duplicate, malformed or ambiguous iproute2 VF rows."""
    if not isinstance(payload, list) or len(payload) != 1:
        raise RuntimeError("Ambiguous PF link observation")
    link = payload[0]
    if not isinstance(link, dict) or link.get("ifname") != iface:
        raise RuntimeError("PF link observation identity mismatch")
    rows = link.get("vfinfo_list", [])
    if not isinstance(rows, list) or len(rows) != count:
        raise RuntimeError("Incomplete VF MAC observation")
    observed = {}
    for row in rows:
        if not isinstance(row, dict) or type(row.get("vf")) is not int:
            raise RuntimeError("Invalid VF MAC row")
        index = row["vf"]
        values = [row[key] for key in ("address", "mac") if key in row]
        if (not values or any(not isinstance(v, str) or not re.fullmatch(
                r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", v) for v in values)
                or len({v.lower() for v in values}) != 1):
            raise RuntimeError("Invalid or ambiguous VF MAC address")
        if index in observed or not 0 <= index < count:
            raise RuntimeError("Duplicate or unexpected VF index")
        observed[index] = values[0].lower()
    return observed


def observe_runtime(config, iface: str, count: int) -> dict[int, str]:
    """Read MACs independently between matching indexed topology snapshots."""
    before = _vf_identity(config, iface, count)
    result = run(["ip", "-j", "-d", "link", "show", "dev", iface], timeout=10)
    observed = _observed_macs(json.loads(result.stdout), iface, count)
    if before != _vf_identity(config, iface, count):
        raise RuntimeError("VF topology changed during MAC observation")
    return observed


def verify_runtime(config, iface: str) -> None:
    """Require desired count and exact per-index MAC state before success."""
    observed = observe_runtime(config, iface, config.vf_count)
    expected = {i: build_vf_mac(config.mac_prefix, i).lower()
                for i in range(config.vf_count)}
    if observed != expected:
        raise RuntimeError("Runtime VF MAC drift requires reviewed restore")


@mutating
def restore_all(*, protect_running_vms: bool = True) -> dict:
    """Restore admitted PFs; stop the batch after an uncertain outcome."""
    from .jobs import require_root_restore_scope

    require_root_restore_scope()
    if protect_running_vms is not True:
        raise RuntimeError("Running-VM protection cannot be disabled")
    _settle_udev()
    results = _restore_batch(list_configs())
    if any(item.get("changed") is not False for item in results):
        from .hardware_cache import hardware_cache
        from .vf_cache import vf_cache
        hardware_cache.invalidate()
        vf_cache.invalidate()
    return _restore_summary(results)


def _restore_batch(configs) -> list[dict]:
    """Restore every PF; stop after an outcome that is not certain.

    A PF that failed before its first write, for example a missing card,
    does not hold back the other PFs.
    """
    from .jobs import require_root_restore_scope

    results = []
    stopped = False
    for config in configs:
        if stopped:
            results.append({"pci": config.pci, "status": "not_attempted",
                            "changed": False, "error": "Earlier PF outcome is uncertain"})
            continue
        require_root_restore_scope()
        result = _restore_one(config, protect_running_vms=True)
        results.append(result)
        stopped = result.get("changed") is None
    return results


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
    writes = []
    try:
        result = apply_runtime(
            config, protect_running_vms=protect_running_vms,
            on_write=lambda: writes.append(True),
        )
    except Exception as exc:  # noqa: BLE001 - aggregate restore failures
        return _restore_failure(config, iface, attempt, str(exc),
                                uncertain=bool(writes))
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
    current = _vf_count(iface)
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


def _restore_failure(config, iface, attempts: int, error: str, *,
                     uncertain: bool = False) -> dict:
    """Audit failure without claiming that an attempted write had no effect."""
    write_event(
        "ERROR", "restore.failed", "Persisted SR-IOV restore failed",
        pci=config.pci, iface=iface, desired_vfs=config.vf_count,
        attempts=attempts, error=error,
    )
    return {
        "pci": config.pci,
        "iface": iface,
        "desired_vfs": config.vf_count,
        "changed": None if uncertain else False,
        "status": "failed",
        "attempts": attempts,
        "error": error,
    }


def _restore_summary(results: list[dict]) -> dict:
    """Return aggregate status, including held and unattempted PFs."""
    failed = [item for item in results
              if item.get("status") not in {"applied", "verified"}]
    applied = [item["pci"] for item in results if item.get("status") == "applied"]
    verified = [item["pci"] for item in results if item.get("status") == "verified"]
    return {
        "ok": not failed,
        "applied": applied,
        "verified": verified,
        "changed": any(item.get("changed") is not False for item in results),
        "outcome_uncertain": any(item.get("changed") is None for item in results),
        "failed": failed,
        "results": results,
    }
