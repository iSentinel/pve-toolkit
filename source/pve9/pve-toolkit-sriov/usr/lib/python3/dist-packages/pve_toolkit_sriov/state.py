"""Persistent desired-state storage for SR-IOV adapters."""

from .writer_lock import mutating, guard_write

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from .system import atomic_write
from .validation import validate_interface_name, validate_vf_count

STATE_DIR = Path("/etc/pve-toolkit-sriov/adapters")


@dataclass(frozen=True)
class PersistedAdapterConfig:
    """Desired runtime state restored during boot."""

    pci: str
    iface_hint: str
    vf_count: int
    mac_prefix: str
    reset_vfs: bool = True

    def validate(self) -> None:
        """Validate fields before writing or applying them."""
        validate_interface_name(self.iface_hint)
        validate_vf_count(self.vf_count)
        if self.vf_count and not _valid_prefix(self.mac_prefix):
            raise ValueError("Invalid five-octet MAC prefix.")


@mutating
def save_config(config: PersistedAdapterConfig) -> Path:
    """Atomically save desired state and return its file path."""
    config.validate()
    path = config_path(config.pci)
    content = json.dumps(asdict(config), indent=2, sort_keys=True) + "\n"
    guard_write()
    atomic_write(path, content, mode=0o600)
    return path


def load_config(pci: str) -> PersistedAdapterConfig | None:
    """Load persisted state for one PCI function."""
    path = config_path(pci)
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    config = PersistedAdapterConfig(**data)
    config.validate()
    return config


def list_configs() -> list[PersistedAdapterConfig]:
    """Load every persisted adapter configuration."""
    if not STATE_DIR.exists():
        return []
    configs = []
    for path in sorted(STATE_DIR.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        config = PersistedAdapterConfig(**data)
        config.validate()
        configs.append(config)
    return configs


@mutating
def remove_config(pci: str) -> None:
    """Remove persisted state for one adapter if it exists."""
    guard_write()
    config_path(pci).unlink(missing_ok=True)


def config_path(pci: str) -> Path:
    """Return a safe file path for a PCI address."""
    safe = pci.replace(":", "_").replace(".", "_")
    if not safe or any(char not in "0123456789abcdefABCDEF_" for char in safe):
        raise ValueError(f"Invalid PCI address: {pci}")
    return STATE_DIR / f"{safe}.json"


def _valid_prefix(value: str) -> bool:
    """Validate a normalized five-octet hexadecimal MAC prefix."""
    parts = value.split(":")
    return len(parts) == 5 and all(_is_octet(part) for part in parts)


def _is_octet(value: str) -> bool:
    """Return True for exactly two hexadecimal characters."""
    return len(value) == 2 and all(char in "0123456789abcdef" for char in value)
