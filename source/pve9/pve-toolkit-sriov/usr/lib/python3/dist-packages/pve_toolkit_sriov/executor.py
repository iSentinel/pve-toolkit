"""Privileged executor for already validated SR-IOV plans."""

from .writer_lock import mutating, guard_write

from .firmware import disable_sriov, enable_sriov, update_num_of_vfs
from .models import AdapterPlan, ApplyResult
from .runtime import apply_runtime, disable_runtime
from .reboot_state import mark_reboot_required
from .state import PersistedAdapterConfig, remove_config, save_config


@mutating
def apply_plan(plan: AdapterPlan) -> ApplyResult:
    """Apply a plan exactly once without any interactive prompts."""
    kinds = {action.kind for action in plan.actions}
    if kinds & {"runtime-apply", "runtime-disable", "firmware-enable", "firmware-resize", "firmware-disable"}:
        from .vm_vf import running_vf_owners
        owners = running_vf_owners(plan.pci)
        if owners:
            raise RuntimeError("Cannot change SR-IOV configuration while VFs are used by running VMs")
    guard_write()
    _apply_firmware(plan, kinds)
    config = _persist_if_needed(plan, kinds)
    runtime_applied = _apply_runtime_if_ready(plan, config, kinds)
    if "runtime-disable" in kinds:
        disable_runtime(plan.iface)
    if "state-remove" in kinds:
        remove_config(plan.pci)
    result = _result(plan, runtime_applied)
    if result.changed:
        from .hardware_cache import hardware_cache
        from .vf_cache import vf_cache
        hardware_cache.invalidate()
        vf_cache.invalidate()
    if result.changed and result.reboot_required:
        mark_reboot_required(result.message, "adapter-apply")
    return result


def _apply_firmware(plan: AdapterPlan, kinds: set[str]) -> None:
    """Apply at most one firmware mutation from the plan."""
    count = plan.desired_firmware_num_vfs
    if "firmware-enable" in kinds:
        enable_sriov(plan.firmware_pci, count)
    elif "firmware-resize" in kinds:
        update_num_of_vfs(plan.firmware_pci, count)
    elif "firmware-disable" in kinds:
        disable_sriov(plan.firmware_pci)


def _persist_if_needed(
    plan: AdapterPlan, kinds: set[str]
) -> PersistedAdapterConfig | None:
    """Persist desired runtime state when requested by the plan."""
    if "state-save" not in kinds:
        return None
    config = PersistedAdapterConfig(
        pci=plan.pci, iface_hint=plan.iface, vf_count=plan.vf_count,
        mac_prefix=plan.mac_prefix, reset_vfs=plan.reset_vfs,
    )
    save_config(config)
    return config


def _apply_runtime_if_ready(plan, config, kinds: set[str]) -> bool:
    """Apply runtime state only when firmware does not require a reboot."""
    if "runtime-apply" not in kinds or plan.reboot_required or not config:
        return False
    apply_runtime(config, protect_running_vms=True)
    return True


def _result(plan: AdapterPlan, runtime_applied: bool) -> ApplyResult:
    """Build a concise machine-readable result."""
    if plan.reboot_required:
        message = "Firmware changed; reboot or power cycle before runtime apply."
    elif plan.vf_count == 0:
        message = "SR-IOV runtime state and persisted configuration removed."
    else:
        message = "SR-IOV configuration applied."
    return ApplyResult(
        pci=plan.pci, iface=plan.iface, changed=not plan.noop,
        reboot_required=plan.reboot_required, runtime_applied=runtime_applied,
        message=message,
    )
