"""Storage-neutral virtual NVMe management operations.

The engine can resolve existing PVE volumes but cannot create, delete, resize,
move, or otherwise mutate storage resources. All state changes are limited to a
QEMU VM's custom ``args`` configuration.
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from typing import Any

from . import __version__
from .client import ProxmoxClient, VirtualNvmeError
from .qemu_args import DriveParams, DriveSpec, NvmeController, NvmeNamespace, VMArgs
from .qemu_compat import capabilities as qemu_capabilities, validate_options


@dataclass(frozen=True)
class UnusedVolume:
    """One existing ``unusedN`` volume owned by the VM."""

    slot: str
    volid: str
    path: str = ""


CONTROLLER_PARAMS = {"max_ioqpairs", "msix_qsize", "mdts"}
NAMESPACE_PARAMS = {"ms", "mset", "pi", "pil", "pif"}


def candidates(client: ProxmoxClient, vmid: str) -> dict[str, Any]:
    """Return unused volumes that can be attached as virtual NVMe."""
    config = _require_vm(client, vmid)
    vm = VMArgs.parse(config.get("args", ""))
    attached = {_path_key(drive.file) for drive in vm.drives}
    rows = []
    for item in _unused_volumes(config):
        rows.append(_candidate_row(client, item, attached))
    return _result("ok", "candidates", vmid, data=rows)


def layout(client: ProxmoxClient, vmid: str) -> dict[str, Any]:
    """Return read-only layout using pmxcfs before spawning Proxmox commands."""
    config = client.qm_config_fast(vmid)
    status = client.qm_status_fast(vmid)
    vm = VMArgs.parse(config.get("args", ""))
    namespaces = _sorted_namespaces(vm)
    unused = _resolve_unused(client, config) if namespaces else []
    rows = [_layout_row(vm, ns, unused) for ns in namespaces]
    warnings = _compatibility_warnings(bool(rows))
    data = {"status": status, "devices": rows, "warnings": warnings}
    return _result("ok", "layout", vmid, data=data)


def preflight(client: ProxmoxClient, vmid: str) -> dict[str, Any]:
    """Validate VM state before a mutating virtual NVMe operation."""
    config = _require_vm(client, vmid)
    checks = [_check("vm", True, f"VM {vmid} exists")]
    state = client.qm_status(vmid)
    checks.append(_check("stopped", state == "stopped", f"VM state: {state}"))
    locked = bool(config.get("lock"))
    checks.append(_check("pve-lock", not locked, config.get("lock", "No PVE lock")))
    checks.extend(_args_checks(VMArgs.parse(config.get("args", ""))))
    caps = qemu_capabilities()
    checks.append(_check(
        "qemu-nvme", bool(caps.get("available")),
        f"QEMU {caps.get('version') or 'unavailable'}; NVMe probes "
        + ("qualified" if caps.get("available") else "unqualified"),
    ))
    ok = all(item["status"] != "error" for item in checks)
    return _result("ok" if ok else "error", "preflight", vmid, data=checks)


def verify(client: ProxmoxClient, vmid: str) -> dict[str, Any]:
    """Run non-destructive consistency checks for virtual NVMe devices."""
    config = _require_vm(client, vmid)
    vm = VMArgs.parse(config.get("args", ""))
    unused = _resolve_unused(client, config)
    state = client.qm_status(vmid)
    checks = _args_checks(vm)
    checks.extend(_device_checks(vm, unused, state))
    if vm.namespaces:
        checks.append(_check("pve-backup", False, _backup_warning(), "warning"))
    level = _check_level(checks)
    message = _verify_message(level, checks)
    return _result(level, "verify", vmid, message=message, data=checks)


def attach_existing(
    client: ProxmoxClient,
    vmid: str,
    slot: str,
    options: dict[str, str],
) -> dict[str, Any]:
    """Attach an existing ``unusedN`` volume as a QEMU NVMe device."""
    unsupported = validate_options(options)
    if unsupported:
        raise VirtualNvmeError(
            "QEMU on this node does not support requested NVMe properties: "
            + ", ".join(unsupported)
        )
    config = _require_mutable_vm(client, vmid)
    old_args = config.get("args", "")
    original = VMArgs.parse(old_args)
    unused = _unused_by_slot(config, slot)
    path = client.pvesm_path(unused.volid)
    _require_attachable(original, path, slot)
    index = _resolve_index(original, options.get("index", ""))
    updated = _with_attached(original, vmid, index, path, unused.volid, options)
    return _finish_change(client, vmid, "attach", old_args, original, updated, {
        "index": index, "slot": slot, "volid": unused.volid, "path": path,
    })


def detach(client: ProxmoxClient, vmid: str, index: int) -> dict[str, Any]:
    """Detach a virtual NVMe device while preserving its PVE unused volume."""
    config = _require_mutable_vm(client, vmid)
    old_args = config.get("args", "")
    original = VMArgs.parse(old_args)
    drive = _drive_for_index(original, index)
    if not drive:
        raise VirtualNvmeError(f"NVMe index {index} does not exist on VM {vmid}")
    unused = _find_unused_for_path(client, config, drive.file)
    if not unused and os.path.exists(drive.file):
        raise VirtualNvmeError(
            "Detach refused: backing path exists but is not represented by an unusedN "
            "volume; register/recover the PVE volume before detaching"
        )
    updated = _without_index(original, index)
    data = {
        "index": index,
        "slot": unused.slot if unused else "",
        "volid": unused.volid if unused else "",
        "volume_preserved": bool(unused),
        "orphan_removed": not bool(unused),
    }
    message = (
        "Orphan Virtual NVMe configuration removed"
        if not unused else "Virtual NVMe detached; backing volume preserved"
    )
    result = _finish_change(client, vmid, "detach", old_args, original, updated, data)
    result["message"] = message
    return result


def set_params(
    client: ProxmoxClient,
    vmid: str,
    index: int,
    options: dict[str, str],
) -> dict[str, Any]:
    """Update whitelisted NVMe controller and namespace parameters."""
    unsupported = validate_options(options)
    if unsupported:
        raise VirtualNvmeError(
            "QEMU on this node does not support requested NVMe properties: "
            + ", ".join(unsupported)
        )
    config = _require_mutable_vm(client, vmid)
    old_args = config.get("args", "")
    original = VMArgs.parse(old_args)
    updated = VMArgs.parse(old_args)
    _require_index(updated, index)
    _update_controller(updated, index, options)
    _update_namespace(updated, index, options)
    return _finish_change(
        client, vmid, "set-params", old_args, original, updated, {"index": index}
    )


def _validate_remap_mapping(
    index: int,
    slot: str,
    seen_indices: set[int],
    seen_slots: set[str],
) -> None:
    """Reject duplicate indices or unused slots in one remap request."""
    if index in seen_indices:
        raise VirtualNvmeError(f"Duplicate NVMe index in remap: {index}")
    if slot in seen_slots:
        raise VirtualNvmeError(f"Duplicate unused slot in remap: {slot}")
    seen_indices.add(index)
    seen_slots.add(slot)


def _remap_one_slot(
    client: ProxmoxClient,
    config: dict[str, str],
    updated: VMArgs,
    index: int,
    slot: str,
) -> tuple[VMArgs, dict[str, Any]]:
    """Resolve one unused volume and update its matching custom QEMU drive."""
    _require_index(updated, index)
    unused = _unused_by_slot(config, slot)
    path = client.pvesm_path(unused.volid)
    if not path or not os.path.exists(path):
        raise VirtualNvmeError(
            f"Backing path for {slot} is inactive or missing after migration: {path}"
        )
    params = _drive_params_for_volume(client, unused.volid, path)
    updated = updated.replace_drive_path(f"nvm{index}", path, params)
    storage = unused.volid.split(":", 1)[0]
    row = {
        "index": index,
        "slot": slot,
        "volid": unused.volid,
        "path": path,
        "storage": storage,
        "storage_type": client.pvesm_type(storage),
        "format": params.format,
        "cache": params.cache,
        "aio": params.aio,
    }
    return updated, row


def remap_slots(
    client: ProxmoxClient,
    vmid: str,
    mappings: list[tuple[int, str]],
) -> dict[str, Any]:
    """Relink NVMe drive paths to current PVE ``unusedN`` volumes."""
    config = _require_mutable_vm(client, vmid)
    if not mappings:
        raise VirtualNvmeError("At least one NVMe index-to-unusedN mapping is required")
    old_args = config.get("args", "")
    original = VMArgs.parse(old_args)
    updated = VMArgs.parse(old_args)
    rows: list[dict[str, Any]] = []
    seen_indices: set[int] = set()
    seen_slots: set[str] = set()
    for index, slot in mappings:
        _validate_remap_mapping(index, slot, seen_indices, seen_slots)
        updated, row = _remap_one_slot(client, config, updated, index, slot)
        rows.append(row)
    return _finish_change(
        client, vmid, "remap", old_args, original, updated, {"devices": rows}
    )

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


def repair(client: ProxmoxClient, vmid: str, apply: bool) -> dict[str, Any]:
    """Normalize legacy NVMe args without changing backing storage."""
    config = _require_vm(client, vmid)
    if apply:
        _require_stopped_unlocked(client, vmid, config)
    old_args = config.get("args", "")
    original = VMArgs.parse(old_args)
    updated = original.strip_legacy_lbads().normalize_drives()
    changes = updated.diff(original)
    for ns in original.namespaces:
        if ns.needs_eui64_numeric_repair:
            changes.append({
                "type": "normalize_eui64",
                "drive": ns.drive,
                "before": ns.eui64_raw,
                "after": ns.render().split("eui64=", 1)[1].split(",", 1)[0],
            })
    if not changes:
        return _result("ok", "repair", vmid, "No repairable issues found", data=[])
    if apply:
        backup = client.set_args_guarded(vmid, old_args, updated.render())
        return _result("ok", "repair", vmid, "Repair applied", changes, backup)
    return _result("preview", "repair", vmid, "Repair preview", changes)


def _candidate_row(
    client: ProxmoxClient,
    item: UnusedVolume,
    attached: set[str],
) -> dict[str, Any]:
    """Resolve one candidate without failing the whole list."""
    try:
        path = client.pvesm_path(item.volid)
        available = _path_key(path) not in attached
        return {**item.__dict__, "path": path, "available": available, "error": ""}
    except VirtualNvmeError as exc:
        return {**item.__dict__, "available": False, "error": str(exc)}


def _layout_recovery(
    drive: DriveSpec | None,
    linked: bool,
    path_exists: bool,
) -> str:
    """Return the safe recovery action for one layout row."""
    if drive and not linked and not path_exists:
        return "remove-orphan"
    if drive and not linked and path_exists:
        return "recover-link"
    if drive and linked and not path_exists:
        return "activate"
    return ""


def _layout_row(
    vm: VMArgs,
    ns: NvmeNamespace,
    unused: list[UnusedVolume],
) -> dict[str, Any]:
    """Build one row for the VM tab."""
    drive = next((item for item in vm.drives if item.id == ns.drive), None)
    ctrl = next((item for item in vm.controllers if item.id == ns.bus), None)
    link = _unused_for_path(unused, drive.file if drive else "")
    path_exists = bool(drive and os.path.exists(drive.file))
    linked = bool(link)
    state = "ok" if drive and ctrl and linked and path_exists else "warning"
    recovery = _layout_recovery(drive, linked, path_exists)
    return {
        "index": ns.nvme_index,
        "controller": ns.bus,
        "drive": ns.drive,
        "nsid": ns.nsid,
        "serial": ctrl.serial if ctrl else "",
        "uuid": ns.uuid,
        "nguid": ns.nguid,
        "eui64": ns.eui64,
        "logical_block_size": ns.effective_block_size,
        "physical_block_size": ns.physical_block_size or ns.effective_block_size,
        "format": drive.params.format if drive else "",
        "path": drive.file if drive else "",
        "slot": link.slot if link else "",
        "volid": link.volid if link else "",
        "state": state,
        "linked": linked,
        "path_exists": path_exists,
        "recovery": recovery,
        "legacy_lbads": ns.has_legacy_lbads,
        "controller_params": ctrl.extra if ctrl else {},
        "namespace_params": ns.extra,
        "use_intel_id": ctrl.use_intel_id if ctrl else False,
        "ocp": ctrl.ocp if ctrl else False,
    }


def _with_attached(
    vm: VMArgs,
    vmid: str,
    index: int,
    path: str,
    volid: str,
    options: dict[str, str],
) -> VMArgs:
    """Return a parsed clone with one additional NVMe group."""
    updated = VMArgs.parse(vm.render())
    drive = _new_drive(index, path, options)
    ctrl = _new_controller(vmid, index, volid, options)
    ns = _new_namespace(index, vmid, volid, options)
    updated.drives.append(drive)
    updated.controllers.append(ctrl)
    updated.namespaces.append(ns)
    return updated


def _validate_drive_options(options: dict[str, str]) -> None:
    """Reject QEMU list delimiters at the engine boundary, including updates."""
    enums = {"cache": {"none", "writeback", "writethrough", "directsync", "unsafe"},
             "aio": {"threads", "native", "io_uring"},
             "format": {"raw", "qcow2", "vmdk"}}
    for name, values in enums.items():
        if name in options and options[name] not in values:
            raise VirtualNvmeError(f"Invalid {name} option")
    if "serial" in options and not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", str(options["serial"])):
        raise VirtualNvmeError("Serial must contain 1-64 ASCII letters, digits, dots, hyphens or underscores")


def _new_drive(index: int, path: str, options: dict[str, str]) -> DriveSpec:
    """Build the QEMU drive wrapper for an existing volume path."""
    _validate_drive_options(options)
    params = DriveParams.for_file(path)
    if options.get("format"):
        params.format = options["format"]
    if options.get("cache"):
        params.cache = options["cache"]
    if options.get("aio"):
        params.aio = options["aio"]
    return DriveSpec(id=f"nvm{index}", file=path, params=params)


def _new_controller(
    vmid: str,
    index: int,
    volid: str,
    options: dict[str, str],
) -> NvmeController:
    """Build a controller from whitelisted fields only."""
    _validate_drive_options(options)
    serial = options.get("serial") or f"VNVME-{vmid}-{index}"
    ctrl = NvmeController(
        id=f"nvme{index}",
        serial=serial,
        use_intel_id=_is_true(options.get("use_intel_id")),
        ocp=_is_true(options.get("ocp")),
    )
    ctrl.extra.update(_controller_extras(options))
    return ctrl


def _new_namespace(
    index: int,
    vmid: str,
    volid: str,
    options: dict[str, str],
) -> NvmeNamespace:
    """Build one namespace and deterministic EUI64."""
    block = options.get("logical_block_size") or "4096"
    ns = NvmeNamespace(
        drive=f"nvm{index}",
        bus=f"nvme{index}",
        nsid=options.get("nsid") or "1",
        eui64=options.get("eui64") or _eui64(vmid, index, volid),
        logical_block_size=block,
        physical_block_size=(
            _block_size(options["physical_block_size"])
            if options.get("physical_block_size") else block
        ),
    )
    ns.extra.update(_namespace_extras(options))
    return ns


def _update_controller(vm: VMArgs, index: int, options: dict[str, str]) -> None:
    """Update allowed controller fields in place."""
    ctrl = next(item for item in vm.controllers if _suffix(item.id) == index)
    if "serial" in options and options["serial"]:
        ctrl.serial = options["serial"]
    if "use_intel_id" in options:
        ctrl.use_intel_id = _is_true(options["use_intel_id"])
    if "ocp" in options:
        ctrl.ocp = _is_true(options["ocp"])
    for key, value in _controller_extras(options).items():
        ctrl.extra[key] = value


def _update_namespace(vm: VMArgs, index: int, options: dict[str, str]) -> None:
    """Update allowed namespace fields in place."""
    ns = next(item for item in vm.namespaces if item.nvme_index == index)
    if options.get("nsid"):
        ns.nsid = _positive(options["nsid"], "nsid")
    if options.get("logical_block_size"):
        block = _block_size(options["logical_block_size"])
        ns.logical_block_size = block
        ns.physical_block_size = (
            _block_size(options["physical_block_size"])
            if options.get("physical_block_size") else block
        )
        ns.lbads_legacy = ""
    if options.get("eui64"):
        ns.eui64 = options["eui64"]
    for key, value in _namespace_extras(options).items():
        ns.extra[key] = value


def _finish_change(
    client: ProxmoxClient,
    vmid: str,
    action: str,
    old_args: str,
    original: VMArgs,
    updated: VMArgs,
    data: dict[str, Any],
) -> dict[str, Any]:
    """Return a preview or commit one guarded args update."""
    if updated.render() == original.render():
        return _result("ok", action, vmid, "No changes required", data=data)
    changes = updated.diff(original)
    if not changes:
        changes = [{"type": "args_change", "before": original.render(), "after": updated.render()}]
    if client.dry_run:
        data = {**data, "rendered_args": updated.render()}
        return _result("preview", action, vmid, "Preview only", changes, data=data)
    backup = client.set_args_guarded(vmid, old_args, updated.render())
    return _result("ok", action, vmid, "Virtual NVMe configuration updated", changes, backup, data)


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


def _require_attachable(vm: VMArgs, path: str, slot: str) -> None:
    """Reject duplicate or missing backing paths."""
    if not path:
        raise VirtualNvmeError(f"{slot} did not resolve to a backing path")
    if not os.path.exists(path):
        raise VirtualNvmeError(f"Backing path does not exist: {path}")
    wanted = _path_key(path)
    if any(_path_key(item.file) == wanted for item in vm.drives):
        raise VirtualNvmeError(f"{slot} is already attached as virtual NVMe")


def _resolve_index(vm: VMArgs, requested: str) -> int:
    """Use an explicit free index or allocate the next free one."""
    used = {_suffix(item.id) for item in vm.controllers}
    used.update(ns.nvme_index for ns in vm.namespaces if ns.nvme_index is not None)
    if requested:
        value = _nonnegative(requested, "index")
        if value in used:
            raise VirtualNvmeError(f"NVMe index {value} is already in use")
        return value
    index = 0
    while index in used:
        index += 1
    return index


def _require_index(vm: VMArgs, index: int) -> None:
    """Require a complete controller/namespace pair for one index."""
    has_ctrl = any(_suffix(item.id) == index for item in vm.controllers)
    has_ns = any(item.nvme_index == index for item in vm.namespaces)
    if not (has_ctrl and has_ns):
        raise VirtualNvmeError(f"NVMe index {index} is incomplete or does not exist")


def _drive_for_index(vm: VMArgs, index: int) -> DriveSpec | None:
    """Return a managed drive by numeric NVMe index."""
    return next((item for item in vm.drives if item.nvme_index == index), None)


def _without_index(vm: VMArgs, index: int) -> VMArgs:
    """Remove one NVMe drive/controller/namespace group only."""
    updated = VMArgs.parse(vm.render())
    updated.drives = [item for item in updated.drives if item.nvme_index != index]
    updated.controllers = [item for item in updated.controllers if _suffix(item.id) != index]
    updated.namespaces = [item for item in updated.namespaces if item.nvme_index != index]
    return updated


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


def _sorted_namespaces(vm: VMArgs) -> list[NvmeNamespace]:
    """Sort namespaces by their numeric toolkit index."""
    return sorted(vm.namespaces, key=lambda item: item.nvme_index or 0)


def _suffix(value: str) -> int:
    """Return a numeric suffix or -1."""
    match = re.search(r"(\d+)$", value)
    return int(match.group(1)) if match else -1


def _selected(options: dict[str, str], allowed: set[str]) -> dict[str, str]:
    """Return non-empty values from a whitelist."""
    return {key: options[key] for key in allowed if options.get(key) not in (None, "")}


def _controller_extras(options: dict[str, str]) -> dict[str, str]:
    """Validate controller values exposed by the plugin."""
    limits = {
        "max_ioqpairs": (1, 4294967295),
        "msix_qsize": (1, 65535),
        "mdts": (0, 255),
    }
    return _bounded_options(options, limits)


def _namespace_extras(options: dict[str, str]) -> dict[str, str]:
    """Validate metadata/protection fields supported without nvme-subsys."""
    limits = {"ms": (0, 65535), "mset": (0, 1), "pi": (0, 3), "pil": (0, 1)}
    result = _bounded_options(options, limits)
    if options.get("pif") not in (None, ""):
        value = int(options["pif"])
        if value not in {0, 2}:
            raise VirtualNvmeError("pif must be 0 or 2")
        result["pif"] = str(value)
    return result


def _bounded_options(
    options: dict[str, str],
    limits: dict[str, tuple[int, int]],
) -> dict[str, str]:
    """Validate integer options against inclusive bounds."""
    result = {}
    for key, (minimum, maximum) in limits.items():
        if options.get(key) in (None, ""):
            continue
        try:
            value = int(options[key])
        except (TypeError, ValueError) as exc:
            raise VirtualNvmeError(f"{key} must be an integer") from exc
        if not minimum <= value <= maximum:
            raise VirtualNvmeError(f"{key} must be between {minimum} and {maximum}")
        result[key] = str(value)
    return result


def _positive(value: str, name: str) -> str:
    """Validate a positive integer represented as text."""
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise VirtualNvmeError(f"{name} must be a positive integer") from exc
    if parsed <= 0:
        raise VirtualNvmeError(f"{name} must be a positive integer")
    return str(parsed)


def _nonnegative(value: str, name: str) -> int:
    """Validate an integer that may be zero."""
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise VirtualNvmeError(f"{name} must be a non-negative integer") from exc
    if parsed < 0:
        raise VirtualNvmeError(f"{name} must be a non-negative integer")
    return parsed


def _block_size(value: str) -> str:
    """Restrict exposed logical block sizes to tested values."""
    if str(value) not in {"512", "4096"}:
        raise VirtualNvmeError("logical_block_size must be 512 or 4096")
    return str(value)


def _is_true(value: str | None) -> bool:
    """Parse a form/API boolean value."""
    return str(value).lower() in {"1", "true", "yes", "on"}


def _eui64(vmid: str, index: int, volid: str) -> str:
    """Create a stable locally generated 64-bit identifier."""
    data = f"pve-virtual-nvme:{vmid}:{index}:{volid}".encode()
    raw = bytearray(hashlib.sha256(data).digest()[:8])
    raw[0] = (raw[0] | 0x02) & 0xFE
    return raw.hex()


def _compatibility_warnings(has_devices: bool) -> list[str]:
    """Expose important Proxmox integration limits in the UI/API."""
    if not has_devices:
        return []
    return [_backup_warning(), "VM must be stopped for all Virtual NVMe mutations.", "Standard PVE snapshots/clones/migration do not manage custom NVMe backing paths; use the Virtual NVMe offline workflow and verify paths before start."]


def _backup_warning() -> str:
    """Explain why standard vzdump does not include these volumes."""
    return (
        "Virtual NVMe backing volumes remain unusedN entries; standard PVE vzdump "
        "does not include unused volumes in VM backups."
    )


def _result(
    status: str,
    action: str,
    vmid: str,
    message: str = "",
    changes: list[dict[str, Any]] | None = None,
    backup: str = "",
    data: Any = None,
) -> dict[str, Any]:
    """Return the stable JSON contract consumed by PVE API and UI."""
    return {
        "status": status,
        "action": action,
        "vmid": str(vmid),
        "message": message,
        "changes": changes or [],
        "backup": backup,
        "data": data if data is not None else {},
        "engine_version": __version__,
        "storage_mutation": False,
    }
