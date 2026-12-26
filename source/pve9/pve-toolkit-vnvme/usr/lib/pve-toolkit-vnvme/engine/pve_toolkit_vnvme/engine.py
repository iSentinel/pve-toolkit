"""Storage-neutral virtual NVMe management operations.

The engine can resolve existing PVE volumes but cannot create, delete, resize,
move, or otherwise mutate storage resources. All state changes are limited to a
QEMU VM's custom ``args`` configuration.
"""

from __future__ import annotations

import os
from typing import Any

from . import __version__
from .checks import _args_checks, _check, _check_level, _device_checks, _verify_message
from .client import ProxmoxClient, VirtualNvmeError
from .devices import (
    _drive_for_index,
    _require_attachable,
    _require_index,
    _resolve_index,
    _sorted_namespaces,
    _update_controller,
    _update_namespace,
    _with_attached,
    _without_index,
)
from .qemu_args import DriveSpec, NvmeNamespace, VMArgs
from .qemu_compat import capabilities as qemu_capabilities, validate_options
from .volumes import (
    UnusedVolume,
    _drive_params_for_volume,
    _find_unused_for_path,
    _path_key,
    _require_mutable_vm,
    _require_stopped_unlocked,
    _require_vm,
    _resolve_unused,
    _unused_by_slot,
    _unused_for_path,
    _unused_volumes,
)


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
