"""Runtime QEMU capability probes for the supported PVE platform."""
from __future__ import annotations

from functools import lru_cache
import re
import shutil
from typing import Any

from .client import VirtualNvmeError
from .command_capture import CaptureError, run

CONTROLLER_MAP = {
    "max_ioqpairs": "max_ioqpairs", "msix_qsize": "msix_qsize", "mdts": "mdts",
    "use_intel_id": "use-intel-id", "ocp": "ocp",
}
NAMESPACE_MAP = {
    "nsid": "nsid", "eui64": "eui64", "logical_block_size": "logical_block_size",
    "physical_block_size": "physical_block_size", "ms": "ms", "mset": "mset",
    "pi": "pi", "pil": "pil", "pif": "pif",
}


def _run(argv: list[str]) -> tuple[int, str]:
    try:
        result = run(argv, timeout=8)
    except (OSError, CaptureError):
        return 127, ""
    return result.returncode, (result.stdout or "") + "\n" + (result.stderr or "")

def _properties(binary: str, device: str) -> set[str]:
    rc, text = _run([binary, "-device", f"{device},help"])
    if rc != 0:
        return set()
    return set(re.findall(r"^\s*([A-Za-z0-9_.-]+)=", text, re.M))


@lru_cache(maxsize=1)
def capabilities() -> dict[str, Any]:
    """Probe QEMU instead of branching on PVE major in high-level engine code."""
    binary = shutil.which("qemu-system-x86_64") or shutil.which("kvm") or ""
    if not binary:
        return {"available": False, "version": "", "controller": [], "namespace": []}
    rc, version_text = _run([binary, "--version"])
    if rc or not version_text.strip():
        return {"available": False, "version": "", "controller": [], "namespace": []}
    match = re.search(r"version\s+([0-9]+(?:\.[0-9]+){1,2})", version_text, re.I)
    if not match:
        return {"available": False, "version": "", "controller": [], "namespace": []}
    controller = sorted(_properties(binary, "nvme"))
    namespace = sorted(_properties(binary, "nvme-ns"))
    return {
        "available": bool(controller and namespace),
        "version": match.group(1),
        "controller": controller,
        "namespace": namespace,
    }


def validate_options(options: dict[str, str]) -> list[str]:
    """Return unsupported properties, refusing incomplete runtime probes."""
    from .options import _validate_drive_options
    _validate_drive_options(options)
    caps = capabilities()
    if not caps.get("available"):
        raise VirtualNvmeError("QEMU NVMe capabilities unqualified; changes refused")
    controller = set(caps.get("controller") or [])
    namespace = set(caps.get("namespace") or [])
    if not controller or not namespace:
        raise VirtualNvmeError("QEMU NVMe capabilities incomplete; changes refused")
    unsupported: list[str] = []
    for option, qemu_name in CONTROLLER_MAP.items():
        if option in options and qemu_name not in controller:
            unsupported.append(option)
    for option, qemu_name in NAMESPACE_MAP.items():
        if option in options and qemu_name not in namespace:
            unsupported.append(option)
    return sorted(set(unsupported))
