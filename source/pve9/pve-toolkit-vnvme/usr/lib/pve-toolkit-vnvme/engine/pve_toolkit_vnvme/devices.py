"""Build and change the NVMe devices in the arguments of a VM."""

from __future__ import annotations

import hashlib
import os

from .client import VirtualNvmeError
from .options import (
    _block_size,
    _controller_extras,
    _is_true,
    _namespace_extras,
    _nonnegative,
    _positive,
    _suffix,
    _validate_drive_options,
)
from .qemu_args import DriveParams, DriveSpec, NvmeController, NvmeNamespace, VMArgs
from .volumes import _path_key


def _with_attached(
    vm: VMArgs,
    vmid: str,
    index: int,
    path: str,
    volid: str,
    options: dict[str, str],
) -> VMArgs:
    """Return a parsed clone with one additional NVMe group."""
    updated = VMArgs.parse(vm.render())
    drive = _new_drive(index, path, options)
    ctrl = _new_controller(vmid, index, volid, options)
    ns = _new_namespace(index, vmid, volid, options)
    updated.drives.append(drive)
    updated.controllers.append(ctrl)
    updated.namespaces.append(ns)
    return updated


def _new_drive(index: int, path: str, options: dict[str, str]) -> DriveSpec:
    """Build the QEMU drive wrapper for an existing volume path."""
    _validate_drive_options(options)
    params = DriveParams.for_file(path)
    if options.get("format"):
        params.format = options["format"]
    if options.get("cache"):
        params.cache = options["cache"]
    if options.get("aio"):
        params.aio = options["aio"]
    return DriveSpec(id=f"nvm{index}", file=path, params=params)


def _new_controller(
    vmid: str,
    index: int,
    volid: str,
    options: dict[str, str],
) -> NvmeController:
    """Build a controller from whitelisted fields only."""
    _validate_drive_options(options)
    serial = options.get("serial") or f"VNVME-{vmid}-{index}"
    ctrl = NvmeController(
        id=f"nvme{index}",
        serial=serial,
        use_intel_id=_is_true(options.get("use_intel_id")),
        ocp=_is_true(options.get("ocp")),
    )
    ctrl.extra.update(_controller_extras(options))
    return ctrl


def _new_namespace(
    index: int,
    vmid: str,
    volid: str,
    options: dict[str, str],
) -> NvmeNamespace:
    """Build one namespace and deterministic EUI64."""
    block = options.get("logical_block_size") or "4096"
    ns = NvmeNamespace(
        drive=f"nvm{index}",
        bus=f"nvme{index}",
        nsid=options.get("nsid") or "1",
        eui64=options.get("eui64") or _eui64(vmid, index, volid),
        logical_block_size=block,
        physical_block_size=(
            _block_size(options["physical_block_size"])
            if options.get("physical_block_size") else block
        ),
    )
    ns.extra.update(_namespace_extras(options))
    return ns


def _update_controller(vm: VMArgs, index: int, options: dict[str, str]) -> None:
    """Update allowed controller fields in place."""
    ctrl = next(item for item in vm.controllers if _suffix(item.id) == index)
    if "serial" in options and options["serial"]:
        ctrl.serial = options["serial"]
    if "use_intel_id" in options:
        ctrl.use_intel_id = _is_true(options["use_intel_id"])
    if "ocp" in options:
        ctrl.ocp = _is_true(options["ocp"])
    for key, value in _controller_extras(options).items():
        ctrl.extra[key] = value


def _update_namespace(vm: VMArgs, index: int, options: dict[str, str]) -> None:
    """Update allowed namespace fields in place."""
    ns = next(item for item in vm.namespaces if item.nvme_index == index)
    if options.get("nsid"):
        ns.nsid = _positive(options["nsid"], "nsid")
    if options.get("logical_block_size"):
        block = _block_size(options["logical_block_size"])
        ns.logical_block_size = block
        ns.physical_block_size = (
            _block_size(options["physical_block_size"])
            if options.get("physical_block_size") else block
        )
        ns.lbads_legacy = ""
    if options.get("eui64"):
        ns.eui64 = options["eui64"]
    for key, value in _namespace_extras(options).items():
        ns.extra[key] = value


def _require_attachable(vm: VMArgs, path: str, slot: str) -> None:
    """Reject duplicate or missing backing paths."""
    if not path:
        raise VirtualNvmeError(f"{slot} did not resolve to a backing path")
    if not os.path.exists(path):
        raise VirtualNvmeError(f"Backing path does not exist: {path}")
    wanted = _path_key(path)
    if any(_path_key(item.file) == wanted for item in vm.drives):
        raise VirtualNvmeError(f"{slot} is already attached as virtual NVMe")


def _resolve_index(vm: VMArgs, requested: str) -> int:
    """Use an explicit free index or allocate the next free one."""
    used = {_suffix(item.id) for item in vm.controllers}
    used.update(ns.nvme_index for ns in vm.namespaces if ns.nvme_index is not None)
    if requested:
        value = _nonnegative(requested, "index")
        if value in used:
            raise VirtualNvmeError(f"NVMe index {value} is already in use")
        return value
    index = 0
    while index in used:
        index += 1
    return index


def _require_index(vm: VMArgs, index: int) -> None:
    """Require a complete controller/namespace pair for one index."""
    has_ctrl = any(_suffix(item.id) == index for item in vm.controllers)
    has_ns = any(item.nvme_index == index for item in vm.namespaces)
    if not (has_ctrl and has_ns):
        raise VirtualNvmeError(f"NVMe index {index} is incomplete or does not exist")


def _drive_for_index(vm: VMArgs, index: int) -> DriveSpec | None:
    """Return a managed drive by numeric NVMe index."""
    return next((item for item in vm.drives if item.nvme_index == index), None)


def _without_index(vm: VMArgs, index: int) -> VMArgs:
    """Remove one NVMe drive/controller/namespace group only."""
    updated = VMArgs.parse(vm.render())
    updated.drives = [item for item in updated.drives if item.nvme_index != index]
    updated.controllers = [item for item in updated.controllers if _suffix(item.id) != index]
    updated.namespaces = [item for item in updated.namespaces if item.nvme_index != index]
    return updated


def _sorted_namespaces(vm: VMArgs) -> list[NvmeNamespace]:
    """Sort namespaces by their numeric toolkit index."""
    return sorted(vm.namespaces, key=lambda item: item.nvme_index or 0)


def _eui64(vmid: str, index: int, volid: str) -> str:
    """Create a stable locally generated 64-bit identifier."""
    data = f"pve-virtual-nvme:{vmid}:{index}:{volid}".encode()
    raw = bytearray(hashlib.sha256(data).digest()[:8])
    raw[0] = (raw[0] | 0x02) & 0xFE
    return raw.hex()
