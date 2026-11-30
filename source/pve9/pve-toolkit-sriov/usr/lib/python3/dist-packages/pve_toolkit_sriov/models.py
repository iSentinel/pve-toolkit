"""Structured models shared by CLI, API, planner, and executor."""

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class PreflightReport:
    """Read-only host readiness report."""

    ready: bool
    cpu_vendor: str
    missing_packages: list[str] = field(default_factory=list)
    missing_recommended_packages: list[str] = field(default_factory=list)
    missing_iommu_params: list[str] = field(default_factory=list)
    missing_modules: list[str] = field(default_factory=list)
    boot: dict[str, Any] = field(default_factory=dict)
    firmware_query_error: str | None = None
    firmware: list[dict[str, Any]] = field(default_factory=list)
    firmware_tool: str = "none"
    firmware_update_supported: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Return JSON-ready data."""
        return asdict(self)


@dataclass(frozen=True)
class AdapterRequest:
    """Desired runtime and firmware state for one Physical Function."""

    pci: str
    vf_count: int
    mac_prefix: str = ""
    reset_vfs: bool = True
    firmware_enabled: bool | None = None
    firmware_num_vfs: int | None = None


@dataclass(frozen=True)
class PlanAction:
    """One planned host change."""

    kind: str
    description: str
    destructive: bool = False


@dataclass(frozen=True)
class AdapterPlan:
    """Validated change plan for one adapter."""

    pci: str
    firmware_pci: str
    iface: str
    vf_count: int
    mac_prefix: str
    reset_vfs: bool
    firmware_query_ok: bool
    firmware_sriov_supported: bool
    firmware_sriov_enabled: bool
    firmware_num_vfs: str
    desired_firmware_enabled: bool
    desired_firmware_num_vfs: int
    current_vfs: int | None
    max_vfs: int | None
    actions: list[PlanAction]
    reboot_required: bool
    deferred_runtime_apply: bool

    @property
    def noop(self) -> bool:
        """Return True when no host change is required."""
        return not self.actions

    def to_dict(self) -> dict[str, Any]:
        """Return JSON-ready data."""
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "AdapterPlan":
        """Rebuild an immutable plan previously emitted by ``to_dict``."""
        payload = dict(value)
        payload["actions"] = [
            item if isinstance(item, PlanAction) else PlanAction(**item)
            for item in payload.get("actions", [])
        ]
        return cls(**payload)


@dataclass(frozen=True)
class ApplyResult:
    """Result returned after applying a validated plan."""

    pci: str
    iface: str
    changed: bool
    reboot_required: bool
    runtime_applied: bool
    message: str

    def to_dict(self) -> dict[str, Any]:
        """Return JSON-ready data."""
        return asdict(self)
