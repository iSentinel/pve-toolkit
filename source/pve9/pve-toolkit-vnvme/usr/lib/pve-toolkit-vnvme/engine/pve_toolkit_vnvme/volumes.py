"""Read the VM configuration and its unused volumes. Nothing is changed here."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

from .client import ProxmoxClient, VirtualNvmeError
from .qemu_args import DriveParams


@dataclass(frozen=True)
class UnusedVolume:
    """One existing ``unusedN`` volume owned by the VM."""

    slot: str
    volid: str
    path: str = ""


def _drive_params_for_volume(
    client: ProxmoxClient,
    volid: str,
    path: str,
) -> DriveParams:
    """Return QEMU drive parameters after a native PVE storage move.

    The Proxmox storage plugin remains authoritative for the volume/path. The
    Virtual NVMe manager only selects QEMU cache/AIO defaults needed by the
    custom ``-drive`` wrapper. Unknown custom storage types fall back to path
    shape instead of receiving storage-specific management code.
    """
    storage = volid.split(":", 1)[0]
    storage_type = client.pvesm_type(storage)
    block_types = {"lvm", "lvmthin", "iscsi", "iscsidirect"}
    file_types = {"dir", "btrfs", "nfs", "cifs", "glusterfs"}
    if storage_type in block_types:
        return DriveParams.lvm()
    if storage_type == "zfspool":
        return DriveParams.zfs()
    if storage_type in file_types:
        return DriveParams.dir(_volume_format(volid, path))
    if storage_type == "rbd" or path.startswith("rbd:"):
        return DriveParams(if_="none", format="raw", cache="none", aio="io_uring")
    if path.startswith("/dev/zvol/"):
        return DriveParams.zfs()
    if path.startswith("/dev/"):
        return DriveParams.lvm()
    if path.startswith("/"):
        return DriveParams.dir(_volume_format(volid, path))
    return DriveParams.for_file(path)


def _volume_format(volid: str, path: str) -> str:
    """Infer a file-backed image format from the PVE volume/path name."""
    lowered = f"{volid} {path}".lower()
    for fmt in ("qcow2", "vmdk", "raw"):
        if lowered.endswith(f".{fmt}") or f".{fmt} " in lowered:
            return fmt
    return "raw"


def _require_vm(client: ProxmoxClient, vmid: str) -> dict[str, str]:
    """Return VM config or fail with a clear error."""
    if not str(vmid).isdigit() or not client.qm_exists(vmid):
        raise VirtualNvmeError(f"VM {vmid} does not exist")
    return client.qm_config(vmid)


def _require_mutable_vm(client: ProxmoxClient, vmid: str) -> dict[str, str]:
    """Require an existing, stopped, unlocked VM."""
    config = _require_vm(client, vmid)
    client.assert_no_pending(vmid)
    _require_stopped_unlocked(client, vmid, config)
    return config


def _require_stopped_unlocked(
    client: ProxmoxClient,
    vmid: str,
    config: dict[str, str],
) -> None:
    """Reject writes while the VM is running or PVE-locked."""
    state = client.qm_status(vmid)
    if state != "stopped":
        raise VirtualNvmeError(f"VM {vmid} must be stopped (current state: {state})")
    if config.get("lock"):
        raise VirtualNvmeError(f"VM {vmid} is locked: {config['lock']}")


def _unused_value_volid(value: str) -> str:
    """Extract a PVE volume ID from a serialized ``unusedN`` value."""
    first = str(value or "").split(",", 1)[0].strip()
    if first.startswith("file="):
        first = first[5:]
    elif first.startswith("volume="):
        first = first[7:]
    return first


def _unused_volumes(config: dict[str, str]) -> list[UnusedVolume]:
    """Parse all ``unusedN`` entries without interpreting storage type."""
    rows = []
    for key, value in config.items():
        if re.fullmatch(r"unused\d+", key):
            volid = _unused_value_volid(value)
            if volid:
                rows.append(UnusedVolume(key, volid))
    return sorted(rows, key=lambda item: int(item.slot[6:]))


def _unused_by_slot(config: dict[str, str], slot: str) -> UnusedVolume:
    """Return an exact unused slot selected by the user."""
    for item in _unused_volumes(config):
        if item.slot == slot:
            return item
    raise VirtualNvmeError(f"Unused volume slot {slot} was not found")


def _resolve_unused(client: ProxmoxClient, config: dict[str, str]) -> list[UnusedVolume]:
    """Resolve paths for unused volumes, ignoring individually broken entries."""
    rows = []
    for item in _unused_volumes(config):
        try:
            rows.append(UnusedVolume(item.slot, item.volid, client.pvesm_path(item.volid)))
        except VirtualNvmeError:
            rows.append(item)
    return rows


def _find_unused_for_path(
    client: ProxmoxClient,
    config: dict[str, str],
    path: str,
) -> UnusedVolume | None:
    """Find the unused volume whose resolved path backs one NVMe drive."""
    return _unused_for_path(_resolve_unused(client, config), path)


def _unused_for_path(rows: list[UnusedVolume], path: str) -> UnusedVolume | None:
    """Compare backing paths using normalized real paths."""
    wanted = _path_key(path)
    return next((item for item in rows if item.path and _path_key(item.path) == wanted), None)


def _path_key(path: str) -> str:
    """Normalize a device or file path without requiring it to exist."""
    return os.path.realpath(path) if path else ""
