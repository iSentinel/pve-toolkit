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
    """Load one exact flavor manifest and validate its platform label."""
    data = json.loads(path.read_text())
    expected_label = PLATFORMS[platform][1]
    if data.get("artifact_label") != expected_label:
        raise ValueError(f"{platform} manifest artifact_label must be {expected_label}")
    ACCEPTANCE.manifest_versions(path)
    return data


def workspace_record(args: argparse.Namespace, manifests: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Build deterministic live-lab expectations stored with the workspace."""
    versions = {str(data.get("suite_version") or "") for data in manifests.values()}
    if len(versions) != 1 or not next(iter(versions), ""):
        raise ValueError("PVE8/PVE9 manifests must have one matching Suite version")
    sriov = getattr(args, "sriov_by_platform", None)
    if sriov is None:
        pair = sriov_pair(args.sriov_expected_pfs, args.sriov_min_enabled_vfs)
        sriov = {"pve8": dict(pair), "pve9": dict(pair)}
    module_row = {
        "timesync_vms": [f"{vmid}:{mode}" for vmid, mode in args.timesync_vm],
        "virtual_nvme_vmid": str(args.virtual_nvme_vmid or ""),
    }
    return {
        "schema": 2, "suite_version": next(iter(versions)), "sriov": sriov,
        "sriov_detection": getattr(args, "sriov_detection", {}),
        "modules": {"pve8": dict(module_row), "pve9": dict(module_row)},
    }


def write_if_same_or_new(path: Path, payload: str, force: bool) -> None:
    """Write deterministic metadata without silently replacing different state."""
    if path.exists() and path.read_text() != payload and not force:
        raise ValueError(f"workspace metadata differs: {path}; use --force to replace")
    PREFLIGHT.atomic_write(path, payload)


def create_layout(root: Path) -> None:
    """Create all expected platform/cluster/module evidence directories."""
    for platform in PLATFORMS:
        base = root / platform
        for nodes in NODES:
            for profile in PROFILES:
                (base / "lifecycle" / f"n{nodes}" / profile).mkdir(parents=True, exist_ok=True)
        (base / "fault-matrix").mkdir(parents=True, exist_ok=True)
        (base / "modules").mkdir(parents=True, exist_ok=True)
    (root / "native-storage").mkdir(parents=True, exist_ok=True)


def validate_workspace_targets(targets: dict[Path, str], force: bool) -> None:
    """Validate every metadata target before creating or changing workspace state."""
    for path, payload in targets.items():
        if path.exists() and path.read_text() != payload and not force:
            raise ValueError(f"workspace metadata differs: {path}; use --force to replace")


def init(args: argparse.Namespace) -> dict[str, Any]:
    """Reject retired qualification contracts before accessing host or evidence."""
    raise ValueError("Native SAN qualification is pending")


def load_workspace(root: Path) -> dict[str, Any]:
    """Reject retired qualification contracts before accessing host or evidence."""
    raise ValueError("Native SAN qualification is pending")


def lifecycle_action(root: Path, platform: str, nodes: int, profile: str) -> str | None:
    """Return the next lifecycle command when one session is incomplete."""
    directory = root / platform / "lifecycle" / f"n{nodes}" / profile
    state_path = directory / LIFECYCLE.STATE
    major = PLATFORMS[platform][0]
    if not state_path.is_file():
        return (f"python3 tools/live_rc_lifecycle.py start --directory {directory} --profile {profile} "
                f"--expected-pve-major {major} --expected-nodes {nodes}")
    try:
        state = LIFECYCLE.load_state(directory)
        summary = LIFECYCLE.summary(directory, state)
    except (OSError, ValueError, json.JSONDecodeError):
        return f"python3 tools/live_rc_lifecycle.py verify --directory {directory}"
    if not summary["complete"]:
        return f"python3 tools/live_rc_lifecycle.py capture --directory {directory}  # next: {summary['next_phase']}"
    if not LIFECYCLE.verify(directory)["ok"]:
        return f"python3 tools/live_rc_lifecycle.py verify --directory {directory}"
    return None


def fault_action(root: Path, platform: str) -> str | None:
    """Return the next storage-fault matrix command when coverage is incomplete."""
    directory = root / platform / "fault-matrix"
    manifest = directory / "qualification-matrix.json"
    report = directory / "qualification-report.json"
    if not manifest.is_file():
        return f"pve-toolkit-qualification-matrix init --root {directory}"
    if not report.is_file():
        return f"pve-toolkit-qualification-matrix status --root {directory} --output {report}"
    try:
        data = json.loads(report.read_text())
    except json.JSONDecodeError:
        return f"pve-toolkit-qualification-matrix status --root {directory} --output {report}"
    return None if data.get("passed") == 72 and data.get("completed") == 72 else f"continue 72-case matrix under {directory}/cases"


def sriov_actions(root: Path, platform: str, config: dict[str, Any]) -> list[str]:
    """Return missing SR-IOV baseline/reboot evidence commands."""
    modules = root / platform / "modules"
    baseline = modules / "sriov-baseline.json"
    after = modules / "sriov-after-reboot.json"
    options = f"--expected-pfs {config['expected_pfs']} --min-enabled-vfs {config['min_enabled_vfs']}"
    baseline_ok = False
    if baseline.is_file():
        try:
            baseline_ok = json.loads(baseline.read_text()).get("ok") is True
        except (OSError, ValueError, AttributeError):
            pass
    if not baseline_ok:
        return [f"python3 tools/live_sriov_qualification.py --phase baseline {options} --output {baseline}"]
    after_ok = False
    if after.is_file():
        try:
            record = json.loads(after.read_text())
            previous = json.loads(baseline.read_text())
            after_ok = record.get("ok") is True and record.get("baseline_sha256") == previous.get("evidence_sha256") and bool(previous.get("evidence_sha256"))
        except (OSError, ValueError, AttributeError):
            pass
    if not after_ok:
        return [f"python3 tools/live_sriov_qualification.py --phase after-reboot --baseline {baseline} {options} --output {after}"]
    return []


def timesync_actions(root: Path, platform: str, vms: list[str]) -> list[str]:
    """Return missing Time Sync baseline/reboot evidence commands."""
    modules = root / platform / "modules"
    baseline = modules / "timesync-baseline.json"
    after = modules / "timesync-after-reboot.json"
    vm_args = " ".join(f"--vm {value}" for value in vms)
    if not baseline.is_file():
        return [f"python3 tools/live_timesync_qualification.py --phase baseline {vm_args} --output {baseline}"]
    if not after.is_file():
        return [f"python3 tools/live_timesync_qualification.py --phase after-reboot --baseline {baseline} {vm_args} --output {after}"]
    return []


def vnvme_action(root: Path, platform: str, vmid: str) -> str | None:
    """Return the next required package-owned Virtual NVMe evidence command."""
    directory = root / platform / "modules" / f"virtual-nvme-vm{vmid}"
    baseline = directory / "baseline.json"
    for phase in VNVME_PHASES:
        path = directory / f"{phase}.json"
        if path.is_file():
            continue
        option = "" if phase == "baseline" else f" --baseline {baseline}"
        return f"pve-toolkit-vnvme-qualify --vmid {vmid} --phase {phase}{option} --output {path}"
    return None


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
    """Append missing module qualification actions for one platform."""
    sriov = sriov_config_for(config, platform)
    if sriov:
        for command in sriov_actions(root, platform, sriov):
            actions.append({"platform": platform, "section": "modules/sriov", "command": command})
    else:
        detection = config.get("sriov_detection") or {}
        deferred = detection.get("platform") == platform and detection.get("deferred")
        instruction = (
            "enable SR-IOV VFs on the selected qualification host, then rerun the read-only probe"
            if deferred else "run the read-only SR-IOV probe on the selected qualification host"
        )
        actions.append({
            "platform": platform, "section": "modules/sriov-config",
            "command": ("python3 tools/live_rc_workspace.py probe-sriov "
                        f"--output /tmp/{platform}-sriov-probe.json  # run on a {platform} host"),
            "operator_instruction": instruction,
        })
    module_config = module_config_for(config, platform)
    if module_config["timesync_vms"]:
        for command in timesync_actions(root, platform, module_config["timesync_vms"]):
            actions.append({"platform": platform, "section": "modules/timesync", "command": command})
    else:
        actions.append({"platform": platform, "section": "modules/timesync-config",
                        "command": "python3 tools/live_rc_workspace.py discover-vms"})
    if module_config["virtual_nvme_vmid"]:
        vnvme = vnvme_action(root, platform, module_config["virtual_nvme_vmid"])
        if vnvme:
            actions.append({"platform": platform, "section": "modules/virtual-nvme", "command": vnvme})
    else:
        actions.append({"platform": platform, "section": "modules/virtual-nvme-config",
                        "command": "python3 tools/live_rc_workspace.py discover-vms"})


def status(root: Path) -> dict[str, Any]:
    """Return actionable missing-evidence commands for one initialized workspace."""
    root = root.resolve()
    config = load_workspace(root)
    actions = []
    for platform in PLATFORMS:
        for nodes in NODES:
            for profile in PROFILES:
                action = lifecycle_action(root, platform, nodes, profile)
                if action:
                    actions.append({"platform": platform, "section": f"lifecycle/n{nodes}/{profile}", "command": action})
        fault = fault_action(root, platform)
        if fault:
            actions.append({"platform": platform, "section": "fault-matrix", "command": fault})
        append_module_actions(actions, root, platform, config)
    native = native_storage_action(root)
    if native:
        actions.append({"platform": "all", "section": "native-storage", "command": native})
    return {"ok": not actions, "root": str(root), "suite_version": config["suite_version"], "next_actions": actions}



def detect_sriov_inventory() -> tuple[int, int]:
    """Return local PF count and currently enabled VF count without mutating hardware."""
    result = subprocess.run(["pve-toolkit-sriovctl", "status"], text=True, capture_output=True, check=False, timeout=30)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip() or f"exit {result.returncode}"
        raise RuntimeError(f"pve-toolkit-sriovctl status failed: {detail}")
    data = json.loads(result.stdout)
    adapters = data.get("adapters") or []
    if not adapters:
        return 0, 0
    enabled = sum(int(row.get("current_vfs") or 0) for row in adapters)
    return len(adapters), enabled


def detect_sriov_expectations() -> tuple[int, int]:
    """Return qualification-ready local PF/VF expectations."""
    expected, enabled = detect_sriov_inventory()
    if expected < 1:
        raise ValueError("SR-IOV auto-detection found no PF adapters")
    if enabled < 1:
        raise ValueError("SR-IOV auto-detection found no enabled VFs")
    return expected, enabled


def detect_local_platform() -> str:
    """Return the local Proxmox major as a supported workspace platform key."""
    result = subprocess.run(["pveversion"], text=True, capture_output=True, check=False, timeout=30)
    text = (result.stdout or result.stderr).strip()
    match = re.search(r"pve-manager/(8|9)\.", text)
    if result.returncode != 0 or not match:
        raise RuntimeError(f"cannot determine local PVE major from pveversion: {text}")
    return f"pve{match.group(1)}"


def sriov_pair(expected_pfs: int, min_enabled_vfs: int) -> dict[str, int]:
    """Return one validated SR-IOV expectation pair."""
    if expected_pfs < 1 or min_enabled_vfs < 1:
        raise ValueError("SR-IOV expectation counts must be positive")
    return {"expected_pfs": expected_pfs, "min_enabled_vfs": min_enabled_vfs}


def resolve_init_expectations(args: argparse.Namespace) -> None:
    """Resolve safe per-platform init expectations without shell placeholders."""
    args.sriov_by_platform = {"pve8": None, "pve9": None}
    if args.auto_detect_sriov:
        platform = detect_local_platform()
        expected, enabled = detect_sriov_inventory()
        args.sriov_detection = {
            "platform": platform, "expected_pfs": expected,
            "enabled_vfs": enabled, "deferred": enabled < 1,
        }
        if expected > 0 and enabled > 0:
            args.sriov_by_platform[platform] = sriov_pair(expected, enabled)
    elif args.sriov_expected_pfs is None or args.sriov_min_enabled_vfs is None:
        raise ValueError("use --auto-detect-sriov or provide both SR-IOV expectation counts")
    else:
        pair = sriov_pair(args.sriov_expected_pfs, args.sriov_min_enabled_vfs)
        args.sriov_by_platform = {"pve8": dict(pair), "pve9": dict(pair)}
    if args.timesync_vm:
        args.timesync_vm = parse_timesync(args.timesync_vm)
    elif not args.defer_vm_modules:
        raise ValueError("provide --timesync-vm or use --defer-vm-modules")
    if not args.virtual_nvme_vmid and not args.defer_vm_modules:
        raise ValueError("provide --virtual-nvme-vmid or use --defer-vm-modules")


def sriov_config_for(workspace: dict[str, Any], platform: str) -> dict[str, int] | None:
    """Return one platform SR-IOV config while accepting legacy flat workspaces."""
    config = workspace.get("sriov") or {}
    if "expected_pfs" in config:
        return config
    value = config.get(platform)
    return value if isinstance(value, dict) else None


def load_sriov_probe(path: Path) -> tuple[str, dict[str, int]]:
    """Load one read-only SR-IOV probe report for workspace configuration."""
    data = json.loads(path.read_text())
    platform = str(data.get("platform") or "")
    if not data.get("ok") or platform not in PLATFORMS:
        raise ValueError("SR-IOV probe report is not a supported PASS record")
    if not data.get("qualifiable", True):
        raise ValueError("SR-IOV probe has no enabled VFs; enable VFs before qualification")
    value = sriov_pair(int(data.get("expected_pfs") or 0),
                       int(data.get("min_enabled_vfs") or 0))
    return platform, value


def configure_sriov(args: argparse.Namespace) -> dict[str, Any]:
    """Set one platform SR-IOV expectation from a probe, local detection, or counts."""
    path = args.root.resolve() / "workspace.json"
    data = json.loads(path.read_text())
    platform = args.platform
    if args.probe_report:
        probed_platform, value = load_sriov_probe(args.probe_report)
        if platform and platform != probed_platform:
            raise ValueError(f"probe platform is {probed_platform}, not requested {platform}")
        platform = probed_platform
    elif args.auto_detect:
        local = detect_local_platform()
        if platform and local != platform:
            raise ValueError(f"local platform is {local}, not requested {platform}")
        platform = platform or local
        expected, enabled = detect_sriov_expectations()
        value = sriov_pair(expected, enabled)
    else:
        if not platform or args.expected_pfs is None or args.min_enabled_vfs is None:
            raise ValueError("provide --probe-report, --auto-detect, or platform plus both counts")
        value = sriov_pair(args.expected_pfs, args.min_enabled_vfs)
    current = sriov_config_for(data, platform)
    if current and current != value and not args.force:
        raise ValueError(f"{platform} SR-IOV expectations differ; use --force to replace")
    existing = data.get("sriov") or {}
    if "expected_pfs" in existing:
        existing = {"pve8": dict(existing), "pve9": dict(existing)}
    existing[platform] = value
    data["sriov"] = existing
    PREFLIGHT.atomic_write(path, json.dumps(data, indent=2, sort_keys=True) + "\n")
    return {"ok": True, "platform": platform, "sriov": value}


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
    """Set deferred VM-specific qualification inputs for one PVE platform."""
    path = args.root.resolve() / "workspace.json"
    data = load_workspace(args.root)
    platform = detect_local_platform() if args.platform == "local" else args.platform
    updates = {}
    if args.timesync_vm:
        updates["timesync_vms"] = [f"{vmid}:{mode}" for vmid, mode in parse_timesync(args.timesync_vm)]
    if args.virtual_nvme_vmid:
        updates["virtual_nvme_vmid"] = str(args.virtual_nvme_vmid)
    if not updates:
        raise ValueError("provide --timesync-vm and/or --virtual-nvme-vmid")
    configs = module_configs(data)
    current = configs[platform]
    for key, value in updates.items():
        if current.get(key) not in (None, "", []) and current.get(key) != value and not args.force:
            raise ValueError(f"{platform} {key} already differs; use --force to replace")
        current[key] = value
    data["modules"] = configs
    data.pop("timesync_vms", None)
    data.pop("virtual_nvme_vmid", None)
    PREFLIGHT.atomic_write(path, json.dumps(data, indent=2, sort_keys=True) + "\n")
    return {"ok": True, "root": str(args.root.resolve()), "platform": platform,
            "configured": sorted(updates)}



def probe_sriov() -> dict[str, Any]:
    """Return local read-only SR-IOV inventory, including a deferred zero-VF state."""
    platform = detect_local_platform()
    expected, enabled = detect_sriov_inventory()
    return {
        "ok": True, "platform": platform, "expected_pfs": expected,
        "min_enabled_vfs": enabled, "qualifiable": expected > 0 and enabled > 0,
    }

def discover_vms() -> dict[str, Any]:
    """Return read-only local Proxmox VM candidates for module qualification."""
    host = subprocess.run(["hostname", "-s"], text=True, capture_output=True, check=False, timeout=30)
    node = host.stdout.strip()
    if host.returncode != 0 or not node:
        detail = (host.stderr or host.stdout).strip() or f"exit {host.returncode}"
        raise RuntimeError(f"cannot determine local Proxmox node: {detail}")
    result = subprocess.run(
        ["pvesh", "get", f"/nodes/{node}/qemu", "--output-format", "json"],
        text=True, capture_output=True, check=False,
     timeout=30)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip() or f"exit {result.returncode}"
        raise RuntimeError(f"cannot list local VMs: {detail}")
    rows = json.loads(result.stdout)
    candidates = []
    for row in rows if isinstance(rows, list) else []:
        candidates.append({
            "vmid": int(row.get("vmid") or 0), "name": str(row.get("name") or ""),
            "status": str(row.get("status") or ""), "template": bool(row.get("template")),
        })
    candidates.sort(key=lambda item: item["vmid"])
    return {"ok": True, "node": node, "candidates": candidates,
            "timesync_modes": ["vmclock", "kvm", "hardware"]}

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
