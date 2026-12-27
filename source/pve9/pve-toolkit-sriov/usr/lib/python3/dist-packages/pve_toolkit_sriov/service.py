"""
Reader for boot scripts left by the earlier per-interface services.

Earlier releases wrote one script per network interface:

  /usr/local/sbin/setup-sriov-<iface>.sh

The toolkit no longer writes or removes these scripts. It only reads the
VF count and the MAC prefix from them, so that existing settings are kept.
"""

import re
from pathlib import Path

from .constants import PVETK_SRIOV_SCRIPT_DIR
from .validation import validate_interface_name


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


def _script_path(iface: str) -> Path:
    """Return the full path for the boot script of a given interface."""
    validate_interface_name(iface)
    return Path(PVETK_SRIOV_SCRIPT_DIR) / f"setup-sriov-{iface}.sh"
