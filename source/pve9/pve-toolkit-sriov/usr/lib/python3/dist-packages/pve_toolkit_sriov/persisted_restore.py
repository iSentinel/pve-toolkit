"""Uncached reviewed PF restoration; no guest exec, firmware or saved-state writes."""
import json
import re
from dataclasses import asdict
from pathlib import Path

from . import runtime, vm_vf, runtime_recovery as recovery
from .state import list_configs
from .system import run
from .vm_assignment import _assignment_lock
from .native_fence import native_vm_fence as _native_fence, FenceError


class RestoreDrift(RuntimeError):
    """Stop the batch when reviewed authority or targets can no longer be proved."""


def _pci(value):
    value = str(value).lower().removeprefix("0000:")
    if not re.fullmatch(r"[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]", value):
        raise RestoreDrift("Invalid persisted/topology PCI address")
    return value


def _query(node, route):
    argv = ["pvesh", "get", route, "--output-format", "json"]
    if route.endswith("/config"):
        argv.extend(["--current", "1"])
    data = json.loads(run(argv, timeout=20).stdout)
    return data


def _vm_ids(node):
    rows = _query(node, f"/nodes/{node}/qemu")
    if not isinstance(rows, list):
        raise RestoreDrift("VM inventory is unknown")
    ids = [r.get("vmid") for r in rows if isinstance(r, dict)]
    if len(ids) != len(rows) or any(type(v) is not int or v < 1 for v in ids) or len(set(ids)) != len(ids):
        raise RestoreDrift("VM inventory is invalid")
    return sorted(ids)


def _mapping_paths(node):
    if not vm_vf._PCI_MAPPING_CFG.exists():
        return {}
    rows = _query(node, "/cluster/mapping/pci")
    if not isinstance(rows, list):
        raise RestoreDrift("PCI mappings are unknown")
    result = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not isinstance(row.get("map"), list):
            raise RestoreDrift("PCI mapping is invalid")
        result[row["id"]] = vm_vf._mapping_paths(row, node)
    return result


def _devices(value, mappings):
    """Return the PCI addresses named by one hostpci value."""
    parts = str(value).split(",")
    mapping = next((p[8:] for p in parts if p.startswith("mapping=")), None)
    if mapping is not None:
        if not mappings.get(mapping):
            raise RestoreDrift(
                f"PCI mapping {mapping} has no device on this node, but a VM uses it. "
                "The owners of the VFs are unknown until the mapping or the VM is corrected.")
        return [_pci(p) for p in mappings[mapping]]
    head = parts[0].removeprefix("host=")
    devices = []
    for item in head.split(";"):
        item = item.lower().removeprefix("0000:")
        if re.fullmatch(r"[0-9a-f]{2}:[0-9a-f]{2}", item):
            devices.extend(item + "." + str(i) for i in range(8))
        else:
            devices.append(_pci(item))
    return devices


class OwnerSnapshot(dict):
    def __init__(self, vmids):
        super().__init__()
        self.vmids = vmids


def native_snapshot(node):
    helper = "/usr/lib/pve-toolkit-sriov/pve-integration/native-vm-snapshot.pl"
    text = run(["perl", helper, "--node", node], timeout=20).stdout
    if len(text.encode()) > 8 * 1024 * 1024:
        raise RestoreDrift("Native VM snapshot exceeds size limit")
    data = json.loads(text)
    if not isinstance(data, dict) or type(data.get("schema")) is not int or data.get("schema") != 1 or data.get("node") != node or data.get("read_only") is not True or data.get("current_config") is not True:
        raise RestoreDrift("Native VM snapshot scope is unknown")
    ids = data.get("vmids")
    rows = data.get("rows")
    if not isinstance(ids, list) or not isinstance(rows, list) or len(ids) > 2000 or len(rows) != len(ids) or any(type(v) is not int or not 1 <= v <= 999999999 for v in ids) or ids != sorted(set(ids)):
        raise RestoreDrift("Native VM snapshot identities are invalid")
    for vmid, row in zip(ids, rows, strict=True):
        if not isinstance(row, dict) or type(row.get("vmid")) is not int or row.get("vmid") != vmid or row.get("status") not in {"running", "stopped"} or not isinstance(row.get("hostpci"), dict):
            raise RestoreDrift("Native VM config/status is unknown")
        if any(not isinstance(row.get(key), str) for key in ("name", "lock", "digest", "lock_file")) or not re.fullmatch(r"[a-f0-9]{40}", row["digest"]) or row["lock_file"] != f"/var/lock/qemu-server/lock-{vmid}.conf":
            raise RestoreDrift("Native VM lock/config contract is unknown")
        if any(not re.fullmatch(r"hostpci\d+", key) or not isinstance(value, str) for key, value in row["hostpci"].items()):
            raise RestoreDrift("Native hostpci data is invalid")
    return data


def owners_snapshot(node, *, observation=False):
    """Batched native active config/status; no cached data, pending substitution or QGA.

    ``observation`` is for display only. It also reports the owners named by
    a resource mapping of a running VM, which cannot be proved for a change.
    A mapping without a device on this node is an error in both cases,
    because a VF of that VM would look free.
    """
    data = native_snapshot(node)
    for row in data["rows"]:
        if not observation and row["status"] == "running" and any(
            part.startswith("mapping=") for value in row["hostpci"].values() for part in value.split(",")
        ):
            raise RestoreDrift(
                f"Runtime PCI ownership is unverified for running VM {row['vmid']} on {node} (resource mapping). "
                "Current mapping is not runtime attestation. VF restore requires coordinated maintenance with this VM stopped."
            )
    mappings = _mapping_paths(node)
    owners = OwnerSnapshot(data["vmids"])
    for row in data["rows"]:
        for key, value in sorted(row["hostpci"].items()):
            for pci in _devices(value, mappings):
                owners.setdefault(pci, []).append({"vmid": row["vmid"], "name": row["name"],
                    "status": row["status"], "lock": row["lock"], "hostpci": key})
    return owners


def _desired():
    rows = [asdict(c) for c in list_configs()]
    if any(type(c["reset_vfs"]) is not bool or not isinstance(c["mac_prefix"], str) for c in rows):
        raise RestoreDrift("Invalid persisted reset/MAC configuration")
    pcis = [_pci(c["pci"]) for c in rows]
    if len(set(pcis)) != len(pcis):
        raise RestoreDrift("Duplicate persisted PF identity")
    return rows


def _require_present(config):
    """Name the saved adapter that this node no longer has."""
    if not runtime.get_netdevs(config.pci):
        raise RestoreDrift(
            f"Saved adapter {_pci(config.pci)} ({config.iface_hint}) is not available "
            "on this node. Bring it back, or remove its saved settings in the "
            "node shell with pve-toolkit-sriovctl forget.")


def _topology(config):
    _require_present(config)
    iface = runtime._resolve_iface(config)
    device = runtime.require_physical_interface(iface)
    if _pci(Path(device).resolve(strict=True).name) != _pci(config.pci):
        raise RestoreDrift("Interface resolves to a different physical adapter")
    raw = runtime.read_sysfs(runtime.SYSFS_NUMVFS.format(iface=iface))
    if raw is None or not str(raw).isdigit():
        raise RestoreDrift("Runtime VF count is unknown")
    current = int(raw)
    maximum = runtime._read_max_vfs(device)
    if maximum is None:
        raise RestoreDrift("Runtime VF capacity is unknown")
    runtime.validate_vf_count(config.vf_count, maximum)
    if current > maximum:
        raise RestoreDrift("Runtime VF count exceeds reported capacity")
    vfs = []
    for link in sorted(Path(device).glob("virtfn*")):
        if not link.is_symlink():
            raise RestoreDrift("VF topology is invalid")
        vfs.append(_pci(link.resolve(strict=True).name))
    if len(vfs) != current or len(set(vfs)) != len(vfs):
        raise RestoreDrift("VF topology is incomplete")
    return iface, current, maximum, sorted(vfs)


def _owners(pci, vfs, ownership):
    return [{"pci": p, **o} for p in sorted(set([_pci(pci), *vfs])) for o in ownership.get(p, [])]


def restore_plan(node):
    """Exact persisted scope with uncached PF/VF identity and native guest impact."""
    desired = _desired()
    ownership = owners_snapshot(node) if desired else {}
    rows = []
    for data in desired:
        config = runtime.PersistedAdapterConfig(**data)
        iface, current, maximum, vfs = _topology(config)
        retained=recovery.pending(config.pci,node,data)
        original_vfs=retained['original']['vfs'] if retained else []
        owners = _owners(config.pci, sorted(set(vfs+original_vfs)), ownership)
        macs = runtime.observe_runtime(config, iface, current)
        expected = {i: runtime.build_vf_mac(config.mac_prefix, i).lower()
                    for i in range(config.vf_count)}
        mac_drift = current == config.vf_count and macs != expected
        changed = current != config.vf_count or mac_drift
        blocked = (changed or bool(retained)) and any(o["status"] != "stopped" or o["lock"] for o in owners)
        rows.append({"pci": config.pci, "iface": iface, "current_vfs": current, "desired_vfs": config.vf_count,
            "max_vfs": maximum, "vfs": vfs, "observed_macs": {str(i): mac for i, mac in macs.items()}, "mac_drift": mac_drift, "owners": owners, "recovery_needed":bool(retained), "recovery_id":retained["id"] if retained else "", "original_vfs":original_vfs, "changed": changed, "blocked": blocked,
            "reason": "Running or locked VM uses this PF/VF" if blocked else ""})
    return {"node": node, "operation": "persisted-vf-restore", "desired": desired, "rows": rows, "vmids": getattr(ownership, "vmids", [])}


def _invalidate():
    from .hardware_cache import hardware_cache
    from .vf_cache import vf_cache
    hardware_cache.invalidate()
    vf_cache.invalidate()


def execute_restore(node, reviewed, execution_guard):
    """Serialize Suite VF assignment writers and preserve partial outcomes."""
    execution_guard()
    results = []
    desired = reviewed["desired"]
    fence_ids=sorted({int(owner["vmid"]) for row in reviewed["rows"] for owner in row["owners"]})
    with _assignment_lock(), _native_fence(fence_ids) as fence:
        execution_guard()
        fence.check()
        if restore_plan(node) != reviewed:
            raise RestoreDrift("Persisted PF/VF or VM scope changed while queued")
        if any(row["blocked"] for row in reviewed["rows"]):
            raise RestoreDrift("Running or locked guests block this restore plan")
        stopped = False
        try:
            for data, row in zip(desired, reviewed["rows"], strict=True):
                attempted = False
                receipt=None
                if stopped:
                    results.append({"pci": row["pci"], "status": "not_attempted", "changed": False, "error": "Batch stopped; review a new plan"})
                    continue
                try:
                    execution_guard()
                    fence.check()
                    if _desired() != desired:
                        raise RestoreDrift("Persisted adapter set changed during restore")
                    fresh = restore_plan(node)
                    current = next((r for r in fresh["rows"] if r["pci"] == row["pci"]), None)
                    if current != row:
                        raise RestoreDrift("PF/VF or VM scope changed before adapter restore")
                    config = runtime.PersistedAdapterConfig(**data)
                    def guard(config=config, row=row):
                        execution_guard()
                        fence.check()
                        if _desired() != desired:
                            raise RestoreDrift("Persisted adapter set changed before a runtime write")
                        # Include reviewed VF addresses after our intentional reset removes sysfs links.
                        iface, _, _, vfs = _topology(config)
                        if iface != row["iface"]:
                            raise RestoreDrift("Physical interface changed before a runtime write")
                        ownership = owners_snapshot(node)
                        if getattr(ownership, "vmids", []) != reviewed["vmids"]:
                            raise RestoreDrift("Local VM inventory changed during native fence")
                        owners = _owners(row["pci"], sorted(set(row["vfs"] + row.get("original_vfs",[]) + vfs)), ownership)
                        if owners != row["owners"] or (row["changed"] or row.get("recovery_needed")) and any(o["status"] != "stopped" or o["lock"] for o in owners):
                            raise RestoreDrift("VM ownership/status changed before a runtime write")
                    attempted = row["changed"] or row.get("recovery_needed",False)
                    if attempted:receipt=recovery.begin(node,data,row)
                    kwargs={'force_macs': True} if row.get('recovery_needed') or row.get('mac_drift') else {}
                    result = runtime.apply_runtime(config, protect_running_vms=True, execution_guard=guard, allow_changes=attempted, **kwargs)
                    fence.check()
                    iface, actual, _, _ = _topology(config)
                    if iface != row["iface"] or actual != row["desired_vfs"]:
                        raise RestoreDrift("Runtime VF count could not be verified after apply")
                    runtime.verify_runtime(config, iface)
                    guard()
                    if receipt:recovery.finish(receipt,True)
                    results.append(dict(result, status="applied" if result["changed"] else "verified"))
                except Exception as exc:  # noqa: BLE001 - preserve completed PFs and failed-write uncertainty
                    if receipt:
                        try:recovery.finish(receipt,False,str(exc))
                        except Exception as journal_error:exc=RestoreDrift(str(exc)+'; recovery evidence: '+str(journal_error))
                    results.append({"pci": row["pci"], "status": "failed", "changed": None if attempted else False,
                        "error": str(exc), "review_required": True})
                    # Authority/drift/partial writes stop later adapters; pre-write hardware failures can be isolated.
                    stopped = attempted or isinstance(exc, (RestoreDrift, FenceError)) or getattr(exc, "status", None) in {403, 409}
        finally:
            _invalidate()
    failed = [r for r in results if r["status"] in {"failed", "not_attempted"}]
    return {"ok": not failed, "node": node, "results": results, "failed": failed,
        "applied": [r["pci"] for r in results if r["status"] == "applied"],
        "verified": [r["pci"] for r in results if r["status"] == "verified"],
        "changed": any(r.get("changed") is not False for r in results), "review_required": bool(failed)}
