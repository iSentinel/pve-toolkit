"""
Systemd service and boot script generator.

For each network interface the script creates two files:

  /usr/local/sbin/setup-sriov-<iface>.sh
      Shell script that writes VF count to sysfs and assigns MAC addresses.
      Run on every boot by the systemd service below.

  /etc/systemd/system/setup-sriov-<iface>.service
      Systemd service unit that runs the shell script after the network
      interface appears in udev.
"""

import re
from dataclasses import dataclass
from pathlib import Path

from loguru import logger

from .constants import PVETK_SRIOV_SCRIPT_DIR, SYSTEMD_DIR
from .system import atomic_write, run
from .validation import validate_interface_name, validate_vf_count


@dataclass
class ServiceConfig:
    """All parameters needed to generate the boot script and service."""

    iface: str        # Network interface name, e.g. "ens1f0np0"
    vf_count: int     # Number of VFs to create on boot
    mac_prefix: str   # 5-octet MAC prefix for VF address assignment
    reset_vfs: bool   # Whether to reset existing VFs to 0 before applying


# ---------------------------------------------------------------------------
# File templates
# ---------------------------------------------------------------------------

# The boot script is a bash script with all parameters baked in.
# Double braces {{ }} produce literal { } in the final file.
_BOOT_SCRIPT_TEMPLATE = """\
#!/usr/bin/env bash
set -euo pipefail

PF="{iface}"
VF_COUNT="{vf_count}"
MAC_PREFIX="{mac_prefix}"
RESET_VFS="{reset_vfs}"

SYSFS="/sys/class/net/${{PF}}/device/sriov_numvfs"
TOTALVFS="/sys/class/net/${{PF}}/device/sriov_totalvfs"

log() {{ echo "[sriov-${{PF}}] $*"; }}

if [[ ! -e "$SYSFS" ]]; then
    log "ERROR: SR-IOV sysfs path not found: $SYSFS"
    exit 1
fi

if [[ -e "$TOTALVFS" ]]; then
    MAX_VFS="$(cat "$TOTALVFS")"
    if [[ "$VF_COUNT" -gt "$MAX_VFS" ]]; then
        log "ERROR: Requested $VF_COUNT VFs, but PF supports only $MAX_VFS"
        exit 1
    fi
fi

log "Configuring SR-IOV for PF: $PF"
log "Requested VFs: $VF_COUNT"

CURRENT_VFS="$(cat "$SYSFS")"
log "Current VFs: $CURRENT_VFS"

if [[ "$RESET_VFS" -eq 1 && "$CURRENT_VFS" -ne 0 ]]; then
    log "Resetting existing VFs to 0"
    echo 0 > "$SYSFS"
fi

if [[ "$CURRENT_VFS" -ne "$VF_COUNT" || "$RESET_VFS" -eq 1 ]]; then
    log "Setting VF count to $VF_COUNT"
    echo "$VF_COUNT" > "$SYSFS"
else
    log "VF count is already correct"
fi

# Wait for VF devices to appear in sysfs before assigning MACs.
udevadm settle

ip link set "$PF" up

if [[ "$VF_COUNT" -gt 0 ]]; then
    for i in $(seq 0 $((VF_COUNT - 1))); do
        vf_mac=$(printf "%s:%02x" "$MAC_PREFIX" "$i")
        log "Setting VF $i MAC $vf_mac"
        ip link set "$PF" vf "$i" mac "$vf_mac"
    done
fi

log "Final PF status:"
ip link show "$PF"

log "SR-IOV setup completed successfully"
"""

_SERVICE_TEMPLATE = """\
[Unit]
Description=Configure SR-IOV VFs for {iface}
After=sys-subsystem-net-devices-{iface}.device
Requires=sys-subsystem-net-devices-{iface}.device
Before=network-pre.target
Wants=network-pre.target

[Service]
Type=oneshot
ExecStart={script_path}
RemainAfterExit=yes
[Install]
WantedBy=multi-user.target
"""


# ---------------------------------------------------------------------------
# Read values from existing service scripts
# ---------------------------------------------------------------------------

def read_existing_vf_count(iface: str) -> int | None:
    """
    Read the VF_COUNT value from an already-generated boot script.

    Args:
        iface: Interface name, e.g. "ens1f0np0".

    Returns:
        VF count as an integer, or None if the script does not exist
        or the value cannot be parsed.
    """
    value = _read_script_variable(iface, "VF_COUNT")
    try:
        return int(value) if value else None
    except ValueError:
        return None


def read_existing_mac_prefix(iface: str) -> str | None:
    """
    Read the MAC_PREFIX value from an already-generated boot script.

    Args:
        iface: Interface name, e.g. "ens1f0np0".

    Returns:
        MAC prefix string, or None if the script does not exist.
    """
    return _read_script_variable(iface, "MAC_PREFIX")


def _read_script_variable(iface: str, variable: str) -> str | None:
    """
    Read a shell variable assignment from an existing boot script.

    Looks for a line of the form:  VARIABLE="value"

    Uses a regex to extract the value safely, even if the value itself
    contains a double-quote character.

    Args:
        iface:    Interface name used to locate the script file.
        variable: Variable name to find, e.g. "VF_COUNT".

    Returns:
        The value string (without quotes), or None if not found.
    """
    script = _script_path(iface)
    if not script.exists():
        return None
    # Match lines like:  VF_COUNT="16"
    pattern = re.compile(rf'^{re.escape(variable)}="([^"]*)"')
    for line in script.read_text().splitlines():
        match = pattern.match(line)
        if match:
            return match.group(1)
    return None


# ---------------------------------------------------------------------------
# File generation
# ---------------------------------------------------------------------------

def create_service(config: ServiceConfig) -> None:
    """Retain existing service files; legacy generation is retired."""
    raise RuntimeError("Legacy SR-IOV service mutation is retired")


def remove_service(iface: str) -> None:
    """Retain existing service files; legacy generation is retired."""
    raise RuntimeError("Legacy SR-IOV service mutation is retired")


def _validate_config(config: ServiceConfig) -> None:
    """Check every value before inserting it into a generated file."""
    validate_interface_name(config.iface)
    validate_vf_count(config.vf_count)
    if not re.fullmatch(r"(?:[0-9a-f]{2}:){4}[0-9a-f]{2}", config.mac_prefix):
        raise ValueError("MAC prefix must contain five lowercase octets.")


def _write_boot_script(config: ServiceConfig, path: Path) -> None:
    """Write the bash boot script with baked-in parameters."""
    content = _BOOT_SCRIPT_TEMPLATE.format(
        iface=config.iface,
        vf_count=config.vf_count,
        mac_prefix=config.mac_prefix,
        reset_vfs=int(config.reset_vfs),
    )
    logger.info("Writing boot script: {}", path)
    atomic_write(path, content, mode=0o755)


def _write_service_file(
    config: ServiceConfig,
    script_path: Path,
    service_path: Path,
) -> None:
    """Write the systemd service unit file."""
    content = _SERVICE_TEMPLATE.format(
        iface=config.iface,
        script_path=script_path,
    )
    logger.info("Writing service file: {}", service_path)
    atomic_write(service_path, content)


def _reload_and_start(iface: str) -> None:
    """Reload systemd, enable and restart the service for this interface."""
    name = f"setup-sriov-{iface}.service"
    run(["systemctl", "daemon-reload"])
    run(["systemctl", "enable", name])
    run(["systemctl", "restart", name])


def _script_path(iface: str) -> Path:
    """Return the full path for the boot script of a given interface."""
    validate_interface_name(iface)
    return Path(PVETK_SRIOV_SCRIPT_DIR) / f"setup-sriov-{iface}.sh"


def _service_path(iface: str) -> Path:
    """Return the full path for the service file of a given interface."""
    validate_interface_name(iface)
    return Path(SYSTEMD_DIR) / f"setup-sriov-{iface}.service"
