"""
Mellanox adapter discovery.

Finds Physical Functions (PFs) by scanning lspci output and sysfs.
Virtual Functions (VFs) are excluded: they always have a 'physfn' symlink
in sysfs pointing to their parent PF.  PFs do not have this symlink.
"""

from dataclasses import dataclass, field
from pathlib import Path

from loguru import logger

from .constants import (
    SYSFS_PCI_NET,
    SYSFS_PCI_PHYSFN,
    SYSFS_NET_DEVICE,
    SYSFS_NUMVFS,
    SYSFS_TOTALVFS,
)
from .system import run, path_is_symlink, read_sysfs, CommandError


@dataclass
class AdapterInfo:
    """Holds all discovered information about one physical network adapter."""

    pci: str                       # PCI address, e.g. "af:00.0"
    description: str               # lspci one-line description
    netdevs: list[str]             # netdev names, e.g. ["ens1f0np0"]
    sriov_en: str                  # firmware SRIOV_EN value
    num_of_vfs: str                # firmware NUM_OF_VFS value
    max_vfs: int | None            # hardware max from sriov_totalvfs
    current_vfs: int | None        # current VF count from sriov_numvfs
    existing_service_vfs: int | None = field(default=None)
    existing_mac_prefix: str | None = field(default=None)

    @property
    def iface(self) -> str | None:
        """First netdev interface name, or None when no interfaces exist."""
        return self.netdevs[0] if self.netdevs else None


def find_mellanox_pf_addresses() -> list[str]:
    """
    Return PCI addresses of Mellanox physical functions only.

    VFs are filtered out by checking for the absence of the sysfs
    'physfn' symlink, which is only present on VFs.

    Returns:
        List of PCI address strings, e.g. ["af:00.0", "af:00.1"].
    """
    try:
        result = run(["lspci"])
    except CommandError as exc:
        logger.error("lspci failed: {}", exc)
        return []

    addresses = []
    for line in result.stdout.splitlines():
        if "mellanox" not in line.lower():
            continue
        pci = line.split()[0]
        if not path_is_symlink(SYSFS_PCI_PHYSFN.format(pci=pci)):
            addresses.append(pci)
            logger.debug("Found Mellanox PF: {}", pci)

    return addresses


def get_pci_description(pci: str) -> str:
    """
    Return the one-line lspci description for a PCI address.

    Args:
        pci: PCI address, e.g. "af:00.0".

    Returns:
        Description string, or empty string on failure.
    """
    try:
        result = run(["lspci", "-s", pci])
        return result.stdout.strip()
    except CommandError:
        return ""


def get_netdevs(pci: str) -> list[str]:
    """
    Return netdev interface names for a PCI address.

    Reads the net/ subdirectory of the PCI device in sysfs.

    Args:
        pci: PCI address, e.g. "af:00.0".

    Returns:
        List of interface names, e.g. ["ens1f0np0"], or empty list.
    """
    net_path = Path(SYSFS_PCI_NET.format(pci=pci))
    if not net_path.is_dir():
        return []
    return [p.name for p in net_path.iterdir()]


def iface_to_pci(iface: str) -> str | None:
    """
    Resolve a netdev interface name to its PCI address.

    Follows the /sys/class/net/<iface>/device symlink and extracts
    the PCI address from the resolved path.

    Args:
        iface: Interface name, e.g. "ens1f0np0".

    Returns:
        PCI address string (e.g. "af:00.0"), or None if not resolvable.
    """
    device_link = Path(SYSFS_NET_DEVICE.format(iface=iface))
    if not device_link.is_symlink():
        return None
    # Resolved name looks like "0000:af:00.0"; strip the domain prefix.
    return device_link.resolve().name.removeprefix("0000:")


def get_sriov_limits(iface: str) -> tuple[int | None, int | None]:
    """
    Read the current and maximum VF counts from sysfs for an interface.

    Args:
        iface: Interface name, e.g. "ens1f0np0".

    Returns:
        Tuple of (current_vfs, max_vfs). Each is None if missing.
    """
    current = read_sysfs(SYSFS_NUMVFS.format(iface=iface))
    maximum = read_sysfs(SYSFS_TOTALVFS.format(iface=iface))
    return (
        int(current) if current is not None else None,
        int(maximum) if maximum is not None else None,
    )
