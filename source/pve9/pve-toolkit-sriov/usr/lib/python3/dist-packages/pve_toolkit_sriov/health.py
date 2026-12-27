"""Read-only health checks for the SR-IOV Proxmox integration."""

from pathlib import Path

from . import __version__
from .inventory import list_adapters
from .preflight_core import inspect_preflight
from .restore_status import restore_attention
from .system import run
from .vm_vf import assignment_conflicts


def health_report(
    preflight=None, adapters=None, node: str | None = None,
    vf_snapshot: dict | None = None,
) -> dict:
    """Return actionable health checks without mutating the host."""
    checks = []
    service_active = _service_active()
    _add(checks, "version", "Product version", True, __version__)
    _add(
        checks, "daemon", "pve-toolkit-sriovd service", service_active,
        _service_detail(service_active),
    )
    preflight = preflight or inspect_preflight()
    _add_preflight_checks(checks, preflight)
    adapters = list_adapters() if adapters is None else adapters
    _add_adapter_checks(checks, adapters)
    restore = restore_attention(adapters)
    _add_restore_checks(checks, restore)
    if node:
        conflicts = (
            assignment_conflicts(node, vf_snapshot)
            if vf_snapshot is not None else assignment_conflicts(node)
        )
        _add_assignment_conflicts(checks, conflicts)
    ui_ok, ui_detail = _ui_integration_state()
    _add(checks, "pve-ui", "PVE UI integration", ui_ok, ui_detail)
    return _health_result(checks, preflight, restore)


def _add_assignment_conflicts(checks: list[dict], conflicts: list[dict]) -> None:
    """Expose duplicate VF ownership as a non-automatic health error."""
    detail = "No VF is referenced by more than one VM"
    if conflicts:
        detail = "; ".join(item["message"] for item in conflicts)
    _add(
        checks,
        "vf-assignment-conflicts",
        "VM/VF assignment conflicts",
        not conflicts,
        detail,
    )


def _add_preflight_checks(checks: list[dict], preflight) -> None:
    """Append package, IOMMU, module, and boot warning checks."""
    _add(
        checks, "packages", "Required packages",
        not preflight.missing_packages, _list_detail(preflight.missing_packages),
    )
    recommended = getattr(preflight, "missing_recommended_packages", [])
    if recommended:
        _add(
            checks, "recommended-packages", "Recommended diagnostics", True,
            _list_detail(recommended), level="warning",
        )
    _add(
        checks, "iommu", "IOMMU kernel parameters",
        not preflight.missing_iommu_params,
        _list_detail(preflight.missing_iommu_params),
    )
    _add(
        checks, "modules", "Persistent kernel modules",
        not preflight.missing_modules, _list_detail(preflight.missing_modules),
    )
    warnings = preflight.boot.get("warnings", [])
    if warnings:
        _add(
            checks, "boot-warnings", "Kernel command-line warnings", True,
            "; ".join(warnings), level="warning",
        )


def _add_adapter_checks(checks: list[dict], adapters: list[dict]) -> None:
    """Append Mellanox discovery and firmware/runtime consistency checks."""
    _add(
        checks, "adapters", "Mellanox PF discovery", bool(adapters),
        f"{len(adapters)} PF(s) detected",
    )
    conflicts = [item for item in adapters if item.get("firmware_reboot_required")]
    _add(
        checks, "firmware-runtime", "Firmware/runtime consistency",
        not conflicts, _conflict_detail(conflicts),
    )


def _add_restore_checks(checks: list[dict], restore: dict) -> None:
    """Append boot-restore service and desired/runtime consistency checks."""
    service = restore["service"]
    # Only a failed service is an error. Otherwise it has not run, or nobody
    # knows how it ended.
    level = "warning" if service["observation"] in ("unconfirmed", "unknown") else None
    _add(
        checks, "restore-service", "Boot restore service", service["ok"],
        service["detail"], level,
    )
    drift = restore["runtime_drift"]
    _add(
        checks, "runtime-drift", "Persisted/runtime VF state", not drift,
        _drift_detail(drift),
    )


def _health_result(checks: list[dict], preflight, restore: dict) -> dict:
    """Build the API health response including actual safe-fix capabilities."""
    repairable = []
    for check_id, values in (
        ("packages", preflight.missing_packages),
        ("iommu", preflight.missing_iommu_params),
        ("modules", preflight.missing_modules),
    ):
        if values:
            repairable.append(check_id)
    if preflight.boot.get("safe_fix_available"):
        repairable.append("boot-warnings")
    if restore["safe_fix_available"]:
        repairable.append("runtime-drift")
    return {
        "ok": all(item["ok"] for item in checks),
        "checks": checks,
        "repairable": repairable,
        "restore": restore,
        "safe_fix_available": bool(repairable),
        "safe_fix_summary": _safe_fix_summary(repairable, restore),
    }


def _safe_fix_summary(repairable: list[str], restore: dict) -> str:
    """Describe only repairs that the current health report can perform."""
    if not repairable:
        return ""
    labels = {
        "packages": "install required packages",
        "iommu": "persist IOMMU parameters",
        "modules": "persist kernel modules",
        "boot-warnings": "remove safe boot-parameter duplicates",
        "runtime-drift": restore.get("safe_fix_summary") or "restore VF state",
    }
    return "; ".join(labels[item] for item in repairable)


def _service_active() -> bool:
    result = run(["systemctl", "is-active", "pve-toolkit-sriovd.service"], check=False)
    return result.returncode == 0 and result.stdout.strip() == "active"


def _service_detail(active: bool) -> str:
    return "active" if active else "inactive or unavailable"


def _ui_integration_state() -> tuple[bool, str]:
    """Accept either standalone SR-IOV UI or the Suite-owned shared integration."""
    path = Path("/usr/share/pve-manager/index.html.tpl")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return False, str(path)
    if "pve-toolkit.js" in text:
        return True, "Managed by PVE Toolkit core"
    if "pve-toolkit-sriov" in text:
        return True, "Standalone SR-IOV UI integration"
    return False, str(path)


def _list_detail(values: list[str]) -> str:
    return "OK" if not values else "Missing: " + ", ".join(values)


def _conflict_detail(items: list[dict]) -> str:
    if not items:
        return "Firmware matches current runtime capacity"
    return "; ".join(
        str(item.get("firmware_reboot_reason") or "mismatch") for item in items
    )


def _drift_detail(items: list[dict]) -> str:
    """Summarize desired/runtime drift without hiding individual PF failures."""
    if not items:
        return "No persisted VF count/MAC drift observed"
    return "; ".join(str(item.get("message") or "runtime drift") for item in items)


def _add(
    checks: list[dict], check_id: str, name: str, ok: bool, detail: str,
    level: str | None = None,
) -> None:
    """Append one health item with an optional warning severity."""
    checks.append({
        "id": check_id, "name": name, "ok": bool(ok), "detail": detail,
        "level": level or ("ok" if ok else "error"),
    })
