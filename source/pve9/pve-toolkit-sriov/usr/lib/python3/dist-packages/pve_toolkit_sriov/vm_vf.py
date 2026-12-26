"""Correlate Mellanox SR-IOV VFs, PHCs, and Proxmox VM assignments."""

from __future__ import annotations

import json
import os
import re
import socket
from pathlib import Path

from .constants import SYSFS_PCI_DEV
from .discovery import find_mellanox_pf_addresses, get_netdevs
from .ptp_caps import ptp_cache
from .system import CommandError, run

_HOSTPCI_RE = re.compile(r"(?:[0-9a-fA-F]{4}:)?[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.[0-7]")
_MAPPING_RE = re.compile(r"(?:^|,)mapping=([^,]+)")
_PVE_NODE_ROOT = Path("/etc/pve/nodes")
_PCI_MAPPING_CFG = Path("/etc/pve/mapping/pci.cfg")
_QEMU_RUN_ROOT = Path("/run/qemu-server")

_GUEST_PHC_SCRIPT = r'''set -u
idx=0
for p in /sys/class/ptp/ptp*; do
  [ -r "$p/clock_name" ] || continue
  name="$(cat "$p/clock_name" 2>/dev/null || true)"
  echo "$name" | grep -qi 'kvm virtual ptp\|vmclock\|virtual machine' && continue
  dev="/dev/$(basename "$p")"
  parent="$(readlink -f "$p/device" 2>/dev/null || true)"
  pci=''; oldifs="$IFS"; IFS='/'; set -- $parent; IFS="$oldifs"
  for part in "$@"; do case "$part" in 0000:??:??.?) pci="$part";; esac; done
  net=''
  for n in /sys/class/net/*; do
    [ -e "$n/device" ] || continue
    [ "$(readlink -f "$n/device" 2>/dev/null)" = "$parent" ] || continue
    net="$(basename "$n")"; break
  done
  printf 'phc_%s=%s|%s|%s|%s\n' "$idx" "$dev" "$name" "$pci" "$net"
  idx=$((idx + 1))
done
printf 'phc_count=%s\n' "$idx"
'''


def build_vf_snapshot(node: str) -> dict:
    """Build one reusable VM/VF ownership and active-VF snapshot."""
    mappings = _resource_mappings(node)
    vms, assignments = _collect_vm_state(node, mappings)
    return {
        "node": node,
        "mappings": mappings,
        "vms": vms,
        "assignments": assignments,
        "adapters": _vf_adapter_inventory(),
    }


def running_vf_owners(pf_pci: str, node: str | None = None) -> list[dict]:
    """Return running VM assignments for VFs currently exposed by one PF."""
    node = node or socket.gethostname().split(".")[0]
    snapshot = build_vf_snapshot(node)
    assignments = snapshot["assignments"]
    owners = []
    for _index, vf_pci in _vf_devices(pf_pci):
        for owner in assignments.get(_normalize_pci(vf_pci), []):
            if owner.get("status") == "running":
                owners.append(dict(owner, vf_pci=vf_pci))
    return owners


def observed_vf_usage(node: str) -> list[dict]:
    """UI observation: strict uncached native owners; no guest command or false Free fallback."""
    from .persisted_restore import owners_snapshot
    assignments = owners_snapshot(node, observation=True)
    return list_vf_usage(node, {"node": node, "assignments": assignments,
        "adapters": _vf_adapter_inventory(), "mappings": {}, "vms": {}})


def list_vf_usage(node: str | None = None, snapshot: dict | None = None) -> list[dict]:
    """Return one row per VF with assignment and PTP capability metadata."""
    node = node or socket.gethostname().split(".")[0]
    if snapshot is None:
        snapshot = _legacy_usage_snapshot(node)
    return build_vf_usage(snapshot)


def _legacy_usage_snapshot(node: str) -> dict:
    """Build direct-call usage data while preserving lightweight test hooks."""
    return {
        "node": node,
        "assignments": _vm_assignments(node),
        "adapters": _vf_adapter_inventory(),
        "mappings": {},
        "vms": {},
    }


def build_vf_usage(snapshot: dict) -> list[dict]:
    """Build detailed usage rows from one already collected ownership snapshot."""
    assignments = snapshot.get("assignments", {})
    adapters = snapshot.get("adapters", [])
    ptp_map = _ptp_capability_map(adapters)
    guest_cache: dict[int, list[dict]] = {}
    rows = []
    for adapter in adapters:
        rows.extend(_pf_rows(adapter, assignments, guest_cache, ptp_map))
    return rows


def _ptp_capability_map(adapters: list[dict]) -> dict[str, dict]:
    """Read independent PF/VF PTP capabilities concurrently."""
    pcis = []
    for adapter in adapters:
        pcis.append(adapter["pf_pci"])
        pcis.extend(item["vf_pci"] for item in adapter.get("vfs", []))
    unique = list(dict.fromkeys(pcis))
    if not unique:
        return {}
    return ptp_cache.get_many(unique)


def _pf_rows(adapter, assignments, guest_cache, ptp_map) -> list[dict]:
    """Build rows for current VFs below one PF."""
    pf = adapter["pf_pci"]
    pf_ptp = ptp_map.get(pf, {})
    return [
        _vf_row(adapter, item, assignments, pf_ptp, guest_cache, ptp_map)
        for item in adapter.get("vfs", [])
    ]


def _vf_row(adapter, item, assignments, pf_ptp, guest_cache, ptp_map):
    """Build one detailed VF row from cached ownership and capability data."""
    pci = item["vf_pci"]
    owners = assignments.get(pci, [])
    owner = owners[0] if owners else {}
    vf_ptp = ptp_map.get(pci, {})
    guest_phcs = []  # Guest inspection requires the separate VM Time Sync/QGA authority flow.
    return _vf_row_data(
        adapter, item, owners, owner, pf_ptp, vf_ptp, guest_phcs
    )


def _vf_row_data(adapter, item, owners, owner, pf_ptp, vf_ptp, guest_phcs):
    """Return the stable JSON representation for one VF usage row."""
    pci = item["vf_pci"]
    return {
        "pf_pci": adapter["pf_pci"], "pf_iface": adapter.get("pf_iface"),
        "vf_index": item["vf_index"], "vf_pci": pci,
        "vf_mac": item.get("vf_mac"), "iommu_group": _iommu_group(pci),
        "driver": _driver_name(pci), "vmid": owner.get("vmid"),
        "vm_name": owner.get("name"), "vm_status": owner.get("status"),
        "hostpci": owner.get("hostpci"), "mapping": owner.get("mapping"),
        "owners": owners, "assignment_count": len(owners),
        "conflict": len(owners) > 1,
        "pf_phc_device": pf_ptp.get("phc_device", ""),
        "pf_phc_clock_name": pf_ptp.get("phc_clock_name", ""),
        "pf_ptp_hw_tx": _capability_flag(pf_ptp, "ptp_hw_tx"),
        "pf_ptp_hw_rx": _capability_flag(pf_ptp, "ptp_hw_rx"),
        "vf_phc_device": vf_ptp.get("phc_device", ""),
        "vf_phc_clock_name": vf_ptp.get("phc_clock_name", ""),
        "vf_ptp_capable": _capability_flag(vf_ptp, "ptp_capable"),
        "vf_ptp_state": vf_ptp.get("capability_state", "unknown"),
        "vf_ptp_note": vf_ptp.get("capability_note", ""),
        "guest_phcs": guest_phcs, "guest_phc_count": None, "guest_phcs_checked": False,
    }


def _capability_flag(data, key):
    if data.get("capability_state") in {"unavailable", "guest-owned"}:
        return None
    value = data.get(key)
    return value if type(value) is bool else None


def _guest_phcs_cached(vmid, status, cache: dict[int, list[dict]]) -> list[dict]:
    """Inspect a running assigned VM once per request."""
    if not vmid or status != "running":
        return []
    key = int(vmid)
    if key not in cache:
        cache[key] = _guest_hardware_phcs(key)
    return cache[key]


def _guest_hardware_phcs(vmid: int) -> list[dict]:
    """Return non-virtual guest PHCs through QEMU Guest Agent."""
    argv = ["qm", "guest", "exec", str(vmid), "--", "/bin/sh", "-c",
            _GUEST_PHC_SCRIPT, "sriov-ptp"]
    try:
        payload = json.loads(run(argv, timeout=12).stdout or "{}")
    except (CommandError, json.JSONDecodeError):
        return []
    if not payload.get("exited") or int(payload.get("exitcode", 0)) != 0:
        return []
    return _parse_guest_phcs(str(payload.get("out-data") or ""))


def _parse_guest_phcs(text: str) -> list[dict]:
    values = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep:
            values[key.strip()] = value.strip()
    rows = []
    for index in range(int(values.get("phc_count", "0") or 0)):
        parts = (values.get(f"phc_{index}", "").split("|") + ["", "", "", ""])[:4]
        rows.append({"device": parts[0], "clock_name": parts[1],
                     "pci": parts[2], "netdev": parts[3]})
    return rows


def _vf_adapter_inventory() -> list[dict]:
    """Return active PF/VF topology and MAC data without MFT probes."""
    rows = []
    for pf in find_mellanox_pf_addresses():
        iface = (get_netdevs(pf) or [None])[0]
        macs = _vf_mac_map(iface)
        vfs = [
            {"vf_index": index, "vf_pci": pci, "vf_mac": macs.get(index)}
            for index, pci in _vf_devices(pf)
        ]
        rows.append({"pf_pci": pf, "pf_iface": iface, "vfs": vfs})
    return rows


def _vf_devices(pf: str) -> list[tuple[int, str]]:
    root = Path(SYSFS_PCI_DEV.format(pci=pf))
    devices = []
    for link in root.glob("virtfn*"):
        try:
            index = int(link.name.removeprefix("virtfn"))
            pci = _normalize_pci(link.resolve().name)
        except (OSError, ValueError):
            continue
        devices.append((index, pci))
    return sorted(devices)


def _vf_mac_map(iface: str | None) -> dict[int, str]:
    if not iface:
        return {}
    try:
        result = run(["ip", "-j", "-d", "link", "show", "dev", iface])
        payload = json.loads(result.stdout or "[]")
    except (CommandError, json.JSONDecodeError):
        return {}
    links = payload if isinstance(payload, list) else []
    return _vf_macs_from_link(links[0]) if links else {}


def _vf_macs_from_link(link: dict) -> dict[int, str]:
    result = {}
    for item in link.get("vfinfo_list") or []:
        try:
            index = int(item["vf"])
        except (KeyError, TypeError, ValueError):
            continue
        mac = str(item.get("address") or item.get("mac") or "").strip().lower()
        if mac:
            result[index] = mac
    return result


def _collect_vm_state(node: str, mappings: dict) -> tuple[dict, dict]:
    """Collect read-only VM/VF ownership directly from pmxcfs."""
    vms = {}
    assignments = {}
    root = _PVE_NODE_ROOT / node / "qemu-server"
    for path in sorted(root.glob("*.conf"), key=lambda item: item.stem.zfill(9)):
        record = _vm_record(node, path)
        if record is None:
            continue
        vms[record["vmid"]] = record
        _add_config_assignments(record, mappings, assignments)
    return vms, assignments


def _vm_record(node: str, path: Path) -> dict | None:
    """Return one VM record from its current pmxcfs configuration."""
    try:
        vmid = int(path.stem)
        config = _parse_vm_config(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return None
    return {"vmid": vmid, "name": config.get("name"),
            "status": _local_vm_status(node, vmid), "config": config}


def _local_vm_status(node: str, vmid: int) -> str:
    """Return lightweight display status; mutations still use Proxmox APIs."""
    if node != socket.gethostname().split(".")[0]:
        return "unknown"
    try:
        pid = int((_QEMU_RUN_ROOT / f"{vmid}.pid").read_text().strip())
        os.kill(pid, 0)
        return "running"
    except FileNotFoundError:
        return "stopped"
    except (OSError, ValueError):
        return "unknown"


def _read_vm_config(node: str, vmid: int) -> dict | None:
    """Read current VM config directly from pmxcfs; fall back at the caller."""
    path = _PVE_NODE_ROOT / node / "qemu-server" / f"{vmid}.conf"
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return _parse_vm_config(text)


def _parse_vm_config(text: str) -> dict:
    """Parse only the current config section before any snapshot sections."""
    config = {}
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("["):
            break
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition(":")
        if sep:
            config[key.strip()] = value.strip()
    return config


def _vm_assignments(node: str) -> dict[str, list[dict]]:
    mappings = _resource_mappings(node)
    _vms, assignments = _collect_vm_state(node, mappings)
    return assignments


def assignment_conflicts(node: str, snapshot: dict | None = None) -> list[dict]:
    """Return PCI functions referenced by more than one local VM."""
    assignments = (
        snapshot.get("assignments", {}) if snapshot is not None
        else _vm_assignments(node)
    )
    conflicts = []
    for pci, owners in sorted(assignments.items()):
        vmids = {int(item.get("vmid")) for item in owners if item.get("vmid")}
        if len(vmids) < 2:
            continue
        conflicts.append({
            "vf_pci": pci,
            "owners": owners,
            "assignment_count": len(owners),
            "message": _assignment_conflict_message(pci, owners),
        })
    return conflicts


def _assignment_conflict_message(pci: str, owners: list[dict]) -> str:
    """Format one cross-VM PCI assignment conflict."""
    labels = []
    for owner in owners:
        vmid = owner.get("vmid")
        name = str(owner.get("name") or "").strip()
        labels.append(f"VM {vmid} ({name})" if name else f"VM {vmid}")
    return f"{pci}: assigned to " + ", ".join(labels)


def _add_vm_assignments(node, vm, mappings, assignments) -> None:
    """Compatibility helper that loads one VM config through pvesh."""
    vmid = vm.get("vmid")
    if vmid is None:
        return
    config = _pvesh_json(["get", f"/nodes/{node}/qemu/{vmid}/config"])
    record = {
        "vmid": vmid,
        "name": vm.get("name") or config.get("name"),
        "status": vm.get("status"),
        "config": config,
    }
    _add_config_assignments(record, mappings, assignments)


def _add_config_assignments(record, mappings, assignments) -> None:
    """Append hostpci ownership from one already loaded VM config."""
    for key, value in record.get("config", {}).items():
        if not re.fullmatch(r"hostpci\d+", str(key)):
            continue
        for pci, mapping in _hostpci_devices(str(value), mappings):
            owner = _owner_record(record, key, mapping)
            _append_owner(assignments, pci, owner)


def _owner_record(record: dict, key: str, mapping: str | None) -> dict:
    """Return one compact VM ownership record."""
    return {
        "vmid": record.get("vmid"),
        "name": record.get("name"),
        "status": record.get("status"),
        "hostpci": key,
        "mapping": mapping,
    }


def _append_owner(assignments: dict, pci: str, owner: dict) -> None:
    owners = assignments.setdefault(pci, [])
    identity = (owner.get("vmid"), owner.get("hostpci"), owner.get("mapping"))
    existing = {
        (item.get("vmid"), item.get("hostpci"), item.get("mapping"))
        for item in owners
    }
    if identity not in existing:
        owners.append(owner)


def _hostpci_devices(
    value: str, mappings: dict[str, list[str]]
) -> list[tuple[str, str | None]]:
    match = _MAPPING_RE.search(value)
    if match:
        name = match.group(1)
        return [(pci, name) for pci in mappings.get(name, [])]
    return [(_normalize_pci(pci), None) for pci in _HOSTPCI_RE.findall(value)]


def _resource_mappings(node: str) -> dict[str, list[str]]:
    """Skip a nested Proxmox API call when no PCI mappings are configured."""
    if not _PCI_MAPPING_CFG.is_file():
        return {}
    try:
        items = _pvesh_json(["get", "/cluster/mapping/pci"])
    except CommandError:
        return {}
    return {item.get("id", ""): _mapping_paths(item, node) for item in items}


def _mapping_paths(item: dict, node: str) -> list[str]:
    paths = []
    for raw in item.get("map") or []:
        values = dict(part.split("=", 1) for part in raw.split(",") if "=" in part)
        if values.get("node") == node and values.get("path"):
            paths.append(_normalize_pci(values["path"]))
    return paths


def _pvesh_json(args: list[str]):
    result = run(["pvesh", *args, "--output-format", "json"])
    return json.loads(result.stdout or "[]")


def _normalize_pci(pci: str) -> str:
    return str(pci).removeprefix("0000:").lower()


def _iommu_group(pci: str) -> str | None:
    link = Path(SYSFS_PCI_DEV.format(pci=pci)) / "iommu_group"
    return link.resolve().name if link.is_symlink() else None


def _driver_name(pci: str) -> str | None:
    link = Path(SYSFS_PCI_DEV.format(pci=pci)) / "driver"
    return link.resolve().name if link.is_symlink() else None
