"""Read-only status for persisted SR-IOV restore and runtime drift."""

from .system import run

RESTORE_UNIT = "pve-toolkit-sriov-restore.service"


def restore_service_state() -> dict:
    """Return stable oneshot service state without treating inactive as failure."""
    result = run(_show_command(), check=False)
    if result.returncode != 0:
        return _unavailable_state(result.stderr or result.stdout)
    values = _parse_properties(result.stdout)
    status = _integer(values.get("ExecMainStatus"))
    result_name = str(values.get("Result") or "").strip()
    failed = result_name not in {"", "success"} or status not in {None, 0}
    return {
        "available": True,
        "ok": not failed,
        "active_state": values.get("ActiveState", "unknown"),
        "sub_state": values.get("SubState", "unknown"),
        "result": result_name or "unknown",
        "exec_main_status": status,
        "detail": _detail(values, failed),
    }


def runtime_drift(adapters: list[dict]) -> list[dict]:
    """Return persisted PFs whose desired VF count differs from runtime."""
    from .runtime_recovery import read
    drift = []
    for item in adapters:
        persisted = item.get("persisted") or {}
        if not persisted:
            continue
        desired = persisted.get("vf_count")
        current = item.get("current_vfs")
        try:
            recovery=read(str(item.get('pci') or ''))
            pending=bool(recovery and recovery['phase']!='VERIFIED')
        except (ValueError,OSError) as exc:
            drift.append({'pci':item.get('pci'),'iface':item.get('iface'),'desired_vfs':desired,'current_vfs':current,'message':'Runtime recovery evidence unavailable: '+str(exc),'recovery_required':True})
            continue
        if desired == current and not pending:
            continue
        drift.append({
            "pci": item.get("pci"),
            "iface": item.get("iface") or persisted.get("iface_hint"),
            "desired_vfs": desired,
            "current_vfs": current,
            "message": _drift_message(item, desired, current)+( " Interrupted reviewed restore: MAC/ownership verification required." if pending else ""),
            "recovery_required":pending,
        })
    return drift


def restore_attention(adapters: list[dict]) -> dict:
    """Combine service failure and desired/runtime drift for UI reuse."""
    service = restore_service_state()
    drift = runtime_drift(adapters)
    reasons = []
    if not service["ok"]:
        reasons.append(f"Boot restore service: {service['detail']}")
    reasons.extend(item["message"] for item in drift)
    return {
        "ok": service["ok"] and not drift,
        "service": service,
        "runtime_drift": drift,
        "reasons": reasons,
        "safe_fix_available": bool(drift),
        "safe_fix_summary": _safe_fix_summary(drift),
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
    values = {}
    for line in (text or "").splitlines():
        key, sep, value = line.partition("=")
        if sep:
            values[key] = value
    return values


def _integer(value: str | None) -> int | None:
    """Parse an integer property when systemd provides one."""
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def _detail(values: dict[str, str], failed: bool) -> str:
    """Build a concise user-facing service result."""
    active = values.get("ActiveState", "unknown")
    sub = values.get("SubState", "unknown")
    result = values.get("Result", "unknown")
    status = values.get("ExecMainStatus", "unknown")
    prefix = "failed" if failed else "OK"
    return f"{prefix}: {active}/{sub}, Result={result}, ExecMainStatus={status}"


def _unavailable_state(message: str) -> dict:
    """Return a stable failure object when systemd state cannot be read."""
    detail = str(message or "systemctl show failed").strip()
    return {
        "available": False,
        "ok": False,
        "active_state": "unknown",
        "sub_state": "unknown",
        "result": "unavailable",
        "exec_main_status": None,
        "detail": detail,
    }


def _drift_message(item: dict, desired, current) -> str:
    """Explain one persisted/runtime VF count mismatch."""
    pci = item.get("pci") or "adapter"
    iface = item.get("iface") or (item.get("persisted") or {}).get("iface_hint")
    label = f"{pci}/{iface}" if iface else str(pci)
    current_text = "unavailable" if current is None else str(current)
    return f"{label}: persisted VFs={desired}; runtime VFs={current_text}."


def _safe_fix_summary(drift: list[dict]) -> str:
    """Describe the persisted-state repair without promising it is always safe."""
    if not drift:
        return ""
    return (
        f"Restore persisted SR-IOV runtime state on {len(drift)} PF(s). "
        "Running VM assignments are re-checked immediately before mutation."
    )
