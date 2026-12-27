"""Read-only status for persisted SR-IOV restore and runtime drift."""

from dataclasses import asdict
import re

from . import runtime, runtime_recovery
from .cluster import local_node
from .state import list_configs, load_config
from .system import CommandError, run

RESTORE_UNIT = "pve-toolkit-sriov-restore.service"


def restore_service_state() -> dict:
    """Distinguish completed, failed and unconfirmed oneshot observations."""
    try:
        result = run(_show_command(), check=False, timeout=5)
        if result.returncode != 0:
            return _unavailable_state("systemctl show failed")
        values = _parse_properties(result.stdout)
    except (CommandError, ValueError, TypeError, OSError):
        return _unavailable_state("Boot restore service observation unavailable")
    status = _integer(values["ExecMainStatus"])
    if status is None or status < 0 or not all(values.values()):
        return _unavailable_state("Boot restore service properties invalid")
    active, sub, result_name = (values[key] for key in
                                ("ActiveState", "SubState", "Result"))
    failed = active == "failed" or result_name != "success" or status != 0
    completed = not failed and active == "active" and sub == "exited"
    observation = "failed" if failed else "completed" if completed else "unconfirmed"
    return {
        "available": True,
        "ok": completed,
        "observation": observation,
        "active_state": active,
        "sub_state": sub,
        "result": result_name,
        "exec_main_status": status,
        "detail": _detail(values, observation),
    }


def _status_row(config, iface, current, state, recovery_required=False):
    """Describe observations without granting permission to repair."""
    messages = {
        "count-drift": "VF count differs from desired state.",
        "mac-drift": "VF MAC differs from desired state; reviewed restore required.",
        "recovery-held": "Interrupted reviewed restore requires recovery review.",
        "unknown": "Runtime identity, MAC or recovery evidence unavailable.",
    }
    row = {"pci": config.pci, "iface": iface, "desired_vfs": config.vf_count,
           "current_vfs": current, "observation": state,
           "recovery_required": recovery_required}
    row["message"] = _drift_message(row, config.vf_count, current) + " " + messages[state]
    return row


def _observe_config(config):
    """Recheck fresh topology and retained evidence, not cached VF counts."""
    iface, current = None, None
    try:
        config.validate()
        if (type(config.vf_count) is not int or type(config.reset_vfs) is not bool
                or not re.fullmatch(r"(?:0000:)?[a-f0-9]{2}:[a-f0-9]{2}\.[0-7]", config.pci)):
            raise ValueError("Invalid persisted adapter identity")
        desired = asdict(config)
        receipt = runtime_recovery.read(config.pci)
        if receipt and (receipt["node"] != local_node() or (
                receipt["phase"] != "VERIFIED" and receipt["desired"] != desired)):
            raise ValueError("Retained receipt identity differs")
        iface = runtime._resolve_iface(config)
        current = runtime._vf_count(iface)
        observed = runtime.observe_runtime(config, iface, current)
        if load_config(config.pci) != config or runtime_recovery.read(config.pci) != receipt:
            raise ValueError("Desired or recovery state changed during observation")
        if receipt and receipt["phase"] != "VERIFIED":
            return _status_row(config, iface, current, "recovery-held", True)
        if current != config.vf_count:
            return _status_row(config, iface, current, "count-drift")
        expected = {i: runtime.build_vf_mac(config.mac_prefix, i).lower()
                    for i in range(config.vf_count)}
        if observed != expected:
            return _status_row(config, iface, current, "mac-drift")
        return None
    except (ValueError, TypeError, AttributeError, OSError, RuntimeError, CommandError):
        return _status_row(config, iface, current, "unknown", True)


def runtime_drift(adapters: list[dict]) -> list[dict]:
    """Inspect fresh persisted scope even when cached inventory omits a PF."""
    try:
        configs = list_configs()
        identities = [config.pci.removeprefix("0000:") for config in configs]
        if len(identities) != len(set(identities)):
            raise ValueError("Duplicate persisted PF")
    except (ValueError, OSError, TypeError, AttributeError):
        return [{"pci": None, "iface": None, "desired_vfs": None,
                 "current_vfs": None, "observation": "unknown",
                 "recovery_required": True,
                 "message": "Persisted adapter scope unavailable; review required."}]
    return [row for config in configs if (row := _observe_config(config)) is not None]


def restore_attention(adapters: list[dict]) -> dict:
    """Combine service failure and desired/runtime drift for UI reuse."""
    service = restore_service_state()
    drift = runtime_drift(adapters)
    reasons = []
    # A service that has not run since the start of the node is usual after an
    # installation. The page explains it, but nothing needs attention.
    if not service["ok"] and service["observation"] != "unconfirmed":
        reasons.append(f"Boot restore service: {service['detail']}")
    reasons.extend(item["message"] for item in drift)
    return {
        "ok": service["ok"] and not drift,
        "service": service,
        "runtime_drift": drift,
        "reasons": reasons,
        "safe_fix_available": False,
        "safe_fix_summary": "",
        "observation_only": True,
    }


def _show_command() -> list[str]:
    """Return systemd properties needed for reliable oneshot evaluation."""
    return [
        "systemctl", "show", RESTORE_UNIT,
        "-p", "ActiveState", "-p", "SubState",
        "-p", "Result", "-p", "ExecMainStatus",
    ]


def _parse_properties(text: str) -> dict[str, str]:
    """Parse KEY=VALUE output from systemctl show."""
    required = {"ActiveState", "SubState", "Result", "ExecMainStatus"}
    if not isinstance(text, str) or len(text) > 16384:
        raise ValueError("Invalid systemd observation")
    values = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if not sep or key not in required or key in values:
            raise ValueError("Invalid or duplicate systemd property")
        values[key] = value
    if values.keys() != required:
        raise ValueError("Missing systemd properties")
    return values


def _integer(value: str | None) -> int | None:
    """Parse an integer property when systemd provides one."""
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def _detail(values: dict[str, str], observation: str) -> str:
    """Build a concise user-facing service result."""
    active = values.get("ActiveState", "unknown")
    sub = values.get("SubState", "unknown")
    result = values.get("Result", "unknown")
    status = values.get("ExecMainStatus", "unknown")
    prefix = observation
    return f"{prefix}: {active}/{sub}, Result={result}, ExecMainStatus={status}"


def _unavailable_state(message: str) -> dict:
    """Return a stable failure object when systemd state cannot be read."""
    detail = str(message or "systemctl show failed").strip()
    return {
        "available": False,
        "ok": False,
        "observation": "unknown",
        "active_state": "unknown",
        "sub_state": "unknown",
        "result": "unavailable",
        "exec_main_status": None,
        "detail": detail,
    }


def _drift_message(item: dict, desired, current) -> str:
    """Describe observed VF counts without asserting MAC agreement."""
    pci = item.get("pci") or "adapter"
    iface = item.get("iface") or (item.get("persisted") or {}).get("iface_hint")
    label = f"{pci}/{iface}" if iface else str(pci)
    current_text = "unavailable" if current is None else str(current)
    return f"{label}: persisted VFs={desired}; runtime VFs={current_text}."
