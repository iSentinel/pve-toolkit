"""Firmware inventory/update helpers for Mellanox/NVIDIA adapters."""

from .writer_lock import mutating, guard_write

import re
import shutil
from dataclasses import dataclass

from loguru import logger

from .system import CommandError, run
from .reboot_state import mark_reboot_required


@dataclass(frozen=True)
class FirmwareStatus:
    """Firmware versions reported for one NVIDIA network device."""

    device: str
    device_type: str
    current: str
    available: str
    update_required: bool


def firmware_manager() -> str | None:
    """Return the best installed online firmware manager."""
    for command in ("mstfwmanager", "mlxfwmanager", "mlxup"):
        if shutil.which(command):
            return command
    return None


def firmware_tool_info() -> dict:
    """Return tool selection and online-update capability for the UI."""
    manager = firmware_manager()
    return {
        "tool": manager or ("mstflint" if shutil.which("mstflint") else "none"),
        "online_update": bool(manager),
        "mlxup_installer": True,
    }


def query_firmware_status() -> list[FirmwareStatus]:
    """Return read-only firmware information using the best available tool."""
    manager = firmware_manager()
    if manager:
        args = [manager, "--query"]
        logger.info("Checking adapter firmware with {}.", " ".join(args))
        return parse_firmware_query(run(args).stdout)
    logger.info("Online firmware manager unavailable; using mstflint local query.")
    return _query_with_mstflint()


@mutating
def update_firmware_online() -> dict:
    """Update matching NVIDIA adapter firmware from the online catalog."""
    manager = firmware_manager()
    if not manager:
        raise CommandError("No mstfwmanager/mlxfwmanager/mlxup utility is installed")
    args = [manager, "--online", "-u", "-y"]
    logger.warning("Starting online adapter firmware update with {}.", manager)
    guard_write()
    result = run(args, timeout=1800)
    from .hardware_cache import hardware_cache
    from .vf_cache import vf_cache
    hardware_cache.invalidate()
    vf_cache.invalidate()
    mark_reboot_required("Adapter firmware was updated online.", "firmware-update")
    return {
        "tool": manager,
        "reboot_required": True,
        "output": result.stdout.strip()[-12000:],
    }


@mutating
def install_mlxup() -> dict:
    """Run the packaged mlxup installer and report the selected tool."""
    guard_write()
    result = run(["/usr/lib/pve-toolkit-sriov/install-mlxup.sh"], timeout=90)
    return {
        "installed": bool(shutil.which("mlxup")),
        "tool": firmware_manager() or "none",
        "output": result.stdout.strip()[-4000:],
    }


def _query_with_mstflint() -> list[FirmwareStatus]:
    """Query current firmware locally when no firmware manager is installed."""
    if not shutil.which("mstflint"):
        raise CommandError("Neither firmware manager nor mstflint is installed")
    from .discovery import find_mellanox_pf_addresses
    from .mellanox import card_id_for_pci, firmware_management_pci
    statuses = []
    seen = set()
    for pci in find_mellanox_pf_addresses():
        card_id = card_id_for_pci(pci)
        if card_id in seen:
            continue
        seen.add(card_id)
        status = _query_one_with_mstflint(firmware_management_pci(pci))
        if status:
            statuses.append(status)
    return statuses


def _query_one_with_mstflint(pci: str) -> FirmwareStatus | None:
    """Return current firmware for one PCI function using mstflint."""
    result = run(["mstflint", "-d", pci, "q", "full"], check=False)
    if result.returncode != 0:
        logger.warning("mstflint query failed for {}: {}", pci, result.stderr.strip())
        return None
    current = _mstflint_field(result.stdout, "FW Version(Running)")
    current = current or _mstflint_field(result.stdout, "FW Version")
    if not current:
        return None
    return FirmwareStatus(
        device=pci, device_type="Mellanox/NVIDIA", current=current,
        available="not checked", update_required=False,
    )


def _mstflint_field(output: str, name: str) -> str:
    """Return one ``mstflint q`` field value."""
    match = re.search(rf"^\s*{re.escape(name)}:\s*(.*?)\s*$", output,
                      flags=re.MULTILINE)
    return match.group(1) if match else ""


def parse_firmware_query(output: str) -> list[FirmwareStatus]:
    """Parse mstfwmanager/mlxfwmanager/mlxup text into device records."""
    statuses = []
    blocks = re.split(r"(?=^\s*Device\s+#\d+:)", output, flags=re.MULTILINE)
    for block in blocks:
        status = _parse_device_block(block)
        if status:
            statuses.append(status)
    return statuses


def _parse_device_block(block: str) -> FirmwareStatus | None:
    """Return one parsed device block, or ``None`` when it has no FW row."""
    versions = re.search(r"^\s*FW\s+(\S+)\s+(\S+)\s*$", block,
                         flags=re.MULTILINE)
    if not versions:
        return None
    status = _field(block, "Status")
    return FirmwareStatus(
        device=_field(block, "PCI Device Name") or "unknown",
        device_type=_field(block, "Device Type") or "unknown",
        current=versions.group(1), available=versions.group(2),
        update_required="update" in status.casefold(),
    )


def _field(block: str, name: str) -> str:
    """Return a named value from one firmware-manager text block."""
    match = re.search(rf"^\s*{re.escape(name)}:\s*(.*?)\s*$", block,
                      flags=re.MULTILINE)
    return match.group(1) if match else ""


def log_firmware_status() -> None:
    """Query firmware and write a concise summary through Loguru."""
    try:
        statuses = query_firmware_status()
    except CommandError as exc:
        logger.warning("Could not check adapter firmware: {}", exc)
        return
    if not statuses:
        logger.warning("Firmware tools did not report any firmware versions.")
        return
    for status in statuses:
        logger.info("Firmware {}: {} -> {}", status.device, status.current,
                    status.available)
