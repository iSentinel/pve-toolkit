#!/usr/bin/python3
"""Initialize and inspect a deterministic PVE8/PVE9 live RC evidence workspace."""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import re
import subprocess
from typing import Any

PLATFORMS = {"pve8": (8, "pve8-preview"), "pve9": (9, "pve9")}
PROFILES = ("install-remove", "upgrade")
NODES = (2, 3)
VNVME_PHASES = (
    "baseline", "after-storage-move", "after-offline-migration",
    "after-restore", "after-interrupted-operation",
)


def load_sibling(filename: str, name: str):
    """Import one sibling release tool without relying on process sys.path."""
    path = Path(__file__).with_name(filename)
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load helper: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PREFLIGHT = load_sibling("live_rc_preflight.py", "pve_toolkit_live_rc_preflight")
LIFECYCLE = load_sibling("live_rc_lifecycle.py", "pve_toolkit_live_rc_lifecycle")
ACCEPTANCE = load_sibling("live_rc_acceptance.py", "pve_toolkit_live_rc_acceptance")


def load_manifest(path: Path, platform: str) -> dict[str, Any]:
    """Refuse unqualified legacy workspace access before I/O."""
    raise ValueError("QA workspace qualification is pending")


def workspace_record(args: argparse.Namespace, manifests: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Refuse unqualified legacy workspace access before I/O."""
    raise ValueError("QA workspace qualification is pending")


def write_if_same_or_new(path: Path, payload: str, force: bool) -> None:
    """Refuse unqualified legacy workspace access before I/O."""
    raise ValueError("QA workspace qualification is pending")


def create_layout(root: Path) -> None:
    """Refuse unqualified legacy workspace access before I/O."""
    raise ValueError("QA workspace qualification is pending")


def validate_workspace_targets(targets: dict[Path, str], force: bool) -> None:
    """Refuse unqualified legacy workspace access before I/O."""
    raise ValueError("QA workspace qualification is pending")


def init(args: argparse.Namespace) -> dict[str, Any]:
    """Reject retired qualification contracts before accessing host or evidence."""
    raise ValueError("Native SAN qualification is pending")


def load_workspace(root: Path) -> dict[str, Any]:
    """Reject retired qualification contracts before accessing host or evidence."""
    raise ValueError("Native SAN qualification is pending")


def lifecycle_action(root: Path, platform: str, nodes: int, profile: str) -> str | None:
    """Refuse unqualified legacy workspace access before I/O."""
    raise ValueError("QA workspace qualification is pending")


def fault_action(root: Path, platform: str) -> str | None:
    """Refuse unqualified legacy workspace access before I/O."""
    raise ValueError("QA workspace qualification is pending")


def sriov_actions(root: Path, platform: str, config: dict[str, Any]) -> list[str]:
    """Refuse unqualified legacy workspace access before I/O."""
    raise ValueError("QA workspace qualification is pending")


def timesync_actions(root: Path, platform: str, vms: list[str]) -> list[str]:
    """Refuse unqualified legacy workspace access before I/O."""
    raise ValueError("QA workspace qualification is pending")


def vnvme_action(root: Path, platform: str, vmid: str) -> str | None:
    """Refuse unqualified legacy workspace access before I/O."""
    raise ValueError("QA workspace qualification is pending")


def native_storage_action(root: Path) -> str | None:
    """Report the outstanding native SAN qualification gate."""
    return "Native SAN qualification is pending"


def validate_native_storage_import(report: dict[str, Any]) -> None:
    """Reject retired qualification contracts before accessing host or evidence."""
    raise ValueError("Native SAN qualification is pending")


def normalized_native_storage(report: dict[str, Any]) -> dict[str, Any]:
    """Reject retired qualification contracts before accessing host or evidence."""
    raise ValueError("Native SAN qualification is pending")


def import_native_storage(root: Path, report_path: Path, force: bool = False) -> dict[str, Any]:
    """Reject retired qualification contracts before accessing host or evidence."""
    raise ValueError("Native SAN qualification is pending")


def append_module_actions(actions: list[dict[str, str]], root: Path,
                          platform: str, config: dict[str, Any]) -> None:
    """Refuse unqualified legacy workspace access before I/O."""
    raise ValueError("QA workspace qualification is pending")


def status(root: Path) -> dict[str, Any]:
    """Refuse unqualified legacy workspace access before I/O."""
    raise ValueError("QA workspace qualification is pending")



def detect_sriov_inventory() -> tuple[int, int]:
    """Refuse unqualified legacy workspace access before I/O."""
    raise ValueError("QA workspace qualification is pending")


def detect_sriov_expectations() -> tuple[int, int]:
    """Refuse unqualified legacy workspace access before I/O."""
    raise ValueError("QA workspace qualification is pending")


def detect_local_platform() -> str:
    """Refuse unqualified legacy workspace access before I/O."""
    raise ValueError("QA workspace qualification is pending")


def sriov_pair(expected_pfs: int, min_enabled_vfs: int) -> dict[str, int]:
    """Return one validated SR-IOV expectation pair."""
    if expected_pfs < 1 or min_enabled_vfs < 1:
        raise ValueError("SR-IOV expectation counts must be positive")
    return {"expected_pfs": expected_pfs, "min_enabled_vfs": min_enabled_vfs}


def resolve_init_expectations(args: argparse.Namespace) -> None:
    """Refuse unqualified legacy workspace access before I/O."""
    raise ValueError("QA workspace qualification is pending")


def sriov_config_for(workspace: dict[str, Any], platform: str) -> dict[str, int] | None:
    """Return one platform SR-IOV config while accepting legacy flat workspaces."""
    config = workspace.get("sriov") or {}
    if "expected_pfs" in config:
        return config
    value = config.get(platform)
    return value if isinstance(value, dict) else None


def load_sriov_probe(path: Path) -> tuple[str, dict[str, int]]:
    """Refuse unqualified legacy workspace access before I/O."""
    raise ValueError("QA workspace qualification is pending")


def configure_sriov(args: argparse.Namespace) -> dict[str, Any]:
    """Refuse unqualified legacy workspace access before I/O."""
    raise ValueError("QA workspace qualification is pending")


def module_config_for(workspace: dict[str, Any], platform: str) -> dict[str, Any]:
    """Return one platform VM-module config while accepting legacy flat workspaces."""
    modules = workspace.get("modules") or {}
    row = modules.get(platform) if isinstance(modules, dict) else None
    if isinstance(row, dict):
        return {
            "timesync_vms": list(row.get("timesync_vms") or []),
            "virtual_nvme_vmid": str(row.get("virtual_nvme_vmid") or ""),
        }
    return {
        "timesync_vms": list(workspace.get("timesync_vms") or []),
        "virtual_nvme_vmid": str(workspace.get("virtual_nvme_vmid") or ""),
    }


def module_configs(workspace: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return normalized PVE8/PVE9 VM-module configs for safe updates."""
    return {platform: module_config_for(workspace, platform) for platform in PLATFORMS}


def configure_modules(args: argparse.Namespace) -> dict[str, Any]:
    """Refuse unqualified legacy workspace access before I/O."""
    raise ValueError("QA workspace qualification is pending")



def probe_sriov() -> dict[str, Any]:
    """Refuse unqualified legacy workspace access before I/O."""
    raise ValueError("QA workspace qualification is pending")

def discover_vms() -> dict[str, Any]:
    """Refuse unqualified legacy workspace access before I/O."""
    raise ValueError("QA workspace qualification is pending")

def add_init_args(parser: argparse.ArgumentParser) -> None:
    """Register deterministic workspace initialization arguments."""
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--pve8-manifest", type=Path, required=True)
    parser.add_argument("--pve9-manifest", type=Path, required=True)
    parser.add_argument("--sriov-expected-pfs", type=int)
    parser.add_argument("--sriov-min-enabled-vfs", type=int)
    parser.add_argument("--auto-detect-sriov", action="store_true")
    parser.add_argument("--timesync-vm", action="append", default=[])
    parser.add_argument("--virtual-nvme-vmid")
    parser.add_argument("--defer-vm-modules", action="store_true")
    parser.add_argument("--force", action="store_true")


def parse_timesync(values: list[str]) -> list[tuple[int, str]]:
    """Validate workspace Time Sync VMID:mode expectations."""
    valid = {"vmclock", "kvm", "hardware"}
    result = []
    for value in values:
        vmid, sep, mode = str(value).partition(":")
        if not sep or not vmid.isdigit() or mode not in valid:
            raise ValueError("--timesync-vm must use VMID:vmclock|kvm|hardware")
        result.append((int(vmid), mode))
    if not result:
        raise ValueError("at least one --timesync-vm is required")
    return result


def build_parser() -> argparse.ArgumentParser:
    """Create the live RC workspace command-line parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    init_parser = commands.add_parser("init")
    add_init_args(init_parser)
    status_parser = commands.add_parser("status")
    status_parser.add_argument("--root", type=Path, required=True)
    import_parser = commands.add_parser("import-native-storage")
    import_parser.add_argument("--root", type=Path, required=True)
    import_parser.add_argument("--report", type=Path, required=True)
    import_parser.add_argument("--force", action="store_true")
    configure = commands.add_parser("configure-modules")
    configure.add_argument("--root", type=Path, required=True)
    configure.add_argument("--platform", choices=("local", "pve8", "pve9"), default="local")
    configure.add_argument("--timesync-vm", action="append", default=[])
    configure.add_argument("--virtual-nvme-vmid")
    configure.add_argument("--force", action="store_true")
    sriov = commands.add_parser("configure-sriov")
    sriov.add_argument("--root", type=Path, required=True)
    sriov.add_argument("--platform", choices=sorted(PLATFORMS))
    sriov.add_argument("--expected-pfs", type=int)
    sriov.add_argument("--min-enabled-vfs", type=int)
    sriov.add_argument("--probe-report", type=Path)
    sriov.add_argument("--auto-detect", action="store_true")
    sriov.add_argument("--force", action="store_true")
    probe = commands.add_parser("probe-sriov")
    probe.add_argument("--output", type=Path)
    commands.add_parser("discover-vms")
    return parser


def main() -> int:
    """Disable the legacy workspace CLI before reading or writing state."""
    build_parser().parse_args()
    print(json.dumps({"ok": False, "code": "QA_MIGRATION_PENDING"}))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
