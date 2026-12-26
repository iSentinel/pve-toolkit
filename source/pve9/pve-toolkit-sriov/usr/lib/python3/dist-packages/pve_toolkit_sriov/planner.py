"""Inspect/plan layer for dashboard and automation clients."""

from dataclasses import replace

from .constants import PVETK_SRIOV_ENABLED_VALUES
from .discovery import get_netdevs, get_sriov_limits
from .mac import generate_prefix, is_valid_prefix
from .mellanox import firmware_management_pci, query_mstconfig
from .models import AdapterPlan, AdapterRequest, PlanAction
from .service import read_existing_mac_prefix
from .state import load_config
from .validation import validate_vf_count


def build_plan(request: AdapterRequest) -> AdapterPlan:
    """Build a validated change plan without changing host state."""
    iface = _require_iface(request.pci)
    current, maximum = get_sriov_limits(iface)
    firmware_pci = firmware_management_pci(request.pci)
    config = query_mstconfig(firmware_pci)
    _require_firmware_state(config)
    enabled = config.attributes.get("SRIOV_EN", "") in PVETK_SRIOV_ENABLED_VALUES
    firmware_vfs = config.attributes.get("NUM_OF_VFS", "")
    desired_enabled, desired_vfs = _desired_firmware(
        request, maximum, firmware_vfs if enabled else "")
    _validate_firmware_request(request, config, desired_enabled, desired_vfs)
    _validate_runtime_request(request, desired_enabled, desired_vfs, maximum)
    _require_reset_for_resize(request, current)
    prefix = _resolve_prefix(request, iface)
    actions, reboot = _plan_actions(request, enabled, firmware_vfs,
                                    desired_enabled, desired_vfs)
    return _make_plan(request, firmware_pci, iface, current, maximum, config,
                      enabled, firmware_vfs, desired_enabled, desired_vfs,
                      prefix, actions, reboot)


def _require_firmware_state(config) -> None:
    """Reject mutation planning when card firmware cannot be inspected."""
    if not config.available:
        detail = config.error or "mstconfig query failed"
        raise ValueError(f"Cannot query Mellanox firmware configuration: {detail}")


def _make_plan(request, firmware_pci, iface, current, maximum, config,
               enabled, firmware_vfs, desired_enabled, desired_vfs,
               prefix, actions, reboot):
    """Create the immutable plan after all validation is complete."""
    return AdapterPlan(
        pci=request.pci, firmware_pci=firmware_pci, iface=iface,
        vf_count=request.vf_count, mac_prefix=prefix,
        reset_vfs=request.reset_vfs, firmware_query_ok=config.available,
        firmware_sriov_supported=config.sriov_supported,
        firmware_sriov_enabled=enabled, firmware_num_vfs=firmware_vfs,
        desired_firmware_enabled=desired_enabled,
        desired_firmware_num_vfs=desired_vfs,
        current_vfs=current, max_vfs=maximum, actions=actions,
        reboot_required=reboot,
        deferred_runtime_apply=reboot and request.vf_count > 0,
    )


def _require_reset_for_resize(request: AdapterRequest, current: int | None) -> None:
    """Refuse a change that Linux rejects: another VF count without a reset."""
    if current and request.vf_count not in (0, current) and not request.reset_vfs:
        raise ValueError(
            "Linux changes the number of active VFs only after a reset to 0. "
            "Allow the VF reset or keep the current number.")


def _desired_firmware(request: AdapterRequest, maximum: int | None,
                      firmware_vfs: str = "") -> tuple[bool, int]:
    """Resolve explicit firmware controls or keep a sufficient capacity.

    Without an explicit number the current firmware capacity stays when it
    is large enough, so that no reboot is needed.
    """
    enabled = request.firmware_enabled
    if enabled is None:
        enabled = request.vf_count > 0
    if not enabled:
        return False, 0
    count = request.firmware_num_vfs
    if count is None:
        capacity = int(firmware_vfs) if firmware_vfs.isdigit() else 0
        count = max(request.vf_count, capacity)
    if enabled and count == 0:
        count = request.vf_count or maximum or 1
    return bool(enabled), int(count)


def _validate_firmware_request(request, config, enabled, count) -> None:
    """Reject unsupported or internally inconsistent firmware requests."""
    if not config.sriov_supported:
        raise ValueError(
            "This firmware does not expose both SRIOV_EN and NUM_OF_VFS."
        )
    if count < 0 or count > 255:
        raise ValueError("Firmware NUM_OF_VFS must be between 0 and 255.")
    if not enabled and request.vf_count > 0:
        raise ValueError("Runtime VFs require SR-IOV enabled in firmware.")
    if enabled and count < request.vf_count:
        raise ValueError("Firmware NUM_OF_VFS cannot be lower than runtime VFs.")


def _validate_runtime_request(request, enabled, desired_vfs, current_max) -> None:
    """Validate runtime VFs against current or planned post-reboot capacity."""
    planned_max = desired_vfs if enabled else 0
    capacity = max(current_max or 0, planned_max)
    validate_vf_count(request.vf_count, capacity)


def _require_iface(pci: str) -> str:
    """Return the first netdev for a PCI PF or reject the request."""
    interfaces = get_netdevs(pci)
    if not interfaces:
        raise ValueError(f"No network interface found for PCI {pci}.")
    return interfaces[0]


def _resolve_prefix(request: AdapterRequest, iface: str) -> str:
    """Resolve requested, persisted, legacy, or newly generated MAC prefix."""
    if request.vf_count == 0:
        return ""
    if request.mac_prefix:
        if not is_valid_prefix(request.mac_prefix):
            raise ValueError("Invalid five-octet MAC prefix.")
        return request.mac_prefix.lower()
    persisted = load_config(request.pci)
    if persisted and persisted.mac_prefix:
        return persisted.mac_prefix
    legacy = read_existing_mac_prefix(iface)
    return legacy.lower() if legacy and is_valid_prefix(legacy) else generate_prefix()


def _plan_actions(request, enabled, current_fw_vfs, desired_enabled, desired_vfs):
    """Translate current and desired firmware/runtime state into actions."""
    actions, reboot = _firmware_actions(enabled, current_fw_vfs,
                                        desired_enabled, desired_vfs)
    actions.extend(_runtime_state_actions(request, reboot))
    return actions, reboot


def _firmware_actions(enabled, current_vfs, desired_enabled, desired_vfs):
    """Return firmware actions and whether they require reboot."""
    if enabled and not desired_enabled:
        action = PlanAction("firmware-disable", "Disable SR-IOV in firmware", True)
        return [action], True
    if not enabled and desired_enabled:
        text = f"Enable SR-IOV and set NUM_OF_VFS={desired_vfs}"
        return [PlanAction("firmware-enable", text, True)], True
    if desired_enabled and current_vfs != str(desired_vfs):
        text = f"Set firmware NUM_OF_VFS={desired_vfs}"
        return [PlanAction("firmware-resize", text, True)], True
    return [], False


def _runtime_state_actions(request: AdapterRequest, reboot: bool) -> list[PlanAction]:
    """Return persistence/runtime actions for the requested active VF count."""
    if request.vf_count == 0:
        return [
            PlanAction("runtime-disable", "Remove active VFs", True),
            PlanAction("state-remove", "Remove persisted runtime configuration"),
        ]
    actions = [PlanAction("state-save", "Persist desired runtime configuration")]
    if not reboot:
        actions.append(PlanAction("runtime-apply", "Apply VF count and MAC addresses"))
    return actions


def revalidate_runtime_plan(plan: AdapterPlan) -> AdapterPlan:
    """Refresh only sysfs runtime limits for a confirmed non-firmware plan."""
    if any(action.kind.startswith("firmware-") for action in plan.actions):
        raise ValueError("Firmware-changing plans require full revalidation.")
    iface = _require_iface(plan.pci)
    if iface != plan.iface:
        raise ValueError(
            f"Adapter interface changed from {plan.iface} to {iface}; "
            "create a new plan."
        )
    current, maximum = get_sriov_limits(iface)
    validate_vf_count(plan.vf_count, maximum)
    _require_reset_for_resize(plan, current)
    return replace(plan, current_vfs=current, max_vfs=maximum)
