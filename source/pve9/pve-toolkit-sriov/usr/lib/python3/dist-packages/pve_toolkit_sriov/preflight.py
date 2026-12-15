"""
Preflight system checks.

Verifies that the host is ready to run SR-IOV setup:
  1. Required packages are installed.
  2. IOMMU is enabled in the kernel command line.
  3. Required kernel modules are listed in /etc/modules.

Each check offers to fix the problem automatically.
GRUB and module changes require a reboot — the caller handles
the SystemNeedsReboot exception.
"""

import re
from pathlib import Path

from loguru import logger

from .boot_config import apply_recommended_iommu, inspect_boot_config
from .constants import (
    APT_INSTALL_COMMAND,
    APT_INSTALL_TIMEOUT,
    GRUB_CONFIG_FILE,
    IOMMU_PARAMS,
    MODULES_FILE,
    REQUIRED_MODULES,
    REQUIRED_PACKAGES,
)
from .firmware_status import log_firmware_status
from .system import atomic_write, run
from .ui import confirm


class SystemNeedsReboot(Exception):
    """Raised when a change requires a reboot before
    the script can continue."""


class PreflightError(Exception):
    """Raised when a requirement cannot be met
    and the user declined to fix it."""


# ---------------------------------------------------------------------------
# Package check
# ---------------------------------------------------------------------------

def check_packages() -> None:
    """
    Verify that all required system packages are installed.

    Offers to install missing packages via apt-get.

    Raises:
        PreflightError: If packages are missing and the user declined.
    """
    missing = _find_missing_packages()
    if not missing:
        logger.info("All required packages are installed.")
        return

    logger.warning("Missing packages: {}", ", ".join(missing))
    if confirm(f"Install {len(missing)} missing package(s) now?"):
        run(APT_INSTALL_COMMAND + missing, timeout=APT_INSTALL_TIMEOUT)
        logger.success("Packages installed.")
    else:
        raise PreflightError(
            "Required packages are missing. Install manually:\n"
            f"  {' '.join(APT_INSTALL_COMMAND + missing)}"
        )


def _find_missing_packages() -> list[str]:
    """Return packages from REQUIRED_PACKAGES that are not installed."""
    missing = []
    for pkg in REQUIRED_PACKAGES:
        result = run(
            ["dpkg-query", "-W", "-f=${Status}", pkg],
            check=False,
        )
        if "install ok installed" not in result.stdout:
            missing.append(pkg)
    return missing


# ---------------------------------------------------------------------------
# IOMMU check
# ---------------------------------------------------------------------------

def check_iommu() -> None:
    """
    Verify that IOMMU kernel parameters are present in /proc/cmdline.

    Detects the CPU vendor (Intel or AMD) and checks for the required
    parameters. Offers to apply the detected Proxmox boot-loader changes automatically.

    Raises:
        PreflightError:    If the user declined to fix the configuration.
        SystemNeedsReboot: If GRUB was updated and a reboot is needed.
    """
    vendor = _detect_cpu_vendor()
    if vendor == "unknown":
        logger.warning(
            "Unknown CPU vendor — cannot verify IOMMU parameters."
        )
        return

    cmdline = Path("/proc/cmdline").read_text()
    missing = [
        p for p in IOMMU_PARAMS[vendor] if p not in cmdline
    ]
    if not missing:
        logger.info("IOMMU kernel parameters are present.")
        return

    logger.warning("Missing IOMMU parameters: {}", ", ".join(missing))
    _print_iommu_instructions(vendor)

    if confirm("Apply boot-loader and module changes automatically now?"):
        _apply_grub_config(vendor)
        raise SystemNeedsReboot(
            "Boot configuration updated. Please reboot and re-run this script."
        )
    raise PreflightError(
        "IOMMU is required for SR-IOV. Configure it manually and re-run."
    )


def _detect_cpu_vendor() -> str:
    """Return 'intel', 'amd', or 'unknown' based on /proc/cpuinfo."""
    cpuinfo = Path("/proc/cpuinfo").read_text()
    if "GenuineIntel" in cpuinfo:
        return "intel"
    if "AuthenticAMD" in cpuinfo:
        return "amd"
    return "unknown"


def _print_iommu_instructions(vendor: str) -> None:
    """Print boot-loader-aware manual IOMMU setup instructions."""
    params = " ".join(IOMMU_PARAMS[vendor])
    state = inspect_boot_config(vendor)
    logger.info("To enable IOMMU support:")
    logger.info("  1. Enable IOMMU/VT-d in BIOS/UEFI settings.")
    if state.bootloader == "proxmox-boot-tool":
        logger.info("  2. Add to /etc/kernel/cmdline: {}", params)
        logger.info("  3. Run: proxmox-boot-tool refresh")
    else:
        logger.info("  2. Add to GRUB_CMDLINE_LINUX_DEFAULT: {}", params)
        logger.info("  3. Run: update-grub")
    logger.info("  4. Add to /etc/modules: {}", ", ".join(REQUIRED_MODULES))
    logger.info("  5. Run: update-initramfs -u -k all && reboot")


def _apply_grub_config(vendor: str) -> None:
    """Apply recommended IOMMU values using the detected Proxmox boot loader."""
    result = apply_recommended_iommu(vendor)
    if result.get("changed"):
        logger.info("Updated boot configuration; backup: {}", result.get("backup"))
    _ensure_modules_in_file()
    _update_initramfs()

def _add_kernel_parameters(content: str, parameters: list[str]) -> str:
    """Add missing values inside ``GRUB_CMDLINE_LINUX_DEFAULT``.

    Args:
        content: Complete text from ``/etc/default/grub``.
        parameters: Kernel parameters required by the current CPU.

    Returns:
        Updated file content.

    Raises:
        PreflightError: If the expected GRUB setting is absent.
    """
    pattern = re.compile(
        r'^(GRUB_CMDLINE_LINUX_DEFAULT=")([^"]*)(")$',
        flags=re.MULTILINE,
    )
    match = pattern.search(content)
    if not match:
        raise PreflightError(
            f"Could not find GRUB_CMDLINE_LINUX_DEFAULT in {GRUB_CONFIG_FILE}."
        )
    current = match.group(2).split()
    missing = [value for value in parameters if value not in current]
    if not missing:
        return content
    value = " ".join(current + missing)
    return pattern.sub(rf"\g<1>{value}\g<3>", content, count=1)


def _write_backup(path: Path, content: str) -> None:
    """Save the original configuration before changing it.

    The backup is replaced on each successful run so it always describes the
    state immediately before the latest change.
    """
    backup = path.with_suffix(path.suffix + ".pve-toolkit-sriov.bak")
    atomic_write(backup, content)
    logger.info("Saved configuration backup: {}", backup)


def _update_initramfs() -> None:
    """Rebuild the initial RAM filesystem to include new modules."""
    run(["update-initramfs", "-u", "-k", "all"])


# ---------------------------------------------------------------------------
# Kernel modules check
# ---------------------------------------------------------------------------

def check_modules() -> None:
    """
    Verify that all required kernel modules are listed in /etc/modules.

    Offers to add missing modules and update initramfs automatically.

    Raises:
        PreflightError:    If the user declined to add missing modules.
        SystemNeedsReboot: If modules were added and a reboot is needed.
    """
    missing = _find_missing_modules()
    if not missing:
        logger.info("All required kernel modules are in /etc/modules.")
        return

    logger.warning(
        "Missing modules in /etc/modules: {}", ", ".join(missing)
    )
    if confirm(
        "Add missing modules to /etc/modules and update initramfs?"
    ):
        _ensure_modules_in_file()
        _update_initramfs()
        raise SystemNeedsReboot(
            "Kernel modules added. Please reboot and re-run this script."
        )
    raise PreflightError(
        "Required modules are missing. Add them to /etc/modules and reboot."
    )


def _find_missing_modules() -> list[str]:
    """Return modules from REQUIRED_MODULES not present in /etc/modules."""
    existing = _read_module_names(Path(MODULES_FILE))
    return [m for m in REQUIRED_MODULES if m not in existing]


def _ensure_modules_in_file() -> None:
    """Append any missing required modules to /etc/modules."""
    modules_file = Path(MODULES_FILE)
    # Read the file once into a variable to avoid reading it twice.
    current_content = modules_file.read_text(encoding="utf-8")
    existing = _read_module_names(modules_file)
    to_add = [m for m in REQUIRED_MODULES if m not in existing]
    if to_add:
        atomic_write(
            modules_file,
            current_content.rstrip("\n")
            + "\n"
            + "\n".join(to_add)
            + "\n"
        )
        for module in to_add:
            logger.info("Added module to /etc/modules: {}", module)


def _read_module_names(path: Path) -> set[str]:
    """Read active module names while ignoring comments and blank lines."""
    names = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        value = line.partition("#")[0].strip()
        if value:
            names.add(value)
    return names


# ---------------------------------------------------------------------------
# Combined entry point
# ---------------------------------------------------------------------------

def run_all_checks() -> None:
    """
    Run all preflight checks in order.

    Raises:
        PreflightError:    On unrecoverable missing requirement.
        SystemNeedsReboot: When a fix was applied that requires a reboot.
    """
    logger.info("=== Running preflight checks ===")
    check_packages()
    log_firmware_status()
    check_iommu()
    check_modules()
    logger.success("=== Preflight checks passed ===")
