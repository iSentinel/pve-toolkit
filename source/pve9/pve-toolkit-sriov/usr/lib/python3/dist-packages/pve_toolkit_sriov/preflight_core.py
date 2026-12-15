"""Headless preflight inspection and repair for API/automation use."""

from .writer_lock import mutating, guard_write, require_execution_scope

from dataclasses import asdict
from pathlib import Path

from loguru import logger

from .audit import write_event
from .boot_config import (
    apply_recommended_iommu,
    apply_safe_boot_fixes,
    inspect_boot_config,
)
from .constants import (
    APT_INSTALL_COMMAND, APT_INSTALL_TIMEOUT, IOMMU_PARAMS, MODULES_FILE,
    RECOMMENDED_PACKAGES, REQUIRED_MODULES, REQUIRED_PACKAGES,
)
from .firmware_status import firmware_tool_info, query_firmware_status
from .models import PreflightReport
from .reboot_state import mark_reboot_required
from .system import CommandError, run


def detect_cpu_vendor() -> str:
    """Return intel, amd, or unknown from /proc/cpuinfo."""
    cpuinfo = Path("/proc/cpuinfo").read_text(encoding="utf-8")
    if "GenuineIntel" in cpuinfo:
        return "intel"
    if "AuthenticAMD" in cpuinfo:
        return "amd"
    return "unknown"


def find_missing_packages() -> list[str]:
    """Return missing packages required for base SR-IOV configuration."""
    return _missing_packages(REQUIRED_PACKAGES)


def _missing_packages(packages: list[str]) -> list[str]:
    """Return missing package names from one bounded dpkg-query call."""
    if not packages:
        return []
    fmt = "${binary:Package}\t${Status}\n"
    result = run(["dpkg-query", "-W", f"-f={fmt}", *packages], check=False)
    installed = set()
    for line in result.stdout.splitlines():
        package, sep, status = line.partition("\t")
        if sep and "install ok installed" in status:
            installed.add(package.split(":", 1)[0])
    return [package for package in packages if package not in installed]


def find_missing_recommended_packages() -> list[str]:
    """Return missing optional fabric and diagnostic packages."""
    return _missing_packages(RECOMMENDED_PACKAGES)


def find_missing_iommu_params(vendor: str) -> list[str]:
    """Return required IOMMU command-line parameters not active now."""
    if vendor not in IOMMU_PARAMS:
        return []
    cmdline = Path("/proc/cmdline").read_text(encoding="utf-8").split()
    return [value for value in IOMMU_PARAMS[vendor] if value not in cmdline]


def find_missing_modules() -> list[str]:
    """Return persistent kernel modules missing from /etc/modules."""
    path = Path(MODULES_FILE)
    if not path.exists():
        return list(REQUIRED_MODULES)
    existing = _read_module_names(path)
    return [name for name in REQUIRED_MODULES if name not in existing]


def inspect_preflight(*, include_firmware: bool = True) -> PreflightReport:
    """Collect readiness data without changing the host or prompting."""
    vendor = detect_cpu_vendor()
    packages = find_missing_packages()
    recommended = find_missing_recommended_packages()
    iommu = find_missing_iommu_params(vendor)
    modules = find_missing_modules()
    firmware, fw_error = _firmware_report() if include_firmware else ([], None)
    tool = firmware_tool_info()
    boot = inspect_boot_config(vendor).to_dict()
    ready = not packages and not iommu and not modules
    return PreflightReport(
        ready=ready,
        cpu_vendor=vendor,
        missing_packages=packages,
        missing_recommended_packages=recommended,
        missing_iommu_params=iommu,
        missing_modules=modules,
        boot=boot,
        firmware_query_error=fw_error,
        firmware=firmware,
        firmware_tool=tool["tool"],
        firmware_update_supported=tool["online_update"],
    )


@mutating
def install_missing_packages(packages: list[str]) -> None:
    """Install only packages from the project allow-list."""
    invalid = sorted(set(packages) - set(REQUIRED_PACKAGES))
    if invalid:
        raise ValueError(f"Unsupported packages requested: {', '.join(invalid)}")
    if packages:
        guard_write()
        run([*APT_INSTALL_COMMAND, *packages], timeout=APT_INSTALL_TIMEOUT)


def _firmware_report() -> tuple[list[dict], str | None]:
    """Return firmware query data without making it a readiness blocker."""
    try:
        return [asdict(item) for item in query_firmware_status()], None
    except CommandError as exc:
        logger.warning("Firmware inventory unavailable: {}", exc)
        return [], str(exc)


def _read_module_names(path: Path) -> set[str]:
    """Read active module names while ignoring comments and blank lines."""
    names = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        value = line.partition("#")[0].strip()
        if value:
            names.add(value)
    return names


@mutating
def apply_preflight_repairs(
    *,
    packages: bool = True,
    iommu: bool = True,
    modules: bool = True,
    boot_cleanup: bool = True,
    runtime_restore: bool = False,
    execution_guard=None,
) -> dict:
    """Apply requested preflight repairs without prompts and report reboot need."""
    if runtime_restore is not False:
        raise RuntimeError("Preflight runtime restore requires a separate reviewed operation")
    if execution_guard is None:
        raise RuntimeError("Preflight repair requires a reviewed execution guard")
    require_execution_scope()
    guard = execution_guard
    guard()
    before = inspect_preflight()
    failed_checks = _failed_preflight_checks(before)
    _audit_failed_checks(failed_checks)
    changed = []
    if packages and before.missing_packages:
        guard()
        install_missing_packages(before.missing_packages)
        changed.append("packages")
    boot_fix, reboot_required = _repair_boot_requirements(
        before, changed, iommu, modules, boot_cleanup, guard
    )
    guard()
    restore = _restore_persisted_state(runtime_restore)
    if restore and restore.get("applied"):
        changed.append("runtime-restore")
    if reboot_required:
        mark_reboot_required(
            "Preflight changes require a host reboot.", "preflight"
        )
    return _repair_result(
        changed, reboot_required, failed_checks, boot_fix, restore
    )


def _audit_failed_checks(failed_checks: list[dict]) -> None:
    """Write explicit preflight failures to persistent diagnostics."""
    if not failed_checks:
        return
    write_event(
        "WARNING", "preflight.failed-checks",
        "Preflight repair started with failed checks",
        failed_checks=failed_checks,
    )


def _repair_boot_requirements(
    report, changed: list[str], iommu: bool, modules: bool, cleanup: bool,
    execution_guard=lambda: None,
) -> tuple[dict, bool]:
    """Apply safe boot/module changes and report whether reboot is required."""
    execution_guard()
    boot_fix = _apply_boot_cleanup(report, cleanup)
    reboot = bool(boot_fix["changed"])
    if boot_fix["changed"]:
        changed.append("boot-duplicates")
    if iommu and report.missing_iommu_params:
        execution_guard()
        _apply_iommu(report.cpu_vendor)
        changed.append("iommu")
        reboot = True
    elif modules and report.missing_modules:
        execution_guard()
        _apply_modules()
        changed.append("modules")
        reboot = True
    return boot_fix, reboot


def _repair_result(changed, reboot, checks, boot_fix, restore) -> dict:
    """Build a stable preflight repair result including runtime restore."""
    return {
        "changed": changed, "reboot_required": reboot,
        "failed_checks": checks, "boot_cleanup": boot_fix,
        "runtime_restore": restore,
        "ok": restore is None or restore.get("ok", True),
        "failed": [] if restore is None else restore.get("failed", []),
    }


def _restore_persisted_state(enabled: bool) -> dict | None:
    """Restore persisted VF runtime state with running-VM protection."""
    if not enabled:
        return None
    from .runtime import restore_all
    return restore_all(protect_running_vms=True)


def _apply_boot_cleanup(report: PreflightReport, enabled: bool) -> dict:
    """Apply only boot duplicate fixes advertised as safe by inspection."""
    boot = report.boot or {}
    if not enabled or not boot.get("safe_fix_available"):
        return {
            "changed": False, "reboot_required": False,
            "fixed_params": [], "unresolved_params": [],
        }
    return apply_safe_boot_fixes(report.cpu_vendor)


def _failed_preflight_checks(report: PreflightReport) -> list[dict]:
    """Describe failed readiness checks for audit and support diagnostics."""
    checks = []
    for check_id, values in (
        ("packages", report.missing_packages),
        ("iommu", report.missing_iommu_params),
        ("modules", report.missing_modules),
    ):
        if values:
            checks.append({
                "id": check_id,
                "message": "Missing: " + ", ".join(values),
            })
    return checks

def _apply_iommu(vendor: str) -> None:
    """Persist recommended IOMMU parameters using the detected boot loader."""
    apply_recommended_iommu(vendor)
    _ensure_modules()
    guard_write()
    run(["update-initramfs", "-u", "-k", "all"])

def _apply_modules() -> None:
    """Persist required modules and rebuild initramfs."""
    _ensure_modules()
    guard_write()
    run(["update-initramfs", "-u", "-k", "all"])


def _ensure_modules() -> None:
    """Append missing required modules to /etc/modules atomically."""
    from .system import atomic_write
    path = Path(MODULES_FILE)
    content = path.read_text(encoding="utf-8") if path.exists() else ""
    existing = _read_module_names(path) if path.exists() else set()
    missing = [name for name in REQUIRED_MODULES if name not in existing]
    if not missing:
        return
    updated = content.rstrip("\n")
    if updated:
        updated += "\n"
    updated += "\n".join(missing) + "\n"
    guard_write()
    atomic_write(path, updated)


def _add_kernel_parameters(content: str, parameters: list[str]) -> str:
    """Add missing values inside GRUB_CMDLINE_LINUX_DEFAULT quotes."""
    import re
    pattern = re.compile(
        r'^(GRUB_CMDLINE_LINUX_DEFAULT=")([^"]*)(")$',
        flags=re.MULTILINE,
    )
    match = pattern.search(content)
    if not match:
        raise ValueError("GRUB_CMDLINE_LINUX_DEFAULT was not found.")
    values = match.group(2).split()
    values.extend(item for item in parameters if item not in values)
    return pattern.sub(rf"\g<1>{' '.join(values)}\g<3>", content, count=1)
