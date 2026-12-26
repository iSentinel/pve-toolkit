"""Check the options of a drive, a controller and a namespace."""

from __future__ import annotations

import re

from .client import VirtualNvmeError


def _validate_drive_options(options: dict[str, str]) -> None:
    """Reject QEMU list delimiters at the engine boundary, including updates."""
    enums = {"cache": {"none", "writeback", "writethrough", "directsync", "unsafe"},
             "aio": {"threads", "native", "io_uring"},
             "format": {"raw", "qcow2", "vmdk"}}
    for name, values in enums.items():
        if name in options and options[name] not in values:
            raise VirtualNvmeError(f"Invalid {name} option")
    if "serial" in options and not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", str(options["serial"])):
        raise VirtualNvmeError("Serial must contain 1-64 ASCII letters, digits, dots, hyphens or underscores")


def _suffix(value: str) -> int:
    """Return a numeric suffix or -1."""
    match = re.search(r"(\d+)$", value)
    return int(match.group(1)) if match else -1


def _controller_extras(options: dict[str, str]) -> dict[str, str]:
    """Validate controller values exposed by the plugin."""
    limits = {
        "max_ioqpairs": (1, 4294967295),
        "msix_qsize": (1, 65535),
        "mdts": (0, 255),
    }
    return _bounded_options(options, limits)


def _namespace_extras(options: dict[str, str]) -> dict[str, str]:
    """Validate metadata/protection fields supported without nvme-subsys."""
    limits = {"ms": (0, 65535), "mset": (0, 1), "pi": (0, 3), "pil": (0, 1)}
    result = _bounded_options(options, limits)
    if options.get("pif") not in (None, ""):
        value = int(options["pif"])
        if value not in {0, 2}:
            raise VirtualNvmeError("pif must be 0 or 2")
        result["pif"] = str(value)
    return result


def _bounded_options(
    options: dict[str, str],
    limits: dict[str, tuple[int, int]],
) -> dict[str, str]:
    """Validate integer options against inclusive bounds."""
    result = {}
    for key, (minimum, maximum) in limits.items():
        if options.get(key) in (None, ""):
            continue
        try:
            value = int(options[key])
        except (TypeError, ValueError) as exc:
            raise VirtualNvmeError(f"{key} must be an integer") from exc
        if not minimum <= value <= maximum:
            raise VirtualNvmeError(f"{key} must be between {minimum} and {maximum}")
        result[key] = str(value)
    return result


def _positive(value: str, name: str) -> str:
    """Validate a positive integer represented as text."""
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise VirtualNvmeError(f"{name} must be a positive integer") from exc
    if parsed <= 0:
        raise VirtualNvmeError(f"{name} must be a positive integer")
    return str(parsed)


def _nonnegative(value: str, name: str) -> int:
    """Validate an integer that may be zero."""
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise VirtualNvmeError(f"{name} must be a non-negative integer") from exc
    if parsed < 0:
        raise VirtualNvmeError(f"{name} must be a non-negative integer")
    return parsed


def _block_size(value: str) -> str:
    """Restrict exposed logical block sizes to tested values."""
    if str(value) not in {"512", "4096"}:
        raise VirtualNvmeError("logical_block_size must be 512 or 4096")
    return str(value)


def _is_true(value: str | None) -> bool:
    """Parse a form/API boolean value."""
    return str(value).lower() in {"1", "true", "yes", "on"}
