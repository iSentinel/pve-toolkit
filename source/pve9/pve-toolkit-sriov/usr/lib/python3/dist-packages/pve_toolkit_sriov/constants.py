"""
Project-wide constants.

All fixed values used across modules are defined here.
To add support for a new package or module, just append to the list below.
"""

# Packages required on the system before the script can run.
REQUIRED_PACKAGES: list[str] = [
    "mstflint",
]

# Command used to install missing packages. The lock timeout makes apt-get
# wait up to 10 minutes while another package operation still holds the
# dpkg lock (for example the background service refresh that runs right
# after a Toolkit install), instead of failing at once.
APT_LOCK_TIMEOUT: int = 600
APT_INSTALL_COMMAND: list[str] = [
    "apt-get", "-o", f"DPkg::Lock::Timeout={APT_LOCK_TIMEOUT}",
    "install", "-y",
]
# Whole time allowed for one install command: the lock wait above plus
# up to 10 minutes for the download and the install itself.
APT_INSTALL_TIMEOUT: int = APT_LOCK_TIMEOUT + 600

# Useful diagnostics that are not required for base SR-IOV configuration.
RECOMMENDED_PACKAGES: list[str] = [
    "rdma-core", "rdmacm-utils", "infiniband-diags", "ibutils",
    "ibverbs-providers", "perftest", "nvme-cli", "lshw",
]

# Kernel modules that must be listed in /etc/modules for SR-IOV to work.
REQUIRED_MODULES: list[str] = [
    "vfio",
    "vfio_iommu_type1",
    "vfio_pci",
    "nvme_tcp",
    "nvme_rdma",
]

# GRUB configuration file path.
GRUB_CONFIG_FILE: str = "/etc/default/grub"

# Kernel modules list file path.
MODULES_FILE: str = "/etc/modules"

# Directory where the per-interface boot scripts are stored.
PVETK_SRIOV_SCRIPT_DIR: str = "/usr/local/sbin"

# Directory where systemd service files are stored.
SYSTEMD_DIR: str = "/etc/systemd/system"

# Default number of VFs to create when the user provides no input.
DEFAULT_VF_COUNT: int = 16

# Maximum VF index that fits in one MAC address octet (0x00–0xFF).
MAX_VF_COUNT: int = 255

# IOMMU kernel parameters required per CPU vendor.
IOMMU_PARAMS: dict[str, list[str]] = {
    "intel": ["intel_iommu=on", "iommu=pt"],
    "amd":   ["iommu=pt"],
}

# Strings returned by mstconfig that mean SR-IOV is enabled.
PVETK_SRIOV_ENABLED_VALUES: set[str] = {"True(1)", "1"}

# ---- sysfs path templates --------------------------------------------------
# Centralised here so all modules build paths the same way.

# PCI device directory for a given PCI address (e.g. "af:00.0").
SYSFS_PCI_DEV: str = "/sys/bus/pci/devices/0000:{pci}"

# Network interfaces exposed by a PCI device.
SYSFS_PCI_NET: str = "/sys/bus/pci/devices/0000:{pci}/net"

# Symlink present on VFs pointing to their parent PF.  PFs do not have it.
SYSFS_PCI_PHYSFN: str = "/sys/bus/pci/devices/0000:{pci}/physfn"

# Symlink from interface name to its PCI device directory.
SYSFS_NET_DEVICE: str = "/sys/class/net/{iface}/device"

# Current active VF count for an interface (writable).
SYSFS_NUMVFS: str = "/sys/class/net/{iface}/device/sriov_numvfs"

# Maximum VFs the hardware supports (read-only).
SYSFS_TOTALVFS: str = "/sys/class/net/{iface}/device/sriov_totalvfs"

# ---- mstconfig command fragments -------------------------------------------
# Used in workflow.py to build command previews shown to the user.

MSTCFG_ENABLE: str = (
    "mstconfig -y -d {pci} set SRIOV_EN=1 NUM_OF_VFS={vf_count}"
)
MSTCFG_DISABLE: str = "mstconfig -y -d {pci} set SRIOV_EN=0"

# Reboot warning shown whenever firmware is changed.
REBOOT_WARNING: str = (
    "Firmware changes require a reboot. "
    "Re-run this script after rebooting."
)

# ---- MAC address bit masks ------------------------------------------------
# Used when generating a locally-administered unicast MAC prefix.
# 0xFC clears the two lowest bits of the first octet.
# 0x02 sets bit 1 (locally administered).
# Together they ensure the address is unicast and locally administered.
MAC_LOCALLY_ADMIN_MASK: int = 0xFC   # clears multicast and global bits
MAC_LOCAL_BIT: int = 0x02            # marks address as locally administered

# ---- UI layout constants --------------------------------------------------
# Width (in characters) of the left column in the adapter info table.
ADAPTER_TABLE_LABEL_WIDTH: int = 24

# Number of random octets after the fixed first octet in a MAC prefix.
# A MAC prefix has 5 octets total; the first is generated with bit masks,
# so 4 random ones follow.
MAC_PREFIX_RANDOM_OCTETS: int = 4
