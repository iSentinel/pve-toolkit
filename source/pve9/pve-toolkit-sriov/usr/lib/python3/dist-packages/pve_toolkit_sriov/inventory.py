"""Read-only PF inventory used by the Proxmox UI and API."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .constants import PVETK_SRIOV_ENABLED_VALUES, SYSFS_PCI_DEV
from .discovery import (
    find_mellanox_pf_addresses,
    get_netdevs,
    get_pci_description,
    get_sriov_limits,
)
from .mellanox import card_id_for_pci, firmware_management_pci, query_mstconfig
from .service import read_existing_mac_prefix, read_existing_vf_count
from .ptp_caps import ptp_cache
from .state import load_config


def list_adapters(config_cache=None) -> list[dict]:
    """Return PF inventory with card queries reused and PTP probes batched."""
    cache = config_cache if config_cache is not None else {}
    pcis = find_mellanox_pf_addresses()
    firmware_rows = _firmware_rows(pcis, cache)
    ptp_rows = ptp_cache.get_many(pcis) if pcis else {}
    return [
        _adapter_row(pci, firmware_rows, ptp_rows)
        for pci in pcis
    ]


def _firmware_rows(pcis: list[str], cache: dict) -> dict:
    """Populate firmware state once per physical card, in parallel."""
    firmware_pcis = list(dict.fromkeys(firmware_management_pci(pci) for pci in pcis))
    missing = [pci for pci in firmware_pcis if pci not in cache]
    if len(missing) == 1:
        cache[missing[0]] = query_mstconfig(missing[0])
    elif missing:
        workers = min(4, len(missing))
        with ThreadPoolExecutor(max_workers=workers) as executor:
            rows = executor.map(query_mstconfig, missing)
        cache.update(zip(missing, rows, strict=False))
    return cache


def _adapter_row(pci: str, firmware_rows: dict, ptp_rows: dict) -> dict:
    """Build one adapter row from already collected shared probe results."""
    firmware_pci = firmware_management_pci(pci)
    key = str(pci).removeprefix("0000:")
    return _adapter_to_dict(
        pci, firmware_pci, firmware_rows[firmware_pci], ptp_rows.get(key, {})
    )


def adapter_to_dict(pci: str) -> dict:
    """Return complete read-only state for one PF."""
    firmware_pci = firmware_management_pci(pci)
    return _adapter_to_dict(
        pci, firmware_pci, query_mstconfig(firmware_pci), ptp_cache.get(pci)
    )


def _adapter_to_dict(pci: str, firmware_pci: str, config, ptp: dict) -> dict:
    """Build one PF record from already collected firmware/PTP state."""
    interfaces = get_netdevs(pci)
    iface = interfaces[0] if interfaces else None
    current, maximum = get_sriov_limits(iface) if iface else (None, None)
    persisted = load_config(pci)
    attributes = config.attributes if config.available else {}
    reboot_reason = _firmware_reboot_reason(config, maximum)
    return {
        "pci": pci,
        "card_id": card_id_for_pci(pci),
        "firmware_pci": firmware_pci,
        "description": get_pci_description(pci),
        "netdevs": interfaces,
        "iface": iface,
        "driver": _driver_name(pci),
        "iommu_group": _iommu_group(pci),
        "firmware_query_ok": config.available,
        "firmware_query_error": config.error,
        "firmware_sriov_supported": config.sriov_supported,
        "firmware_sriov_enabled": attributes.get("SRIOV_EN", "")
        in PVETK_SRIOV_ENABLED_VALUES,
        "firmware_num_vfs": attributes.get("NUM_OF_VFS", ""),
        "firmware_reboot_required": bool(reboot_reason),
        "firmware_reboot_reason": reboot_reason,
        "current_vfs": current,
        "max_vfs": maximum,
        "ptp_capable": ptp["ptp_capable"],
        "phc_device": ptp["phc_device"],
        "phc_clock_name": ptp["phc_clock_name"],
        "ptp_hw_tx": ptp["ptp_hw_tx"],
        "ptp_hw_rx": ptp["ptp_hw_rx"],
        "persisted": _persisted_dict(persisted),
        "legacy_service_vfs": read_existing_vf_count(iface) if iface else None,
        "legacy_mac_prefix": read_existing_mac_prefix(iface) if iface else None,
    }


def _persisted_dict(config) -> dict | None:
    """Convert persisted state to a JSON-ready dictionary."""
    if not config:
        return None
    return {
        "pci": config.pci,
        "iface_hint": config.iface_hint,
        "vf_count": config.vf_count,
        "mac_prefix": config.mac_prefix,
        "reset_vfs": config.reset_vfs,
    }


def _driver_name(pci: str) -> str | None:
    """Return the bound kernel driver name when available."""
    link = Path(SYSFS_PCI_DEV.format(pci=pci)) / "driver"
    return link.resolve().name if link.is_symlink() else None


def _iommu_group(pci: str) -> str | None:
    """Return IOMMU group number when the device is grouped."""
    link = Path(SYSFS_PCI_DEV.format(pci=pci)) / "iommu_group"
    return link.resolve().name if link.is_symlink() else None


def _firmware_reboot_reason(config, runtime_max: int | None) -> str:
    """Explain a firmware/runtime mismatch that can only clear after reboot."""
    if not config.available or runtime_max is None or not config.sriov_supported:
        return ""
    attributes = config.attributes
    enabled = attributes.get("SRIOV_EN", "") in PVETK_SRIOV_ENABLED_VALUES
    if not enabled and runtime_max > 0:
        return "Firmware SR-IOV is disabled but the running kernel still exposes VFs."
    count = _integer_attribute(attributes.get("NUM_OF_VFS", ""))
    if enabled and count is not None and count != runtime_max:
        return f"Firmware NUM_OF_VFS={count}; running kernel capacity={runtime_max}."
    return ""


def _integer_attribute(value: str) -> int | None:
    """Parse a leading decimal integer from one mstconfig attribute."""
    token = str(value).split("(", 1)[0].strip()
    return int(token) if token.isdigit() else None
