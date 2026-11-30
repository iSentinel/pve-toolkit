"""Validation helpers for values that reach files or system commands.

All external values are checked here. Keeping the rules in one module avoids
small differences between the command-line and interactive interfaces.
"""

import re
from pathlib import Path

from .constants import MAX_VF_COUNT, SYSFS_NET_DEVICE


_INTERFACE_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]{1,15}$")


class ValidationError(ValueError):
    """Raised when a requested adapter setting is unsafe or unsupported."""


def validate_interface_name(iface: str) -> str:
    """Return a safe Linux network interface name.

    Linux limits interface names to 15 visible characters. Restricting the
    character set also prevents a name from changing generated file paths or
    shell variable assignments.

    Args:
        iface: Interface name supplied by the user.

    Raises:
        ValidationError: If the name is empty, too long, or contains unsafe
            characters.
    """
    if not _INTERFACE_PATTERN.fullmatch(iface):
        raise ValidationError(
            f"Invalid interface name '{iface}'. Use 1 to 15 letters, "
            "numbers, dots, colons, underscores, or hyphens."
        )
    return iface


def require_physical_interface(iface: str) -> Path:
    """Return the interface device path after checking that it is a PCI PF.

    Args:
        iface: Previously validated Linux interface name.

    Raises:
        ValidationError: If the interface does not exist, has no PCI device,
            or is a Virtual Function.
    """
    validate_interface_name(iface)
    device = Path(SYSFS_NET_DEVICE.format(iface=iface))
    if not device.is_symlink():
        raise ValidationError(
            f"Interface '{iface}' does not have a PCI device."
        )
    if (device / "physfn").is_symlink():
        raise ValidationError(
            f"Interface '{iface}' is a Virtual Function, not a "
            "Physical Function."
        )
    return device


def validate_vf_count(vf_count: int, maximum: int | None = None) -> int:
    """Return a supported VF count.

    Args:
        vf_count: Requested number of Virtual Functions.
        maximum: Optional limit reported by the selected adapter.

    Raises:
        ValidationError: If the count is outside the supported range.
    """
    upper_limit = min(MAX_VF_COUNT, maximum or MAX_VF_COUNT)
    if not 0 <= vf_count <= upper_limit:
        raise ValidationError(
            f"VF count must be between 0 and {upper_limit}; "
            f"received {vf_count}."
        )
    return vf_count
