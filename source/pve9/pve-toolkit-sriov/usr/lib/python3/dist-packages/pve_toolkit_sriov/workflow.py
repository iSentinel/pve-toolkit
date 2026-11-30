"""
High-level workflow for configuring SR-IOV on one adapter.

This module contains the decision logic used by both the interactive
and non-interactive modes. All user prompts are in ui.py,
and low-level operations are in firmware.py and service.py.
"""

from dataclasses import dataclass, replace

from loguru import logger

from .constants import MSTCFG_DISABLE, MSTCFG_ENABLE, REBOOT_WARNING
from .discovery import (
    AdapterInfo,
    find_mellanox_pf_addresses,
    get_pci_description,
    get_netdevs,
    iface_to_pci,
    get_sriov_limits,
)
from .firmware import (
    is_sriov_enabled,
    get_num_of_vfs,
    enable_sriov,
    disable_sriov,
    update_num_of_vfs,
)
from .mac import generate_prefix, is_valid_prefix
from .preflight import run_all_checks, SystemNeedsReboot, PreflightError
from .service import (
    ServiceConfig,
    create_service,
    remove_service,
    read_existing_vf_count,
    read_existing_mac_prefix,
)
from .system import CommandError
from .validation import (
    ValidationError,
    require_physical_interface,
    validate_interface_name,
    validate_vf_count,
)
from .ui import (
    ask_vf_count,
    confirm,
    print_error,
    print_header,
    print_info,
    print_warning,
    select_interface,
    show_adapter_info,
)


@dataclass
class AdapterSetupParams:
    """Parameters for configuring one adapter in non-interactive mode."""

    iface: str
    vf_count: int
    mac_prefix: str = ""   # Empty means: reuse existing or generate new.
    reset_vfs: bool = True


# ---------------------------------------------------------------------------
# Adapter info builder
# ---------------------------------------------------------------------------

def build_adapter_info(pci: str) -> AdapterInfo:
    """
    Collect all available information about an adapter into one object.

    Args:
        pci: PCI address, e.g. "af:00.0".

    Returns:
        Populated AdapterInfo dataclass.
    """
    netdevs = get_netdevs(pci)
    iface = netdevs[0] if netdevs else None
    current_vfs, max_vfs = (
        get_sriov_limits(iface) if iface else (None, None)
    )
    return AdapterInfo(
        pci=pci,
        description=get_pci_description(pci),
        netdevs=netdevs,
        sriov_en=str(is_sriov_enabled(pci)),
        num_of_vfs=get_num_of_vfs(pci),
        max_vfs=max_vfs,
        current_vfs=current_vfs,
        existing_service_vfs=(
            read_existing_vf_count(iface) if iface else None
        ),
        existing_mac_prefix=(
            read_existing_mac_prefix(iface) if iface else None
        ),
    )


# ---------------------------------------------------------------------------
# Firmware decision helpers
# ---------------------------------------------------------------------------

def handle_firmware(pci: str, vf_count: int) -> bool:
    """
    Check firmware state and apply changes if needed.

    Both interactive and non-interactive modes ask the user before
    changing firmware. Disabling SR-IOV (vf_count=0) never hard-fails;
    enabling it raises CommandError when the user declines.

    Args:
        pci:      PCI address of the adapter.
        vf_count: Requested number of VFs.

    Returns:
        True if firmware was changed and a reboot is required.
        False if the caller can proceed to create the service.

    Raises:
        CommandError: When SR-IOV must be enabled but the user declined.
    """
    sriov_active = is_sriov_enabled(pci)
    num_vfs_str = get_num_of_vfs(pci)

    if vf_count == 0:
        return _handle_disable_path(pci, sriov_active)
    if not sriov_active:
        return _handle_enable_required(pci, vf_count)
    if num_vfs_str != str(vf_count):
        return _handle_vf_count_change(pci, vf_count, num_vfs_str)

    logger.info("Firmware SR-IOV config is already correct for {}.", pci)
    return False


def _handle_disable_path(pci: str, sriov_active: bool) -> bool:
    """
    Handle the case where the requested VF count is 0.

    Offers to disable SR-IOV in firmware.  The service will write 0 VFs
    to sysfs on boot regardless of the firmware setting.

    Returns:
        True if firmware was updated (reboot needed), False otherwise.
    """
    if not sriov_active:
        logger.info("SR-IOV already disabled in firmware for {}.", pci)
        return False

    print_warning("VF count is 0 — SR-IOV will be disabled at OS level.")
    print_warning(f"Will run: {MSTCFG_DISABLE.format(pci=pci)}")
    print_warning(REBOOT_WARNING)

    if confirm("Disable SR-IOV in firmware?"):
        disable_sriov(pci)
        return True

    logger.info(
        "Firmware unchanged. Service will write 0 VFs to sysfs on boot."
    )
    return False


def _handle_enable_required(pci: str, vf_count: int) -> bool:
    """
    SR-IOV is disabled in firmware but VFs are requested.

    Always asks the user. Raises CommandError if the user declines,
    because SR-IOV cannot work without enabling it first.

    Returns:
        True if firmware was updated (reboot needed).

    Raises:
        CommandError: When user declines enabling SR-IOV.
    """
    cmd = MSTCFG_ENABLE.format(pci=pci, vf_count=vf_count)
    print_warning(f"SR-IOV is disabled in firmware for {pci}.")
    print_info(f"Will run: {cmd}")
    print_warning(REBOOT_WARNING)

    if confirm("Enable SR-IOV in firmware?"):
        enable_sriov(pci, vf_count)
        return True

    raise CommandError(
        f"SR-IOV must be enabled for {pci}. Enable it manually:\n"
        f"  {cmd}\n"
        "Then reboot and re-run this script."
    )


def _handle_vf_count_change(
    pci: str, vf_count: int, current_num_vfs: str
) -> bool:
    """
    NUM_OF_VFS in firmware differs from what was requested.

    Asks whether to update firmware. If the user declines, the service
    is still created with the requested count — firmware is left as-is.

    Returns:
        True if firmware was updated (reboot needed), False otherwise.
    """
    cmd = MSTCFG_ENABLE.format(pci=pci, vf_count=vf_count)
    _print_vf_count_diff(pci, vf_count, current_num_vfs)
    print_info(f"Will run: {cmd}")
    print_warning(REBOOT_WARNING)

    if confirm(f"Update firmware NUM_OF_VFS to {vf_count} for {pci}?"):
        update_num_of_vfs(pci, vf_count)
        return True

    print_warning(
        f"Firmware not updated. Service will use VF_COUNT={vf_count}; "
        f"firmware NUM_OF_VFS stays at {current_num_vfs}."
    )
    return False


def _print_vf_count_diff(
    pci: str, vf_count: int, current_num_vfs: str
) -> None:
    """
    Print a message describing the difference between requested and
    current firmware VF count.

    Args:
        pci:             PCI address shown in the message.
        vf_count:        Number of VFs requested by the user.
        current_num_vfs: Current NUM_OF_VFS value from firmware.
    """
    # Build the "current vs requested" description once, reuse below.
    current_info = (
        f"NUM_OF_VFS in firmware: {current_num_vfs}, "
        f"requested: {vf_count}"
    )
    try:
        current = int(current_num_vfs)
        if vf_count < current:
            print_warning(
                f"Requested {vf_count} VFs is less than firmware "
                f"NUM_OF_VFS={current} for {pci}."
            )
            return
    except ValueError:
        pass
    print_info(current_info)


# ---------------------------------------------------------------------------
# MAC prefix resolution
# ---------------------------------------------------------------------------

def resolve_mac_prefix(iface: str, requested: str) -> str:
    """
    Determine the MAC prefix to use for an interface.

    Resolution order:
      1. Explicitly provided ``requested`` value — use it.
      2. Existing service script found — ask to keep or regenerate.
      3. No existing value — generate a new random prefix.

    Args:
        iface:     Interface name.
        requested: MAC prefix from a command-line argument, or "".

    Returns:
        5-octet MAC prefix string, e.g. "02:4a:f1:3c:8e".
    """
    if requested and is_valid_prefix(requested):
        return requested.lower()

    existing = read_existing_mac_prefix(iface)
    if existing:
        return _pick_mac_prefix(existing, iface)

    prefix = generate_prefix()
    logger.info("Generated MAC prefix for {}: {}", iface, prefix)
    return prefix


def _pick_mac_prefix(existing: str, iface: str) -> str:
    """
    Ask the user to keep the existing MAC prefix or generate a new one.

    Args:
        existing: MAC prefix stored in the current service script.
        iface:    Interface name (used only in log messages).

    Returns:
        The chosen MAC prefix string.
    """
    if confirm(
        f"Existing MAC prefix found: {existing}. Generate a new one?"
    ):
        new_prefix = generate_prefix()
        print_info(f"Generated new MAC prefix: {new_prefix}")
        return new_prefix
    print_info(f"Keeping existing MAC prefix: {existing}")
    return existing


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _run_preflight(title: str) -> bool:
    """
    Print a header and run all preflight checks.

    Args:
        title: Text shown in the header panel.

    Returns:
        True if all checks passed, False if reboot is needed or failed.
    """
    print_header(title)
    try:
        run_all_checks()
        return True
    except SystemNeedsReboot as exc:
        print_warning(str(exc))
    except PreflightError as exc:
        print_error(str(exc))
    return False


def _print_reboot_warning(reboot_required: bool) -> None:
    """
    Print the final reboot notice when any adapter needed a firmware change.

    Args:
        reboot_required: Whether at least one adapter triggered a firmware
                         change during this run.
    """
    if reboot_required:
        print_warning("=== REBOOT REQUIRED ===")
        print_warning(
            "Firmware was updated. Please reboot and re-run this script."
        )


def _check_firmware_for_iface(iface: str, vf_count: int) -> bool | None:
    """
    Resolve PCI address for an interface and run the firmware check.

    Args:
        iface:    Network interface name.
        vf_count: Requested number of VFs.

    Returns:
        True if reboot is needed, False if not, None if an error occurred.
    """
    pci = iface_to_pci(iface)
    if not pci:
        logger.warning(
            "Cannot determine PCI address for {} — "
            "skipping firmware check.", iface
        )
        return False
    try:
        return handle_firmware(pci, vf_count)
    except CommandError as exc:
        print_error(str(exc))
        return None


def _create_service_safe(
    iface: str,
    vf_count: int,
    mac_prefix: str,
    reset_vfs: bool,
) -> None:
    """
    Create the systemd service, printing an error message on failure.

    Args:
        iface:      Network interface name.
        vf_count:   Number of VFs to configure.
        mac_prefix: 5-octet MAC prefix for VF address assignment.
        reset_vfs:  Whether to reset existing VFs to 0 before applying.
    """
    config = ServiceConfig(
        iface=iface,
        vf_count=vf_count,
        mac_prefix=mac_prefix,
        reset_vfs=reset_vfs,
    )
    create_service(config)


def _configure_adapter(
    iface: str,
    vf_count: int,
    mac_prefix: str,
    reset_vfs: bool,
) -> bool:
    """
    Run the firmware check and create a systemd service for one adapter.

    Args:
        iface:      Network interface name.
        vf_count:   Number of VFs to configure.
        mac_prefix: 5-octet MAC prefix for VF address assignment.
        reset_vfs:  Whether to reset existing VFs to 0 before applying.

    Returns:
        True if a reboot is required, False otherwise.
    """
    _validate_adapter_request(iface, vf_count)
    needs_reboot = _check_firmware_for_iface(iface, vf_count)
    if needs_reboot is None:
        raise ValidationError(
            f"Could not check firmware for interface '{iface}'."
        )
    if vf_count == 0:
        remove_service(iface)
        return needs_reboot
    if needs_reboot:
        print_warning(
            f"Reboot required — skipping service creation for {iface}."
        )
        return True

    _create_service_safe(iface, vf_count, mac_prefix, reset_vfs)
    return False


def _validate_adapter_request(iface: str, vf_count: int) -> None:
    """Check the interface and its adapter-specific VF limit.

    Args:
        iface: Physical Function interface name.
        vf_count: Requested number of Virtual Functions.

    Raises:
        ValidationError: If the interface is not a PCI Physical Function or
            the requested count exceeds the adapter limit.
    """
    validate_interface_name(iface)
    require_physical_interface(iface)
    _, maximum = get_sriov_limits(iface)
    if maximum is None:
        raise ValidationError(
            f"Adapter limit is unavailable for interface '{iface}'."
        )
    validate_vf_count(vf_count, maximum)


# ---------------------------------------------------------------------------
# Interactive mode
# ---------------------------------------------------------------------------

def run_interactive() -> None:
    """Retired workflow; do not mutate inherited services."""
    raise RuntimeError("Legacy SR-IOV workflow retired; use sriovctl or native UI")


def _configure_adapter_interactive(pci: str) -> bool:
    """
    Run the interactive configuration flow for one adapter.

    Args:
        pci: PCI address, e.g. "af:00.0".

    Returns:
        True if a reboot is required, False otherwise.
    """
    adapter = build_adapter_info(pci)
    show_adapter_info(adapter)

    iface = select_interface(adapter)
    if not iface:
        print_info(f"Skipping {pci}.")
        return False

    vf_count = _ask_vf_count_for_iface(adapter, iface)
    if vf_count is None:
        print_info(f"No changes for {iface}.")
        return False

    reset_vfs = (
        confirm("Reset existing VFs to 0 before applying?")
        if vf_count > 0 else False
    )
    mac_prefix = resolve_mac_prefix(iface, "")
    return _configure_adapter(iface, vf_count, mac_prefix, reset_vfs)


def _ask_vf_count_for_iface(
    adapter: AdapterInfo, iface: str
) -> int | None:
    """
    Ask the user for a VF count, using the selected interface name in
    the prompt instead of whatever was in adapter.netdevs.

    Avoids mutating the adapter dataclass just to change the prompt text.

    Args:
        adapter: Adapter information (used for firmware/max VF values).
        iface:   The interface the user selected; shown in the prompt.

    Returns:
        Integer VF count, or None to skip this adapter.
    """
    # Build a temporary view with only the chosen interface so that
    # ask_vf_count displays the correct name in its prompt.
    focused = replace(adapter, netdevs=[iface])
    return ask_vf_count(focused)


# ---------------------------------------------------------------------------
# Non-interactive mode
# ---------------------------------------------------------------------------

def run_noninteractive(params_list: list[AdapterSetupParams]) -> None:
    """Retired workflow; do not mutate inherited services."""
    raise RuntimeError("Legacy SR-IOV workflow retired; use sriovctl or native UI")
