"""Manage SR-IOV VF assignments through native Proxmox VM hostpci options."""

from __future__ import annotations

import json
import re
from pathlib import Path

from .audit import write_event
from .writer_lock import mutation_lock
from .discovery import find_mellanox_pf_addresses, get_netdevs
from .system import CommandError, run
from .vm_vf import (
    _hostpci_devices,
    _resource_mappings,
    _vf_devices,
    _vf_mac_map,
    _vm_assignments,
    build_vf_snapshot,
)

_LOCK_PATH = Path("/run/lock/pve-toolkit-sriov-vm-vf.lock")
_HOSTPCI_KEY_RE = re.compile(r"^hostpci(\d+)$")
_PCI_RE = re.compile(r"^(?:0000:)?[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.[0-7]$")
_MAX_HOSTPCI_SLOTS = 16


class VmAssignmentError(ValueError):
    """Raised when a requested VM/VF assignment is invalid or unsafe."""


def vm_sriov_state(node: str, vmid: int, snapshot: dict | None = None) -> dict:
    """Return lightweight PF/VF choices and ownership for one VM."""
    vmid = _validate_vmid(vmid)
    if snapshot is None:
        return _legacy_vm_sriov_state(node, vmid)
    vm = _snapshot_vm(snapshot, vmid)
    assignments = snapshot.get("assignments", {})
    adapters = [
        _adapter_state(item, vmid, assignments)
        for item in snapshot.get("adapters", [])
    ]
    conflicts = _vm_conflicts(adapters)
    return {
        "node": node,
        "vmid": vmid,
        "vm_name": vm.get("name") or str(vmid),
        "vm_status": vm.get("status") or "unknown",
        "modifiable": vm.get("status") == "stopped",
        "adapters": adapters,
        "conflict_count": len(conflicts),
        "conflicts": conflicts,
    }



def _legacy_vm_sriov_state(node: str, vmid: int) -> dict:
    """Preserve direct-call behavior while API requests use the shared cache."""
    config = _vm_config(node, vmid)
    status = _vm_status(node, vmid)
    assignments = _vm_assignments(node)
    adapters = [
        _legacy_adapter_state(pf, vmid, assignments)
        for pf in find_mellanox_pf_addresses()
    ]
    conflicts = _vm_conflicts(adapters)
    return {
        "node": node, "vmid": vmid,
        "vm_name": config.get("name") or str(vmid),
        "vm_status": status, "modifiable": status == "stopped",
        "adapters": adapters, "conflict_count": len(conflicts),
        "conflicts": conflicts,
    }


def _legacy_adapter_state(pf: str, vmid: int, assignments: dict) -> dict:
    """Build one direct-call PF row from discovery helpers."""
    iface = (get_netdevs(pf) or [None])[0]
    macs = _vf_mac_map(iface)
    adapter = {
        "pf_pci": pf, "pf_iface": iface,
        "vfs": [
            {"vf_index": index, "vf_pci": pci, "vf_mac": macs.get(index)}
            for index, pci in _vf_devices(pf)
        ],
    }
    return _adapter_state(adapter, vmid, assignments)

def plan_vm_vfs(
    node: str, vmid: int, pf_pci: str, desired: list[str],
    snapshot: dict | None = None,
) -> dict:
    """Build an assignment plan from one reusable VF ownership snapshot."""
    vmid = _validate_vmid(vmid)
    pf_pci = _normalize_pci(pf_pci)
    if snapshot is None:
        return _legacy_plan_vm_vfs(node, vmid, pf_pci, desired)
    vm = _snapshot_vm(snapshot, vmid)
    desired_set = _validated_desired(pf_pci, desired, snapshot)
    assignments = snapshot.get("assignments", {})
    current = _current_pf_assignments(
        vm.get("config", {}), pf_pci, node, snapshot
    )
    _require_available(desired_set, vmid, assignments)
    added = sorted(desired_set - set(current))
    removed = sorted(set(current) - desired_set)
    return _assignment_plan(vm, node, pf_pci, desired_set, current, added, removed)



def _legacy_plan_vm_vfs(node, vmid, pf_pci, desired) -> dict:
    """Build a direct-call plan using the original mock-friendly helpers."""
    desired_set = _validated_desired(pf_pci, desired)
    config = _vm_config(node, vmid)
    status = _vm_status(node, vmid)
    assignments = _vm_assignments(node)
    current = _current_pf_assignments(config, pf_pci, node)
    _require_available(desired_set, vmid, assignments)
    added = sorted(desired_set - set(current))
    removed = sorted(set(current) - desired_set)
    vm = {
        "vmid": vmid, "name": config.get("name"),
        "status": status, "config": config,
    }
    return _assignment_plan(
        vm, node, pf_pci, desired_set, current, added, removed
    )

def apply_vm_vfs(
    node: str, vmid: int, pf_pci: str, desired: list[str], actor: str,
    *, confirmed: dict | None = None, execution_guard=None,
) -> dict:
    """Apply one PF's VF selection after uncached ownership/state checks."""
    with _assignment_lock():
        if execution_guard is not None:
            execution_guard()
        snapshot = build_vf_snapshot(node)
        plan = plan_vm_vfs(node, vmid, pf_pci, desired, snapshot)
        if confirmed is not None and any(
            confirmed.get(key) != plan.get(key)
            for key in ("node", "vmid", "pf_pci", "desired_vfs", "current_vfs", "added", "removed")
        ):
            raise VmAssignmentError("Reviewed SR-IOV plan changed while queued; review it again.")
        _require_stopped(node, vmid)
        if not plan["changed"]:
            return _no_change_result(plan)
        config = _vm_config(node, vmid)
        _ensure_target_unchanged(config, node, plan, snapshot)
        updates, deletes = _config_changes(config, node, plan, snapshot)
        if execution_guard is not None:
            execution_guard()
        _apply_pve_config(node, vmid, updates, deletes, config.get("digest"))
        _invalidate_vf_cache(node)
        _audit_vm_apply(actor, vmid, plan, updates, deletes)
        return dict(plan, ok=True, hostpci_updates=updates, hostpci_deletes=deletes)


def _assignment_plan(vm, node, pf_pci, desired, current, added, removed) -> dict:
    """Return a stable JSON-ready VM assignment plan."""
    return {
        "node": node,
        "vmid": vm["vmid"],
        "vm_name": vm.get("name") or str(vm["vmid"]),
        "vm_status": vm.get("status") or "unknown",
        "pf_pci": pf_pci,
        "desired_vfs": sorted(desired),
        "current_vfs": sorted(current),
        "added": added,
        "removed": removed,
        "changed": bool(added or removed),
        "requires_stopped_vm": True,
    }


def _require_stopped(node: str, vmid: int) -> None:
    """Recheck native VM status immediately before a hostpci mutation."""
    status = _vm_status(node, vmid)
    if status != "stopped":
        raise VmAssignmentError(
            f"VM {vmid} is {status}; stop it before changing SR-IOV VFs."
        )


def _ensure_target_unchanged(config, node, plan, snapshot) -> None:
    """Reject a target VM config changed after the fresh ownership scan."""
    current = _current_pf_assignments(
        config, plan["pf_pci"], node, snapshot
    )
    if sorted(current) != sorted(plan["current_vfs"]):
        raise VmAssignmentError(
            "VM SR-IOV assignments changed; review the selection again."
        )


def _audit_vm_apply(actor, vmid, plan, updates, deletes) -> None:
    """Write one compact persistent audit event for the mutation."""
    write_event(
        "INFO", "vm-vf.applied", "VM SR-IOV VF assignment updated",
        actor=actor, vmid=vmid, pf_pci=plan["pf_pci"],
        added=plan["added"], removed=plan["removed"],
        hostpci_updates=sorted(updates), hostpci_deletes=deletes,
    )


def _invalidate_vf_cache(node: str) -> None:
    """Invalidate shared ownership data after a successful VM mutation."""
    from .vf_cache import vf_cache
    vf_cache.invalidate(node)


def _snapshot_vm(snapshot: dict, vmid: int) -> dict:
    """Return one VM record from a shared snapshot or raise a clear error."""
    vm = snapshot.get("vms", {}).get(vmid)
    if not vm:
        raise VmAssignmentError(f"VM {vmid} was not found on this node.")
    return vm

def _adapter_state(adapter: dict, vmid: int, assignments: dict) -> dict:
    """Return one PF and its active VFs for the VM settings page."""
    pf = adapter["pf_pci"]
    vfs = [
        _vf_choice(
            pf, item["vf_index"], item["vf_pci"], item.get("vf_mac"),
            vmid, assignments,
        )
        for item in adapter.get("vfs", [])
    ]
    conflict_count = sum(bool(item.get("conflict")) for item in vfs)
    iface = adapter.get("pf_iface")
    return {
        "pf_pci": pf,
        "pf_iface": iface,
        "active_vfs": len(vfs),
        "label": f"{iface or 'no interface'} ({pf})",
        "vfs": vfs,
        "conflict_count": conflict_count,
    }

def _vf_choice(pf, index, pci, mac, vmid, assignments) -> dict:
    """Build one selectable/locked VF row."""
    owners = assignments.get(_normalize_pci(pci), [])
    mine = [item for item in owners if int(item.get("vmid") or -1) == vmid]
    others = [item for item in owners if int(item.get("vmid") or -1) != vmid]
    owner_text = ", ".join(_owner_label(item) for item in others)
    conflict = bool(mine and others)
    conflict_reason = ""
    if conflict:
        conflict_reason = f"Conflict: also assigned to {owner_text}"
    return {
        "pf_pci": pf,
        "vf_index": index,
        "vf_pci": _normalize_pci(pci),
        "vf_mac": mac,
        "selected": bool(mine),
        "assigned_to_current": bool(mine),
        "hostpci": mine[0].get("hostpci") if mine else None,
        "locked": bool(others),
        "locked_reason": f"Assigned to {owner_text}" if owner_text else "",
        "other_owners": others,
        "assignment_count": len(owners),
        "conflict": conflict,
        "conflict_reason": conflict_reason,
    }


def _vm_conflicts(adapters: list[dict]) -> list[dict]:
    """Return concise duplicate-assignment conflicts for the current VM."""
    conflicts = []
    for adapter in adapters:
        for vf in adapter.get("vfs", []):
            if not vf.get("conflict"):
                continue
            conflicts.append({
                "pf_pci": adapter.get("pf_pci"),
                "vf_index": vf.get("vf_index"),
                "vf_pci": vf.get("vf_pci"),
                "other_owners": vf.get("other_owners", []),
                "message": vf.get("conflict_reason") or "VF assignment conflict",
            })
    return conflicts


def _owner_label(owner: dict) -> str:
    """Return a concise VM owner label without exposing config internals."""
    vmid = owner.get("vmid")
    name = str(owner.get("name") or "").strip()
    return f"VM {vmid} ({name})" if name else f"VM {vmid}"


def _validated_desired(
    pf_pci: str, desired: list[str], snapshot: dict | None = None
) -> set[str]:
    """Validate that every requested PCI address is a current VF of the PF."""
    if not isinstance(desired, list) or len(desired) > _MAX_HOSTPCI_SLOTS:
        raise VmAssignmentError("vf_pcis must be an array with at most 16 VFs.")
    available = _snapshot_vf_set(snapshot, pf_pci)
    if available is None:
        available = {_normalize_pci(pci) for _idx, pci in _vf_devices(pf_pci)}
    values = {_normalize_pci(item) for item in desired}
    unknown = sorted(values - available)
    if unknown:
        raise VmAssignmentError(
            "Requested devices are not active VFs of the selected PF: "
            + ", ".join(unknown)
        )
    return values


def _snapshot_vf_set(snapshot: dict | None, pf_pci: str) -> set[str] | None:
    """Return active VF addresses for one PF from a shared snapshot."""
    if snapshot is None:
        return None
    for adapter in snapshot.get("adapters", []):
        if _normalize_pci(adapter.get("pf_pci")) != pf_pci:
            continue
        return {_normalize_pci(item["vf_pci"]) for item in adapter.get("vfs", [])}
    return set()

def _require_available(desired: set[str], vmid: int, assignments: dict) -> None:
    """Reject VFs currently owned by another VM."""
    blocked = []
    for pci in sorted(desired):
        others = [
            item for item in assignments.get(pci, [])
            if int(item.get("vmid") or -1) != vmid
        ]
        if others:
            blocked.append(f"{pci} ({', '.join(_owner_label(x) for x in others)})")
    if blocked:
        raise VmAssignmentError(
            "The following VFs are already assigned to another VM: "
            + "; ".join(blocked)
        )


def _current_pf_assignments(
    config: dict, pf_pci: str, node: str, snapshot: dict | None = None
) -> dict[str, str]:
    """Map this VM's VFs under one PF to their hostpci slots."""
    mappings = snapshot.get("mappings", {}) if snapshot else _resource_mappings(node)
    pf_vfs = _snapshot_vf_set(snapshot, pf_pci)
    if pf_vfs is None:
        pf_vfs = {_normalize_pci(pci) for _idx, pci in _vf_devices(pf_pci)}
    result = {}
    for key, value in config.items():
        if not _HOSTPCI_KEY_RE.fullmatch(str(key)):
            continue
        devices = [pci for pci, _mapping in _hostpci_devices(str(value), mappings)]
        _append_pf_devices(result, key, devices, pf_vfs)
    return result


def _append_pf_devices(result, key, devices, pf_vfs) -> None:
    """Append matching devices while rejecting complex hostpci values."""
    for pci in devices:
        if pci not in pf_vfs:
            continue
        if len(devices) != 1:
            raise VmAssignmentError(
                f"{key} contains multiple PCI devices; edit it in Proxmox Hardware."
            )
        result[pci] = str(key)

def _config_changes(
    config: dict, node: str, plan: dict, snapshot: dict | None = None
) -> tuple[dict, list[str]]:
    """Allocate hostpci slots while preserving unrelated passthrough devices."""
    current = _current_pf_assignments(
        config, plan["pf_pci"], node, snapshot
    )
    removed_slots = [current[pci] for pci in plan["removed"]]
    free_slots = _free_hostpci_slots(config)
    reusable = sorted(removed_slots, key=_slot_index) + free_slots
    if len(reusable) < len(plan["added"]):
        raise VmAssignmentError(
            "No free Proxmox hostpci slots are available for the selected VFs."
        )
    updates = {}
    used_removed = set()
    for pci, slot in zip(plan["added"], reusable, strict=False):
        updates[slot] = _hostpci_value(config, pci)
        if slot in removed_slots:
            used_removed.add(slot)
    deletes = sorted(set(removed_slots) - used_removed, key=_slot_index)
    return updates, deletes


def _free_hostpci_slots(config: dict) -> list[str]:
    """Return free hostpci slots in deterministic order."""
    occupied = {
        str(key) for key in config
        if _HOSTPCI_KEY_RE.fullmatch(str(key))
    }
    return [
        f"hostpci{index}" for index in range(_MAX_HOSTPCI_SLOTS)
        if f"hostpci{index}" not in occupied
    ]


def _hostpci_value(config: dict, pci: str) -> str:
    """Use PCIe mode for q35 guests and legacy PCI mode otherwise."""
    machine = str(config.get("machine") or "").lower()
    suffix = ",pcie=1" if "q35" in machine else ""
    return f"0000:{pci}{suffix}"


def _apply_pve_config(
    node: str, vmid: int, updates: dict, deletes: list[str],
    digest: str | None = None,
) -> None:
    """Apply hostpci changes through PVE, binding to the read config digest."""
    argv = ["pvesh", "set", f"/nodes/{node}/qemu/{vmid}/config"]
    if digest:
        argv.extend(["--digest", str(digest)])
    for slot in sorted(updates, key=_slot_index):
        argv.extend([f"--{slot}", updates[slot]])
    if deletes:
        argv.extend(["--delete", ",".join(deletes)])
    try:
        run(argv, timeout=30)
    except CommandError as exc:
        raise VmAssignmentError(
            f"Proxmox rejected the VM SR-IOV update: {exc}"
        ) from exc


def _vm_config(node: str, vmid: int) -> dict:
    """Read one VM config through the native local Proxmox API CLI."""
    data = _pvesh_json(["get", f"/nodes/{node}/qemu/{vmid}/config"])
    if not isinstance(data, dict):
        raise VmAssignmentError(f"VM {vmid} configuration is unavailable.")
    return data


def _vm_status(node: str, vmid: int) -> str:
    """Return the current VM status immediately before a mutation."""
    data = _pvesh_json(["get", f"/nodes/{node}/qemu/{vmid}/status/current"])
    return str(data.get("status") or "unknown") if isinstance(data, dict) else "unknown"


def _pvesh_json(args: list[str]):
    """Run one local pvesh JSON request."""
    try:
        result = run(["pvesh", *args, "--output-format", "json"])
        return json.loads(result.stdout or "{}")
    except (CommandError, json.JSONDecodeError) as exc:
        raise VmAssignmentError(f"Proxmox API request failed: {exc}") from exc


def _no_change_result(plan: dict) -> dict:
    """Return explicit idempotent success for an already matching selection."""
    return dict(plan, ok=True, changed=False, hostpci_updates={}, hostpci_deletes=[])


def _validate_vmid(vmid: int) -> int:
    """Validate a Proxmox VM identifier."""
    try:
        value = int(vmid)
    except (TypeError, ValueError) as exc:
        raise VmAssignmentError("Invalid VMID.") from exc
    if value < 1 or value > 999_999_999:
        raise VmAssignmentError("Invalid VMID.")
    return value


def _normalize_pci(pci: str) -> str:
    """Validate and normalize one PCI BDF without domain prefix."""
    value = str(pci or "").strip().lower()
    if not _PCI_RE.fullmatch(value):
        raise VmAssignmentError(f"Invalid PCI address '{pci}'.")
    return value.removeprefix("0000:")


def _slot_index(slot: str) -> int:
    """Return numeric hostpci slot index."""
    match = _HOSTPCI_KEY_RE.fullmatch(str(slot))
    return int(match.group(1)) if match else _MAX_HOSTPCI_SLOTS + 1


def _assignment_lock():
    """Same cooperating-writer lock used by restore, runtime, config and CLI."""
    return mutation_lock(_LOCK_PATH)
