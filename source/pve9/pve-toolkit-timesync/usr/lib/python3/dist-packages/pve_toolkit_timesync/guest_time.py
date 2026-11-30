"""Inspect and configure VM time sources through QEMU Guest Agent."""

from __future__ import annotations

import json
from contextlib import contextmanager
from contextvars import ContextVar
import os
from pathlib import Path
import re
import socket
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from .capabilities import inspect_capabilities
from .system import CommandError, run

VMID_RE = re.compile(r"^[1-9][0-9]{1,8}$")
MODES = {"auto", "vmclock", "kvm", "hardware", "ntp"}
VMCLOCK_RE = re.compile(r"(?:^|\s)-device\s+(?:['\"])?vmclock(?:[,\s'\"]|$)")
PVE_NODE_ROOT = Path("/etc/pve/nodes")
QEMU_RUN_ROOT = Path("/run/qemu-server")

_EXECUTION_GUARD = ContextVar("timesync_execution_guard", default=None)


@contextmanager
def vm_execution_scope(guard):
    """Actor guard stays local to this request/worker, including guest commands."""
    token = _EXECUTION_GUARD.set(guard)
    try:
        yield
    finally:
        _EXECUTION_GUARD.reset(token)


def _guard_vm_write(vmid, host_config=False):
    guard = _EXECUTION_GUARD.get()
    if guard is not None:
        guard(vmid, host_config)


INSPECT_SCRIPT = r'''set -u
printf 'kernel=%s\n' "$(uname -r 2>/dev/null || true)"
printf 'os=%s\n' "$(. /etc/os-release 2>/dev/null; echo "${PRETTY_NAME:-Linux}")"
for module in ptp_vmclock ptp_kvm; do
  if modinfo "$module" >/dev/null 2>&1; then printf '%s_available=1\n' "$module"; else printf '%s_available=0\n' "$module"; fi
  if grep -q "^$module " /proc/modules 2>/dev/null; then printf '%s_loaded=1\n' "$module"; else printf '%s_loaded=0\n' "$module"; fi
done
idx=0
for p in /sys/class/ptp/ptp*; do
  [ -r "$p/clock_name" ] || continue
  name="$(cat "$p/clock_name" 2>/dev/null || true)"
  dev="/dev/$(basename "$p")"
  parent="$(readlink -f "$p/device" 2>/dev/null || true)"
  module="$(basename "$(readlink -f "$p/device/driver/module" 2>/dev/null || true)" 2>/dev/null || true)"
  pci=''
  oldifs="$IFS"; IFS='/'; set -- $parent; IFS="$oldifs"
  for part in "$@"; do case "$part" in 0000:??:??.?) pci="$part";; esac; done
  net=''
  for n in /sys/class/net/*; do
    [ -e "$n/device" ] || continue
    [ "$(readlink -f "$n/device" 2>/dev/null)" = "$parent" ] || continue
    net="$(basename "$n")"; break
  done
  printf 'phc_%s=%s|%s|%s|%s|%s\n' "$idx" "$dev" "$name" "$module" "$pci" "$net"
  idx=$((idx + 1))
done
printf 'phc_count=%s\n' "$idx"
chrony_installed=0; chrony_active=0; chrony_selected=''; chrony_managed_state=''
chrony_last_offset=''; chrony_leap_status=''; chrony_unit=''; chrony_service_state=''
chrony_service_result=''; chrony_exec_status=''; mode=''; refid=''; managed_device=''; managed_line=''
if command -v chronyc >/dev/null 2>&1; then
  chrony_installed=1
  [ "$(systemctl show chrony.service -p LoadState --value 2>/dev/null || true)" = loaded ] && chrony_unit=chrony.service
  [ -z "$chrony_unit" ] && [ "$(systemctl show chronyd.service -p LoadState --value 2>/dev/null || true)" = loaded ] && chrony_unit=chronyd.service
  [ -n "$chrony_unit" ] && systemctl is-active --quiet "$chrony_unit" 2>/dev/null && chrony_active=1
  sources="$(chronyc -n sources 2>/dev/null || true)"
  chrony_selected="$(printf '%s\n' "$sources" | awk '$1 ~ /\*/ {print $2; exit}')"
  tracking="$(chronyc tracking 2>/dev/null || true)"
  chrony_last_offset="$(printf '%s\n' "$tracking" | sed -n 's/^Last offset[[:space:]]*:[[:space:]]*//p' | head -n1)"
  chrony_leap_status="$(printf '%s\n' "$tracking" | sed -n 's/^Leap status[[:space:]]*:[[:space:]]*//p' | head -n1)"
  if [ -n "$chrony_unit" ]; then
    chrony_service_state="$(systemctl show "$chrony_unit" -p ActiveState --value 2>/dev/null || true)/$(systemctl show "$chrony_unit" -p SubState --value 2>/dev/null || true)"
    chrony_service_result="$(systemctl show "$chrony_unit" -p Result --value 2>/dev/null || true)"
    chrony_exec_status="$(systemctl show "$chrony_unit" -p ExecMainStatus --value 2>/dev/null || true)"
  fi
fi
for cfg in /etc/chrony/chrony.conf /etc/chrony.conf /etc/chrony/conf.d/pve-toolkit-timesync.conf; do
  [ -f "$cfg" ] || continue
  found="$(awk '/^# >>> PVE-TOOLKIT guest time$/ {inside=1; next} /^# <<< PVE-TOOLKIT guest time$/ {inside=0; next} inside && /^# mode=(vmclock|kvm|hardware)$/ {sub(/^# mode=/, ""); print}' "$cfg" | tail -n1)"
  [ -n "$found" ] && mode="$found"
done
case "$mode" in
  vmclock) refid=VMCL; managed_device="$(readlink -f /dev/ptp_vmclock 2>/dev/null || true)" ;;
  kvm) refid=KVM; managed_device="$(readlink -f /dev/ptp_kvm 2>/dev/null || true)" ;;
  hardware) refid=HWPH; managed_device="$(readlink -f /dev/ptp_hw 2>/dev/null || true)" ;;
esac
if [ -n "$refid" ] && command -v chronyc >/dev/null 2>&1; then
  managed_line="$(chronyc -n sources 2>/dev/null | awk -v wanted="$refid" '$2 == wanted {print; exit}')"
  chrony_managed_state="$(printf '%s\n' "$managed_line" | awk '{print $1}')"
fi
printf 'chrony_installed=%s\n' "$chrony_installed"
printf 'chrony_active=%s\n' "$chrony_active"
printf 'chrony_selected_source=%s\n' "$chrony_selected"
printf 'chrony_managed_source_state=%s\n' "$chrony_managed_state"
printf 'chrony_managed_source_details=%s\n' "$managed_line"
printf 'chrony_last_offset=%s\n' "$chrony_last_offset"
printf 'chrony_leap_status=%s\n' "$chrony_leap_status"
printf 'chrony_unit=%s\n' "$chrony_unit"
printf 'chrony_service_state=%s\n' "$chrony_service_state"
printf 'chrony_service_result=%s\n' "$chrony_service_result"
printf 'chrony_exec_main_status=%s\n' "$chrony_exec_status"
printf 'managed_mode=%s\n' "$mode"
printf 'managed_phc_device=%s\n' "$managed_device"
'''

def list_vms(node: str, inspect_guests: bool = False, *, allowed_vmids=None, guest_authorizer=None, vm_authorizer=None) -> list[dict[str, Any]]:
    """Return pmxcfs VM inventory, optionally enriching eligible guests."""
    capabilities = inspect_capabilities()
    supported = capabilities["vmclock_supported"]
    rows = [_vm_row(item, supported, config) for item, config in _pmxcfs_vms(node)]
    if allowed_vmids is not None:
        rows = [row for row in rows if int(row["vmid"]) in allowed_vmids]
    if vm_authorizer is not None:
        rows = [row for row in rows if vm_authorizer(int(row["vmid"]))]
    if inspect_guests:
        permitted = []
        for row in rows:
            state = _inspection_skip_state(row)
            if state:
                row["time_state"] = state
                continue
            if guest_authorizer is None or guest_authorizer(int(row["vmid"])):
                permitted.append(row)
            else:
                row["time_state"] = "Guest access denied"
                row["inspection_error"] = "Guest execution privilege is required for inspection"
        _inspect_rows(permitted, capabilities)
    return rows


def qga_readiness(row: dict[str, Any], *, permitted: bool) -> dict[str, Any]:
    """Bounded guest-ping only; never run a guest shell or change configuration."""
    vmid = int(row["vmid"])
    _validate_vmid(vmid)
    status = "not-checked"
    reason = "Guest execution privilege is required to check agent readiness."
    if not permitted:
        return {"state": status, "ready": False, "checked": False, "reason": reason}
    if row.get("status") != "running":
        return {"state": "not-running", "ready": False, "checked": False,
                "reason": "VM is not running. Host-only configuration remains available."}
    if row.get("agent_configured") is not True:
        return {"state": "not-configured", "ready": False, "checked": False,
                "reason": "Enable QEMU Guest Agent in VM Options and start the agent inside the guest."}
    started = time.monotonic()
    try:
        run(["qm", "guest", "cmd", str(vmid), "ping"], timeout=8)
        status, reason = "ready", "QEMU Guest Agent responded to ping."
    except CommandError as exc:
        status, reason = "unavailable", str(exc)[:2048]
    return {"state": status, "ready": status == "ready", "checked": True,
            "reason": reason, "duration_ms": round((time.monotonic() - started) * 1000, 1)}


def inspect_vm(
    vmid: int, host_capabilities: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Inspect guest PHCs and derive current and recommended modes."""
    _validate_vmid(vmid)
    config = _vm_config(vmid)
    data = _parse_guest_inspect(_guest_exec(vmid, INSPECT_SCRIPT, timeout=15))
    data.update(_host_vm_fields(vmid, config, host_capabilities))
    data["recommended_mode"] = _recommended_mode(data)
    data["selected_mode"] = data.get("managed_mode") or "ntp"
    data["configured"] = bool(data.get("managed_mode"))
    data["sync_healthy"] = _sync_healthy(data)
    data["time_state"] = _time_state(data)
    return data


def configure_vm(vmid: int, install_chrony: bool, mode: str = "auto",
                 phc_device: str = "") -> dict[str, Any]:
    """Refuse writes until guest configuration ownership is qualified."""
    raise RuntimeError("Guest time configuration ownership is not qualified.")


def disable_vm(vmid: int) -> dict[str, Any]:
    """Refuse removal of potentially foreign configuration."""
    raise RuntimeError("Guest time configuration ownership is not qualified.")


def _inspect_rows(
    rows: list[dict[str, Any]], capabilities: dict[str, Any]
) -> None:
    """Inspect running Linux/QGA guests in parallel and annotate every row."""
    candidates = []
    for row in rows:
        state = _inspection_skip_state(row)
        if state:
            row["time_state"] = state
            continue
        candidates.append(row)
    if not candidates:
        return
    workers = min(4, len(candidates))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="ptp-inspect") as pool:
        futures = {
            pool.submit(_inspect_one_row, row, capabilities): row
            for row in candidates
        }
        for future in as_completed(futures):
            row = futures[future]
            try:
                row.update(future.result())
            except Exception as exc:  # noqa: BLE001
                row["time_state"] = "Unavailable"
                row["inspection_error"] = str(exc)


def _inspect_one_row(
    row: dict[str, Any], capabilities: dict[str, Any]
) -> dict[str, Any]:
    """Inspect one row and include elapsed time for UI/support diagnostics."""
    started = time.monotonic()
    data = inspect_vm(int(row["vmid"]), capabilities)
    data["inspection_duration_ms"] = round((time.monotonic() - started) * 1000, 1)
    data["inspection_error"] = ""
    return data


def _inspection_skip_state(row: dict[str, Any]) -> str:
    if not row.get("linux"):
        return "Unsupported OS"
    if row.get("status") != "running":
        return "Stopped (host only)"
    if not row.get("agent_configured"):
        return "QGA not configured"
    return ""


def _vm_row(
    item: dict, vmclock_supported: bool, config: dict[str, str] | None = None
) -> dict[str, Any]:
    vmid = int(item.get("vmid") or 0)
    config = config if config is not None else _vm_config(vmid)
    ostype = config.get("ostype", "unknown")
    return {
        "vmid": vmid,
        "name": item.get("name") or config.get("name") or "",
        "status": item.get("status") or "unknown",
        "ostype": ostype,
        "linux": _is_linux(ostype),
        "agent_configured": _agent_enabled(config.get("agent", "")),
        "vmclock_host_supported": vmclock_supported,
        "vmclock_configured": _has_vmclock(config.get("args", "")),
        "recommended_mode": "",
        "selected_mode": "",
        "kernel": "",
        "hardware_guest_phcs": [],
        "guest_phcs": [],
        "chrony_installed": False,
        "chrony_active": False,
        "chrony_selected_source": "",
        "chrony_managed_source_state": "",
        "managed_phc_device": "",
        "chrony_unit": "",
        "chrony_service_state": "",
        "chrony_service_result": "",
        "chrony_exec_main_status": "",
        "chrony_last_offset": "",
        "chrony_leap_status": "",
        "sync_healthy": False,
        "inspection_error": "",
        "time_state": "Not inspected",
    }


def _host_vm_fields(
    vmid: int, config: dict[str, str], capabilities: dict[str, Any] | None = None
) -> dict[str, Any]:
    capabilities = capabilities or inspect_capabilities()
    return {
        "vmid": vmid,
        "vmclock_host_supported": capabilities["vmclock_supported"],
        "vmclock_configured": _has_vmclock(config.get("args", "")),
        "host_hardware_phc_count": len(capabilities["hardware_phcs"]),
    }


def _parse_guest_inspect(text: str) -> dict[str, Any]:
    raw = _parse_kv(text)
    phcs = []
    for index in range(int(raw.get("phc_count", "0") or 0)):
        value = raw.get(f"phc_{index}", "")
        parts = (value.split("|") + ["", "", "", "", ""])[:5]
        phcs.append({
            "device": parts[0], "clock_name": parts[1], "module": parts[2],
            "pci": parts[3], "netdev": parts[4],
            "virtual": _virtual_name(parts[1], parts[2]),
        })
    raw["guest_phcs"] = phcs
    raw["hardware_guest_phcs"] = [item for item in phcs if not item["virtual"]]
    _normalize_guest_flags(raw)
    return raw


def _normalize_guest_flags(data: dict[str, Any]) -> None:
    """Convert shell 0/1 values into real booleans for API/UI consumers."""
    names = (
        "ptp_vmclock_available", "ptp_vmclock_loaded",
        "ptp_kvm_available", "ptp_kvm_loaded",
        "chrony_installed", "chrony_active",
    )
    for name in names:
        data[name] = str(data.get(name, "0")).strip() == "1"


def _recommended_mode(data: dict[str, Any]) -> str:
    if data.get("vmclock_host_supported") and data.get("ptp_vmclock_available"):
        return "vmclock"
    if data.get("ptp_kvm_available"):
        return "kvm"
    return "ntp"


def _auto_mode(data: dict[str, Any]) -> str:
    if data.get("vmclock_configured") and data.get("ptp_vmclock_available"):
        return "vmclock"
    if data.get("ptp_kvm_available"):
        return "kvm"
    return "ntp"


def _sync_healthy(data: dict[str, Any]) -> bool:
    """Return true only when the configured PHC is usable by active chrony."""
    if not data.get("managed_mode"):
        return False
    if not data.get("chrony_installed") or not data.get("chrony_active"):
        return False
    state = str(data.get("chrony_managed_source_state") or "")
    leap = str(data.get("chrony_leap_status") or "").strip().lower()
    return state in {"#*", "#+"} and leap in {"", "normal"}


def _time_state(data: dict[str, Any]) -> str:
    """Describe actual runtime synchronization instead of config presence only."""
    if not data.get("managed_mode"):
        return "Inspected"
    if not data.get("chrony_installed"):
        return "Configured / chrony missing"
    if not data.get("chrony_active"):
        if str(data.get("chrony_service_result") or "").lower() == "failed":
            return "Configured / chrony failed"
        return "Configured / chrony inactive"
    state = str(data.get("chrony_managed_source_state") or "")
    leap = str(data.get("chrony_leap_status") or "").strip().lower()
    if state == "#*" and leap not in {"", "normal"}:
        return "Configured / not synchronized"
    if state == "#*":
        return "Configured / synchronized"
    if state == "#+":
        return "Configured / usable"
    if state == "#-":
        return "Configured / valid, not selected"
    if state == "#?":
        return "Configured / PHC not usable yet"
    if state == "#x":
        return "Configured / PHC false ticker"
    if state == "#~":
        return "Configured / PHC too variable"
    if state:
        return f"Configured / PHC state {state}"
    return "Configured / verify source"


def _has_vmclock(value: str) -> bool:
    return bool(VMCLOCK_RE.search(str(value)))


def _guest_exec(vmid: int, script: str, *, args: list[str] | None = None, timeout: int) -> str:
    argv = ["qm", "guest", "exec", str(vmid), "--timeout", str(max(1, timeout - 2)), "--", "/bin/sh", "-c", script, "pve-time-sync"]
    _guard_vm_write(vmid)
    argv.extend(args or [])
    try:
        payload = json.loads(run(argv, timeout=timeout).stdout or "{}")
    except (CommandError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"QEMU Guest Agent command failed: {exc}") from exc
    if not payload.get("exited"):
        raise RuntimeError("Guest command did not finish synchronously.")
    exitcode = int(payload.get("exitcode", 0))
    if exitcode != 0:
        error = payload.get("err-data") or payload.get("out-data")
        if not error:
            error = f"Guest command failed with exit code {exitcode}; QGA returned no stderr/stdout."
        raise RuntimeError(str(error).strip())
    return str(payload.get("out-data") or "")


def _pmxcfs_vms(node: str) -> list[tuple[dict[str, Any], dict[str, str]]]:
    """Read VM list and current configs directly from the cluster filesystem."""
    root = PVE_NODE_ROOT / node / "qemu-server"
    rows = []
    for path in sorted(root.glob("*.conf"), key=lambda item: item.stem.zfill(9)):
        try:
            vmid = int(path.stem)
            config = _parse_config_text(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError):
            continue
        item = {"vmid": vmid, "name": config.get("name", ""),
                "status": _pmxcfs_vm_status(node, vmid)}
        rows.append((item, config))
    return rows


def _pmxcfs_vm_status(node: str, vmid: int) -> str:
    """Return lightweight display state for the local node without ``qm status``."""
    if node != socket.gethostname().split(".")[0]:
        return "unknown"
    try:
        pid = int((QEMU_RUN_ROOT / f"{vmid}.pid").read_text().strip())
        os.kill(pid, 0)
        return "running"
    except FileNotFoundError:
        return "stopped"
    except (OSError, ValueError):
        return "unknown"


def _parse_config_text(text: str) -> dict[str, str]:
    """Parse the current pmxcfs config section and ignore snapshots."""
    config: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("["):
            break
        key, sep, value = line.partition(":")
        if sep and key and not key.startswith("#"):
            config[key.strip()] = value.strip()
    return config


def _pvesh_json(args: list[str]) -> Any:
    try:
        return json.loads(run(["pvesh", *args, "--output-format", "json"]).stdout or "[]")
    except (CommandError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Proxmox API command failed: {exc}") from exc


def _vm_config(vmid: int) -> dict[str, str]:
    result = run(["qm", "config", str(vmid), "--current"], check=False, timeout=8)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(detail or f"Unable to read VM {vmid} configuration.")
    config: dict[str, str] = {}
    for line in result.stdout.splitlines():
        key, sep, value = line.partition(":")
        if sep:
            config[key.strip()] = value.strip()
    return config


def _assert_linux_vm(vmid: int, *, require_running: bool) -> None:
    if not _is_linux(_vm_config(vmid).get("ostype", "")):
        raise RuntimeError("Time source configuration is supported only for Linux VMs.")
    if require_running and not _vm_running(vmid):
        raise RuntimeError("VM must be running for guest configuration through QEMU Guest Agent.")


def _vm_running(vmid: int) -> bool:
    result = run(["qm", "status", str(vmid)], check=False, timeout=5)
    return result.returncode == 0 and result.stdout.strip() == "status: running"


def _is_linux(ostype: str) -> bool:
    """Return true only for Proxmox Linux ostype values, not unknown/other."""
    return str(ostype).strip().lower() in {"l24", "l26"}


def _agent_enabled(value: str) -> bool:
    text = str(value).strip().lower()
    if text in {"1", "yes", "true", "on", "enabled"}:
        return True
    parts = [item.strip() for item in text.split(",") if item.strip()]
    return "enabled=1" in parts


def _parse_kv(text: str) -> dict[str, str]:
    result = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and key:
            result[key.strip()] = value.strip()
    return result


def _virtual_name(name: str, module: str) -> bool:
    value = f"{name} {module}".lower()
    tokens = ("ptp_kvm", "ptp_vmclock", "kvm virtual ptp", "virtual machine", "vmclock")
    return any(token in value for token in tokens)


def _validate_mode(mode: str) -> str:
    value = str(mode or "auto").strip().lower()
    if value not in MODES:
        raise ValueError(f"Unsupported time source mode: {value}")
    return value


def _validate_vmid(vmid: int) -> None:
    if not VMID_RE.fullmatch(str(vmid)):
        raise ValueError("Invalid VMID.")
