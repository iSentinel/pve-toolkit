"""SR-IOV firmware configuration through Debian's mstconfig utility."""

from loguru import logger

from .mellanox import firmware_management_pci
from .system import run
from .writer_lock import mutating, guard_write


def enable_sriov(pci: str, vf_count: int) -> None:
    """Enable SR-IOV and set firmware VF capacity non-interactively."""
    target = firmware_management_pci(pci)
    logger.info("Enabling SR-IOV firmware on {} with {} VFs", target, vf_count)
    _set(target, "SRIOV_EN=1", f"NUM_OF_VFS={vf_count}")


def disable_sriov(pci: str) -> None:
    """Disable SR-IOV in firmware for the physical adapter."""
    target = firmware_management_pci(pci)
    logger.info("Disabling SR-IOV firmware on {}", target)
    _set(target, "SRIOV_EN=0")


def update_num_of_vfs(pci: str, vf_count: int) -> None:
    """Keep SR-IOV enabled and update firmware VF capacity."""
    target = firmware_management_pci(pci)
    logger.info("Updating firmware NUM_OF_VFS={} on {}", vf_count, target)
    _set(target, "SRIOV_EN=1", f"NUM_OF_VFS={vf_count}")


@mutating
def _set(pci: str, *parameters: str) -> None:
    """Run one confirmed mstconfig mutation against the canonical BDF."""
    guard_write()
    run(["mstconfig", "-y", "-d", pci, "set", *parameters])
