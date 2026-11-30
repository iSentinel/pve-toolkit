#!/usr/bin/python3
"""Run the complete PVE Toolkit live qualification from one entrypoint."""
from __future__ import annotations

import argparse
import fcntl
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time
from typing import Any

from loguru import logger
sys.path.insert(0, str(Path(__file__).resolve().parent))
from qa_automation_contract import read_policy, digest as automation_digest, typed_next
from qa_browser_evidence import verify_signed

INTERNAL_ACTION_TIMEOUT = 15 * 60  # Full evidence actions can contain many bounded probes.
KIT_ROOT = Path(__file__).resolve().parents[1]
def suite_version() -> str:
    """Return the Suite version embedded in the qualification manifests."""
    for name in ("pve9.json",):
        path = KIT_ROOT / "manifests" / name
        if not path.is_file():
            continue
        try:
            return str(json.loads(path.read_text()).get("suite_version") or "")
        except (OSError, json.JSONDecodeError):
            continue
    return "unknown"


SUITE_VERSION = suite_version()
DEFAULT_NATIVE = KIT_ROOT / f"docs/field-evidence/{SUITE_VERSION}-native-storage-live-acceptance.json"


def load_sibling(filename: str, name: str):
    """Import one internal helper shipped in the qualification kit."""
    path = Path(__file__).with_name(filename)
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load helper: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


WORKSPACE = load_sibling("live_rc_workspace.py", "pve_toolkit_final_workspace")
CAMPAIGN = load_sibling("live_rc_campaign.py", "pve_toolkit_final_campaign")
FRAGMENT = load_sibling("live_rc_evidence_fragment.py", "pve_toolkit_final_fragment")
PROMOTION = load_sibling("live_rc_promotion.py", "pve_toolkit_final_promotion")
READINESS = load_sibling("release_readiness.py", "pve_toolkit_final_readiness")
PREFLIGHT = load_sibling("live_rc_preflight.py", "pve_toolkit_final_preflight")
TIMESYNC = load_sibling("live_timesync_qualification.py", "pve_toolkit_final_timesync")
NATIVE = load_sibling("live_native_storage_acceptance.py", "pve_toolkit_final_native_storage")
NATIVE_CLUSTER = load_sibling("live_native_storage_cluster_acceptance.py", "pve_toolkit_final_native_cluster")


def configure_logging(verbose: bool) -> None:
    """Configure compact stderr logging without polluting JSON stdout."""
    logger.remove()
    level = "DEBUG" if verbose else "INFO"
    logger.add(sys.stderr, level=level, format="{time:HH:mm:ss} | {level:<7} | {message}")


def local_node_name() -> str:
    """Return the short hostname used for local readiness provenance."""
    result = subprocess.run(["hostname", "-s"], text=True, capture_output=True, check=False, timeout=30)
    node = result.stdout.strip()
    if result.returncode != 0 or not node:
        detail = (result.stderr or result.stdout).strip() or f"exit {result.returncode}"
        raise RuntimeError(f"cannot determine local node: {detail}")
    return node


def node_key(node: str) -> str:
    """Return a short stable identifier for one lab node."""
    return hashlib.sha256(node.encode()).hexdigest()[:12]


def readiness_path(root: Path, platform: str, node: str) -> Path:
    """Return the platform-owned node-readiness evidence path."""
    return root / platform / "node-readiness" / f"{node_key(node)}.json"


def cluster_nodes() -> list[str]:
    """Return online same-cluster node names, falling back to the local node."""
    try:
        result = subprocess.run(
            ["pvesh", "get", "/cluster/status", "--output-format", "json"],
            text=True, capture_output=True, check=False,
         timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return [local_node_name()]
    if result.returncode != 0:
        return [local_node_name()]
    try:
        rows = json.loads(result.stdout)
    except json.JSONDecodeError:
        return [local_node_name()]
    names = [str(row.get("name") or "") for row in rows if row.get("type") == "node" and row.get("online")]
    return sorted({name for name in names if name}) or [local_node_name()]


def sriov_probe_from_status(status: dict[str, Any], platform: str) -> dict[str, Any]:
    """Convert pve-toolkit-sriovctl status JSON into the bounded readiness contract."""
    adapters = status.get("adapters") or []
    enabled = sum(int(row.get("current_vfs") or 0) for row in adapters)
    return {
        "ok": True, "platform": platform, "expected_pfs": len(adapters),
        "min_enabled_vfs": enabled, "qualifiable": bool(adapters) and enabled > 0,
    }


def peer_sriov_probe(node: str, platform: str) -> dict[str, Any]:
    """Read local SR-IOV through native node proxy, avoiding raw-hostname DNS SSH."""
    try:
        result = subprocess.run(["pvesh", "get", f"/nodes/{node}/scan/pve-toolkit-qa-prerequisites", "--output-format", "json"],
                                text=True, capture_output=True, check=False, timeout=60)
        if result.returncode:
            raise RuntimeError((result.stderr or result.stdout).strip()[:600] or f"exit {result.returncode}")
        data = json.loads(result.stdout)
        if not isinstance(data, dict) or data.get("node") != node or not isinstance(data.get("sriov"), dict):
            raise ValueError("Peer prerequisite API returned invalid node/SR-IOV evidence; update matching Suite/QA and recheck")
        return dict(data["sriov"], platform=platform)
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "platform": platform, "qualifiable": False, "error": str(exc)}


def peer_vm_candidates(node: str) -> dict[str, Any]:
    """Return read-only VM candidates for one same-cluster node via the PVE API."""
    try:
        result = subprocess.run(
            ["pvesh", "get", f"/nodes/{node}/qemu", "--output-format", "json"],
            text=True, capture_output=True, check=False,
         timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "node": node, "candidates": [], "error": str(exc)}
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip() or f"exit {result.returncode}"
        return {"ok": False, "node": node, "candidates": [], "error": detail}
    try:
        rows = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        return {"ok": False, "node": node, "candidates": [], "error": str(exc)}
    candidates = [{
        "vmid": int(row.get("vmid") or 0), "name": str(row.get("name") or ""),
        "status": str(row.get("status") or ""), "template": bool(row.get("template")),
    } for row in rows if isinstance(row, dict)]
    return {"ok": True, "node": node, "candidates": sorted(candidates, key=lambda row: row["vmid"])}


def capture_cluster_readiness(args: argparse.Namespace, actions: list[str]) -> list[dict[str, Any]]:
    """Capture read-only readiness for every reachable node in the local PVE cluster."""
    platform = WORKSPACE.detect_local_platform()
    records = []
    for node in cluster_nodes() if args.scan_cluster else [local_node_name()]:
        record = {
            "schema": 1, "kind": "pve-toolkit-live-node-readiness",
            "suite_version": SUITE_VERSION, "platform": platform, "node": node,
            "node_id": node_key(node), "sriov": peer_sriov_probe(node, platform),
            "vm_candidates": peer_vm_candidates(node),
        }
        path = readiness_path(args.root, platform, node)
        path.parent.mkdir(parents=True, exist_ok=True)
        PREFLIGHT.atomic_write(path, json.dumps(record, indent=2, sort_keys=True) + "\n")
        records.append(record)
    actions.append(f"{platform}-cluster-readiness")
    return records


def readiness_records(root: Path, platform: str) -> list[dict[str, Any]]:
    """Load all valid node-readiness records imported for one platform."""
    directory = root / platform / "node-readiness"
    rows = []
    for path in sorted(directory.glob("*.json")) if directory.is_dir() else []:
        try:
            row = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if row.get("kind") == "pve-toolkit-live-node-readiness" and row.get("platform") == platform:
            rows.append(row)
    return rows


def readiness_summary(root: Path, platform: str) -> dict[str, Any]:
    """Return compact same-platform readiness and deterministic recommendations."""
    rows = readiness_records(root, platform)
    sriov = [row for row in rows if (row.get("sriov") or {}).get("qualifiable")]
    vm_rows = [row for row in rows if (row.get("vm_candidates") or {}).get("candidates")]
    sriov.sort(key=lambda row: (-int((row.get("sriov") or {}).get("min_enabled_vfs") or 0), str(row.get("node"))))
    vm_rows.sort(key=lambda row: str(row.get("node")))
    return {
        "nodes_seen": len(rows),
        "sriov_ready_nodes": [row.get("node") for row in sriov],
        "vm_ready_nodes": [row.get("node") for row in vm_rows],
        "recommended_sriov_node": (sriov[0].get("node") if sriov else ""),
        "recommended_vm_node": (vm_rows[0].get("node") if vm_rows else ""),
    }


def namespace(**values: Any) -> argparse.Namespace:
    """Return a small Namespace for calling existing validated helper APIs."""
    return argparse.Namespace(**values)


def workspace_init_args(args: argparse.Namespace) -> argparse.Namespace:
    """Build shell-safe workspace initialization arguments."""
    return namespace(
        root=args.root, pve8_manifest=args.pve8_manifest, pve9_manifest=args.pve9_manifest,
        sriov_expected_pfs=None, sriov_min_enabled_vfs=None, auto_detect_sriov=True,
        timesync_vm=[], virtual_nvme_vmid=None, defer_vm_modules=True, force=False,
    )


class WorkspaceProvenanceError(ValueError):
    """Historical QA state must never be relabeled or overwritten by this kit."""


def manifest_identity(path: Path) -> str:
    """Compare JSON meaning while rejecting ambiguous or malformed manifests."""
    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate manifest key: " + key)
            result[key] = value
        return result

    def invalid_constant(value):
        raise ValueError("Invalid JSON constant: " + value)

    data = json.loads(path.read_text(), object_pairs_hook=unique_object, parse_constant=invalid_constant)
    if not isinstance(data, dict):
        raise ValueError("Manifest must be a JSON object")
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def require_current_workspace(args: argparse.Namespace, workspace: dict[str, Any]) -> None:
    """Prevent historical evidence or changed matrices from qualifying a newer kit."""
    if workspace.get("suite_version") != SUITE_VERSION:
        raise WorkspaceProvenanceError(
            f"Historical QA workspace is Suite {workspace.get('suite_version')}; current kit is {SUITE_VERSION}. "
            "Evidence and manifests were preserved. Select a new --root for current-release qualification."
        )
    for platform, source in (("pve8", args.pve8_manifest), ("pve9", args.pve9_manifest)):
        target = args.root / platform / "manifest.json"
        try:
            matching = manifest_identity(source) == manifest_identity(target)
        except (OSError, ValueError, UnicodeError):
            matching = False
        if not matching:
            raise WorkspaceProvenanceError(
                f"QA {platform} manifest differs from this kit. Evidence was preserved; "
                "select a new --root to qualify the changed package matrix."
            )


def ensure_workspace(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    """Initialize or validate the live workspace without destroying partial evidence."""
    actions: list[str] = []
    doctor = CAMPAIGN.doctor(args.root)
    if doctor.get("workspace_ok"):
        workspace = WORKSPACE.load_workspace(args.root)
        require_current_workspace(args, workspace)
        return workspace, actions
    logger.info("Workspace state is {}; attempting safe init/resume", doctor.get("state"))
    init_args = workspace_init_args(args)
    WORKSPACE.resolve_init_expectations(init_args)
    WORKSPACE.init(init_args)
    actions.append("workspace-init")
    return WORKSPACE.load_workspace(args.root), actions


def ensure_native_storage(args: argparse.Namespace, actions: list[str]) -> None:
    """Import the already accepted native-storage proof when missing."""
    target = args.root / "native-storage/native-storage-cluster-acceptance.json"
    if target.is_file() or not args.native_storage_report.is_file():
        return
    WORKSPACE.import_native_storage(args.root, args.native_storage_report, False)
    actions.append("native-storage-import")



def local_manifest(args: argparse.Namespace, platform: str) -> Path:
    """Return the exact manifest matching one local PVE major."""
    return args.pve8_manifest if platform == "pve8" else args.pve9_manifest


def capture_native_storage_local(args: argparse.Namespace, actions: list[str]) -> None:
    """Capture local host prerequisites plus explicit browser provenance."""
    platform = WORKSPACE.detect_local_platform()
    manifest = json.loads(local_manifest(args, platform).read_text())
    host = NATIVE.evaluate_host(manifest, NATIVE.INDEX.read_text(), NATIVE.STORAGE_JS.read_text())
    verified=getattr(args,"_browser_verification",{})
    browser = NATIVE.browser_result(bool(verified.get("verified")), "Signed browser evidence "+str(verified.get("reference","")) if verified else "Legacy boolean/note is an operator claim, not verified browser evidence")
    report = NATIVE.final_result(host, browser)
    directory = args.root / platform / "native-storage"
    directory.mkdir(parents=True, exist_ok=True)
    host_path = directory / NATIVE.node_evidence_name(platform, str(host.get("node") or local_node_name()))
    PREFLIGHT.atomic_write(host_path, json.dumps(report, indent=2, sort_keys=True) + "\n")
    proof = {
        "schema": 1, "kind": "pve-toolkit-native-storage-browser-proof",
        "suite_version": SUITE_VERSION, "platform": platform,
        "node_id": node_key(local_node_name()), "verified": bool(verified.get("verified")),
        "note": args.browser_native_storage_note.strip(), "expected_nodes": len(cluster_nodes()),
    }
    if verified:
        proof.update(verified_at=verified["verified_at"],policy_id=args.qa_lab_policy,policy_sha256=args.qa_policy_sha256,actor=args.qa_actor,campaign=args.qa_campaign,round=args.qa_round,evidence_reference=args.browser_evidence)
    proof_path = directory / f"browser-proof-{node_key(local_node_name())}.json"
    PREFLIGHT.atomic_write(proof_path, json.dumps(proof, indent=2, sort_keys=True) + "\n")
    actions.append(f"{platform}-native-storage-host")


def browser_proofs(root: Path, platform: str) -> list[dict[str, Any]]:
    """Load current-release browser proofs imported for one platform."""
    rows = []
    directory = root / platform / "native-storage"
    for path in sorted(directory.glob("browser-proof-*.json")) if directory.is_dir() else []:
        try:
            data = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if data.get("kind") == "pve-toolkit-native-storage-browser-proof" and data.get("suite_version") == SUITE_VERSION:
            try:
                policy=read_policy(data.get("policy_id"),actor=data.get("actor"),allow_expired=True)
                if automation_digest(policy)!=data.get("policy_sha256"):continue
                verify_signed(data.get("evidence_reference"),policy,kind="browser",campaign=data.get("campaign"),round_id=data.get("round"),admitted_at=data.get("verified_at"))
            except Exception:continue
            rows.append(data)
    return rows


def aggregate_native_storage(args: argparse.Namespace, actions: list[str]) -> None:
    """Build the dual-platform native-storage verdict when all fragments are present."""
    results = {}
    for platform in ("pve8", "pve9"):
        directory = args.root / platform / "native-storage"
        host_paths = sorted(directory.glob(f"{platform}-node-*-native-storage.json")) if directory.is_dir() else []
        proofs = browser_proofs(args.root, platform)
        if not host_paths or not proofs:
            return
        expected = {int(row.get("expected_nodes") or 0) for row in proofs if int(row.get("expected_nodes") or 0) > 0}
        if len(expected) != 1:
            return
        rows = [NATIVE_CLUSTER.load_evidence(path) for path in host_paths]
        verified = any(bool(row.get("verified")) for row in proofs)
        notes = sorted({str(row.get("note") or "") for row in proofs if row.get("note")})
        provenance = {"proof_count": len(proofs), "verified_count": sum(1 for row in proofs if row.get("verified"))}
        results[platform] = NATIVE_CLUSTER.platform_result(rows, expected.pop(), verified, "; ".join(notes), provenance)
    report = {
        "schema": 1, "kind": "pve-toolkit-native-storage-cluster-acceptance",
        "suite_version": SUITE_VERSION, "ok": all(row.get("ok") for row in results.values()),
        "platforms": results, "unknown_evidence": [],
    }
    target = args.root / "native-storage/native-storage-cluster-acceptance.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    PREFLIGHT.atomic_write(target, json.dumps(report, indent=2, sort_keys=True) + "\n")
    actions.append("native-storage-cluster-aggregate")

def configure_local_sriov(args: argparse.Namespace, workspace: dict[str, Any], actions: list[str]) -> None:
    """Refresh the local SR-IOV contract automatically when VFs are qualification-ready."""
    platform = WORKSPACE.detect_local_platform()
    if WORKSPACE.sriov_config_for(workspace, platform):
        return
    probe = WORKSPACE.probe_sriov()
    if not probe.get("qualifiable"):
        return
    config = namespace(
        root=args.root, platform=platform, probe_report=None, auto_detect=True,
        expected_pfs=None, min_enabled_vfs=None, force=False,
    )
    WORKSPACE.configure_sriov(config)
    actions.append(f"{platform}-sriov-config")


def local_vm_rows() -> list[dict[str, Any]]:
    """Return local non-template VM candidates sorted by VMID."""
    report = vm_candidates()
    rows = [row for row in report.get("candidates", []) if not row.get("template")]
    return sorted(rows, key=lambda row: int(row.get("vmid") or 0))


def detected_timesync_vm(rows: list[dict[str, Any]]) -> str:
    """Return one unambiguous healthy running Time Sync VM expectation."""
    running = [row for row in rows if row.get("status") == "running"]
    if len(running) != 1:
        return ""
    vmid = int(running[0].get("vmid") or 0)
    try:
        data = TIMESYNC.run_inspection([vmid])
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return ""
    guests = [row for row in data.get("guests", []) if int(row.get("vmid") or 0) == vmid]
    if len(guests) != 1 or not guests[0].get("sync_healthy"):
        return ""
    mode = str(guests[0].get("selected_mode") or "")
    return f"{vmid}:{mode}" if mode in {"vmclock", "kvm", "hardware"} else ""


def virtual_nvme_layout(vmid: int) -> dict[str, Any]:
    """Return read-only Virtual NVMe layout for one local VM candidate."""
    try:
        result = subprocess.run(
            ["pve-toolkit-vnvme", "layout", "--vmid", str(vmid)],
            text=True, capture_output=True, check=False,
         timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    if result.returncode not in (0, 2):
        return {}
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def detected_virtual_nvme_vmid(rows: list[dict[str, Any]]) -> str:
    """Return the sole VM with an existing read-only Virtual NVMe layout."""
    matches = []
    for row in rows:
        vmid = int(row.get("vmid") or 0)
        if vmid < 1:
            continue
        layout = virtual_nvme_layout(vmid)
        devices = ((layout.get("data") or {}).get("devices") or [])
        if layout.get("status") != "error" and devices:
            matches.append(str(vmid))
    return matches[0] if len(matches) == 1 else ""


def local_module_options(args: argparse.Namespace) -> tuple[list[str], str]:
    """Resolve explicit VM options plus safe unambiguous read-only auto-selection."""
    timesync = list(args.timesync_vm)
    virtual = str(args.virtual_nvme_vmid or "")
    if not args.auto_select_vms:
        return timesync, virtual
    rows = local_vm_rows()
    if not timesync:
        detected = detected_timesync_vm(rows)
        timesync = [detected] if detected else []
    if not virtual:
        virtual = detected_virtual_nvme_vmid(rows)
    return timesync, virtual


def configure_local_modules(args: argparse.Namespace, actions: list[str]) -> None:
    """Apply explicit or safely auto-detected VM inputs to the local PVE major."""
    timesync, virtual = local_module_options(args)
    if not timesync and not virtual:
        return
    config = namespace(
        root=args.root, platform="local", timesync_vm=timesync,
        virtual_nvme_vmid=virtual or None, force=False,
    )
    WORKSPACE.configure_modules(config)
    actions.append(f"{WORKSPACE.detect_local_platform()}-module-config")


def fragment_inputs(args: argparse.Namespace) -> list[Path]:
    """Return explicit and directory-discovered evidence fragments once each."""
    rows = [path.resolve() for path in args.import_fragment]
    if args.import_dir:
        rows.extend(sorted(args.import_dir.resolve().glob("*-evidence-fragment.tar.gz")))
    unique = []
    seen = set()
    for path in rows:
        if path not in seen:
            seen.add(path)
            unique.append(path)
    return unique


def import_fragments(args: argparse.Namespace, actions: list[str]) -> None:
    """Merge every supplied remote evidence fragment before verification."""
    for archive in fragment_inputs(args):
        report = FRAGMENT.import_fragment(args.root, archive)
        actions.append(f"import-{report['platform']}-fragment")


def prepare_campaign(args: argparse.Namespace, actions: list[str]) -> tuple[str, ...]:
    """Prepare non-destructive state for the requested platform scope."""
    platforms = CAMPAIGN.platform_scope(args.platform)
    CAMPAIGN.prepare(args.root, platforms)
    actions.append("campaign-prepare")
    return platforms


def export_local_fragment(args: argparse.Namespace, actions: list[str]) -> dict[str, Any]:
    """Export a deterministic local-platform evidence fragment for transfer."""
    platform = WORKSPACE.detect_local_platform()
    output = args.fragment_output or args.root / f"{platform}-evidence-fragment.tar.gz"
    report = FRAGMENT.export_fragment(args.root, platform, output.resolve())
    actions.append(f"export-{platform}-fragment")
    return report


def internal_action_command(next_row: dict[str, Any]) -> str | None:
    """Return the validated internal evidence command for one campaign action."""
    if next_row.get("campaign") == "lifecycle":
        return str(next_row.get("capture_command") or "") or None
    command = str(next_row.get("command") or "").split("  #", 1)[0].strip()
    if not command or next_row.get("section", "").endswith("-config"):
        return None
    return command


def auto_safe_action(next_row: dict[str, Any]) -> bool:
    """Return whether one host/guest baseline is safe to capture automatically."""
    if next_row.get("campaign") != "modules":
        return False
    command = internal_action_command(next_row) or ""
    safe_tools = ("live_sriov_qualification.py", "live_timesync_qualification.py")
    return "--phase baseline" in command and any(name in command for name in safe_tools)


def advance_safe_baselines(args: argparse.Namespace, platforms: tuple[str, ...],
                           actions: list[str], state: dict[str, Any]) -> dict[str, Any]:
    """Capture every immediately-safe module baseline before asking for lab changes."""
    current = state
    for _ in range(6):
        row = current.get("scoped", {}).get("next") or {}
        if not auto_safe_action(row):
            break
        automation_guard(args)
        result = execute_internal_action(row)
        if result.get("pending"):
            actions.append("await-module-preflight")
            return acceptance_state(args, platforms)
        actions.append("auto-module-baseline")
        logger.info("Captured safe baseline: {}", " ".join(result["argv"]))
        current = acceptance_state(args, platforms)
    return current


def pending_lifecycle_capture(argv: list[str], result: subprocess.CompletedProcess[str]) -> dict[str, Any] | None:
    """Translate a lifecycle state mismatch into an operator-action boundary."""
    if "live_rc_lifecycle.py" not in " ".join(argv) or "capture" not in argv:
        return None
    try:
        report = json.loads(result.stdout or "{}")
    except json.JSONDecodeError:
        return None
    if not report.get("waiting_for_operator"):
        return None
    return {"ok": False, "pending": True, "argv": argv, "report": report}


def execute_internal_action(next_row: dict[str, Any]) -> dict[str, Any]:
    """Execute exactly one read-only/session evidence action without using a shell."""
    command = internal_action_command(next_row)
    if not command:
        raise ValueError("next action requires configuration or a physical lab change before capture")
    argv = shlex.split(command)
    allowed = {"python3", "pve-toolkit-qualification-session",
               "pve-toolkit-qualification-matrix", "pve-toolkit-vnvme-qualify"}
    if not argv or Path(argv[0]).name not in allowed:
        raise ValueError(f"refusing unsupported internal action: {command}")
    if Path(argv[0]).name == "python3" and len(argv) > 1 and argv[1].startswith("tools/"):
        argv[1] = str(KIT_ROOT / argv[1])
    sriov_baseline = any(Path(value).name == "live_sriov_qualification.py" for value in argv) and "baseline" in argv
    if sriov_baseline and "--output" in argv:
        path = Path(argv[argv.index("--output") + 1])
        if path.is_file():
            history = path.parent / "baseline-history"
            history.mkdir(exist_ok=True)
            archive = history / (path.stem + "-" + hashlib.sha256(path.read_bytes()).hexdigest() + ".json")
            if not archive.exists():
                archive.write_bytes(path.read_bytes())
    result = subprocess.run(argv, text=True, capture_output=True, check=False, timeout=INTERNAL_ACTION_TIMEOUT)
    if result.returncode != 0:
        if sriov_baseline:
            try:
                diagnostic = json.loads(result.stdout)
            except (ValueError, TypeError):
                diagnostic = {}
            if diagnostic.get("phase") == "baseline" and diagnostic.get("ok") is False and diagnostic.get("preflight", {}).get("ready") is False:
                return {"pending": True, "argv": argv, "report": diagnostic}
        pending = pending_lifecycle_capture(argv, result)
        if pending:
            return pending
        detail = (result.stderr or result.stdout).strip() or f"exit {result.returncode}"
        raise RuntimeError(f"evidence action failed: {detail}")
    return {"ok": True, "argv": argv, "output": result.stdout.strip()}


def readiness_recommendation(args: argparse.Namespace, section: str) -> str:
    """Return a same-platform node recommendation only for configuration gaps."""
    if section not in {"modules/sriov-config", "modules/timesync-config",
                       "modules/virtual-nvme-config"}:
        return ""
    platform = WORKSPACE.detect_local_platform()
    summary = readiness_summary(args.root, platform)
    if section == "modules/sriov-config":
        return str(summary.get("recommended_sriov_node") or "")
    return str(summary.get("recommended_vm_node") or "")


def public_next_action(args: argparse.Namespace, status: dict[str, Any]) -> dict[str, Any] | None:
    """Translate internal campaign detail into one concise final-script action."""
    row = dict(status.get("next") or {})
    if not row:
        return None
    section = str(row.get("section") or "")
    result = {key: value for key, value in row.items() if key not in {"command", "capture_command"}}
    recommended = readiness_recommendation(args, section)
    if recommended:
        result["recommended_node"] = recommended
    if row.get("external_controller_required"):
        result["action_class"] = "external-controller-required"
        result["operator_instruction"] = (
            "finish install/remove/upgrade lifecycle with the standalone qualification kit; "
            "do not remove Suite while this in-product QA controller is running"
        )
        external_root = Path('/var/lib/pve-toolkit-qualification-' + SUITE_VERSION)
        external_script = Path('/opt/pve-toolkit-qualification-' + SUITE_VERSION + '/tools/pve_toolkit_suite_final_qualification.py')
        result["standalone_command"] = (
            "python3 " + shlex.quote(str(external_script)) + " --root " + shlex.quote(str(external_root)) +
            " --controller-mode standalone"
        )
        result["standalone_advance_command"] = result["standalone_command"] + " --advance"
        result["operator_instruction"] += "; extract the separate qualification kit in /opt and copy the stopped embedded workspace to " + str(external_root) + " first (see QA_SUPPORT.md)"
    elif section in {"modules/timesync-config", "modules/virtual-nvme-config"}:
        result["operator_instruction"] = "select a real VM from the reported candidates and rerun this same script with VM options"
    elif section == "modules/sriov-config":
        result["operator_instruction"] = row.get("operator_instruction") or "enable VFs, then rerun this same final script"
    else:
        result["operator_instruction"] = row.get("operator_instruction") or row.get("operator_action") or "prepare the requested lab state"
        result["continue_with"] = f"python3 tools/pve_toolkit_suite_final_qualification.py --root {args.root} --advance"
    return result


def acceptance_state(args: argparse.Namespace, platforms: tuple[str, ...]) -> dict[str, Any]:
    """Return platform-scoped campaign status plus the full fail-closed verdict."""
    defer_lifecycle = args.controller_mode == "embedded"
    scoped = CAMPAIGN.status(args.root, platforms, defer_lifecycle=defer_lifecycle)
    overall = CAMPAIGN.ACCEPTANCE.acceptance(args.root)
    return {"scoped": scoped, "overall": overall}


def artifact_paths(args: argparse.Namespace, suite_version: str) -> dict[str, Path]:
    """Return deterministic final evidence, promotion, and publication paths."""
    base = args.artifact_dir.resolve()
    base.mkdir(parents=True, exist_ok=True)
    prefix = f"pve-toolkit-{suite_version}"
    return {
        "evidence": base / f"{prefix}-live-evidence.tar.gz",
        "promotion": base / f"{prefix}-promotion.json",
        "promotion_md": base / f"{prefix}-promotion.md",
        "readiness": base / f"{prefix}-release-readiness.json",
        "publication": base / f"{prefix}-publication-manifest.json",
    }


def field_defect_gate(root: Path) -> dict[str, Any]:
    """Fail closed when retained field-defect records are invalid or unresolved."""
    directory = root / "field-defects"
    if not directory.is_dir():
        return {"ok": True, "status": "not-triggered", "open": [], "invalid": []}
    opened, invalid = [], []
    for path in sorted(directory.glob("*.json")):
        try:
            row = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            invalid.append({"file": path.name, "error": str(exc)})
            continue
        status = str(row.get("status") or "open").lower()
        if status not in {"resolved", "closed"}:
            opened.append({"file": path.name, "id": row.get("id"), "status": status})
    state = "pass" if not opened and not invalid else "blocked"
    return {"ok": state == "pass", "status": state, "open": opened, "invalid": invalid}


def artifact_record(path: Path) -> dict[str, Any]:
    """Return bounded publication metadata for one exact local artifact."""
    resolved = path.resolve()
    return {
        "name": resolved.name, "path": str(resolved),
        "size": resolved.stat().st_size, "sha256": PROMOTION.sha256_file(resolved),
    }


def artifact_set_sha256(records: list[dict[str, Any]]) -> str:
    """Return a deterministic digest binding the exact publication artifact set."""
    bounded = [{"name": row["name"], "size": row["size"], "sha256": row["sha256"]}
               for row in sorted(records, key=lambda item: (item["name"], item["sha256"]))]
    payload = json.dumps(bounded, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def load_external_json(path: Path | None) -> dict[str, Any]:
    """Load one explicit external release record, returning an empty record if absent."""
    if path is None or not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def signature_binding_errors(args: argparse.Namespace, records: list[dict[str, Any]]) -> list[str]:
    """Require production signing evidence to name every exact artifact digest."""
    data = load_external_json(getattr(args, "signatures", None))
    if not data:
        return []
    signed = {str(row.get("name")): str(row.get("sha256"))
              for row in data.get("artifacts", []) if isinstance(row, dict)}
    missing = [row["name"] for row in records if signed.get(row["name"]) != row["sha256"]]
    return ["production signatures are not bound to: " + ", ".join(missing)] if missing else []


def authorization_binding_errors(args: argparse.Namespace, digest: str) -> list[str]:
    """Require publication authorization to bind the canonical artifact-set digest."""
    data = load_external_json(getattr(args, "publication_auth", None))
    if not data:
        return []
    if str(data.get("artifact_set_sha256") or "") != digest:
        return ["publication authorization artifact_set_sha256 does not match release artifacts"]
    return []


def publication_manifest(args: argparse.Namespace, paths: dict[str, Path],
                         workspace: dict[str, Any], readiness: dict[str, Any],
                         defects: dict[str, Any]) -> dict[str, Any]:
    """Build a fail-closed manifest for the exact files eligible for publication."""
    blockers = list(readiness.get("blockers") or [])
    records, missing = [], []
    for path in sorted({item.resolve() for item in args.release_artifact}, key=str):
        if path.is_file():
            records.append(artifact_record(path))
        else:
            missing.append(str(path))
    if not records:
        blockers.append("release artifacts were not supplied with --release-artifact")
    if missing:
        blockers.append("release artifacts are missing: " + ", ".join(missing))
    names = [row["name"] for row in records]
    if len(names) != len(set(names)):
        blockers.append("release artifacts contain duplicate basenames")
    digest = artifact_set_sha256(records)
    blockers.extend(signature_binding_errors(args, records))
    blockers.extend(authorization_binding_errors(args, digest))
    if not defects.get("ok"):
        blockers.append("field defect gate is blocked")
    evidence = artifact_record(paths["evidence"]) if paths["evidence"].is_file() else None
    return {
        "schema": 1, "kind": "pve-toolkit-release-publication-manifest",
        "suite_version": str(workspace["suite_version"]), "ready": not blockers,
        "published": False, "blockers": blockers, "evidence": evidence,
        "artifact_set_sha256": digest, "release_artifacts": records,
    }


def gitlab_publish(args: argparse.Namespace, manifest: dict[str, Any]) -> dict[str, Any]:
    """Publish only an authorized, exact manifest when explicitly requested."""
    if not args.publish_gitlab:
        return {"requested": False, "published": False}
    if not manifest.get("ready"):
        raise ValueError("GitLab publication requested while publication manifest is blocked")
    api = os.environ.get("CI_API_V4_URL")
    project = os.environ.get("CI_PROJECT_ID")
    token = os.environ.get("CI_JOB_TOKEN")
    if not api or not project or not token:
        raise ValueError("GitLab publication requires CI_API_V4_URL, CI_PROJECT_ID, and CI_JOB_TOKEN")
    version = str(manifest["suite_version"])
    uploaded = []
    for row in manifest.get("release_artifacts") or []:
        path = Path(str(row["path"]))
        load_sibling("publish_gitlab_package.py", "pve_toolkit_final_publish").upload(path, api, project, token, args.gitlab_package, version)
        uploaded.append(path.name)
    return {"requested": True, "published": True, "uploaded": uploaded}


def blocked_readiness(reason: str) -> dict[str, Any]:
    """Return one normalized fail-closed readiness record."""
    return {"ready": False, "deferred": True, "blockers": [reason]}


def seal_and_promote(args: argparse.Namespace, workspace: dict[str, Any]) -> dict[str, Any]:
    """Seal evidence, gate defects, promote, and prepare publication after live PASS."""
    require_current_workspace(args, workspace)
    paths = artifact_paths(args, str(workspace["suite_version"]))
    sealed = CAMPAIGN.seal(args.root, paths["evidence"], True)
    defects = field_defect_gate(args.root)
    if defects.get("ok"):
        promoted = PROMOTION.promotion(args.root, paths["evidence"])
        PREFLIGHT.atomic_write(paths["promotion"], json.dumps(promoted, indent=2, sort_keys=True) + "\n")
        PREFLIGHT.atomic_write(paths["promotion_md"], PROMOTION.markdown(promoted))
        readiness = readiness_report(args, paths["promotion"])
    else:
        promoted = {"status": "blocked-by-field-defects"}
        readiness = blocked_readiness("unresolved or invalid field-defect records remain")
    PREFLIGHT.atomic_write(paths["readiness"], json.dumps(readiness, indent=2, sort_keys=True) + "\n")
    publication = publication_manifest(args, paths, workspace, readiness, defects)
    publish = gitlab_publish(args, publication)
    publication["published"] = bool(publish.get("published"))
    publication["publish_result"] = publish
    PREFLIGHT.atomic_write(paths["publication"], json.dumps(publication, indent=2, sort_keys=True) + "\n")
    return {
        "sealed": sealed, "defect_gate": defects, "promotion": promoted,
        "readiness": readiness, "publication": publication,
        "release_ready": bool(readiness.get("ready")),
        "external_pending": list(publication.get("blockers") or []),
        "artifacts": {key: str(value) for key, value in paths.items()},
    }


def readiness_report(args: argparse.Namespace, promotion: Path) -> dict[str, Any]:
    """Evaluate external release readiness only against an explicitly supplied source tree."""
    if args.source_root is None:
        return {"ready": False, "deferred": True,
                "blockers": ["production readiness requires --source-root after live PASS"]}
    check = namespace(
        root=KIT_ROOT, source_root=args.source_root, promotion=promotion,
        signatures=args.signatures, publication_auth=args.publication_auth,
    )
    return READINESS.readiness(check)


def vm_candidates() -> dict[str, Any]:
    """Return local read-only VM candidates when module configuration is incomplete."""
    try:
        return WORKSPACE.discover_vms()
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
        return {"ok": False, "error": str(exc), "candidates": []}


def lifecycle_progress(status: dict[str, Any]) -> dict[str, int]:
    """Return completed and total lifecycle session counts."""
    sessions = list((status.get("lifecycle") or {}).get("sessions") or [])
    complete = sum(1 for row in sessions if row.get("state") == "complete")
    return {"complete": complete, "total": len(sessions)}


def fault_progress(status: dict[str, Any]) -> dict[str, Any]:
    """Return compact fault-matrix progress for selected platforms."""
    result = {}
    for platform, row in (status.get("fault_matrices") or {}).items():
        report = row.get("report") or {}
        result[platform] = {
            "cases_total": int(report.get("cases") or 0),
            "cases_completed": int(report.get("completed") or 0),
            "cases_passed": int(report.get("passed") or 0),
            "cases_not_applicable": int((row.get("plan") or {}).get("not_applicable") or 0),
            "cases_covered": int(report.get("completed") or 0) + int((row.get("plan") or {}).get("not_applicable") or 0),
            "steps_total": int(report.get("steps_total") or 0),
            "steps_completed": int(report.get("steps_completed") or 0),
            "steps_applicable_total": max(0, int(report.get("steps_total") or 0) -
                                          3 * int((row.get("plan") or {}).get("not_applicable") or 0)),
        }
    return result


def module_progress(status: dict[str, Any]) -> dict[str, Any]:
    """Return compact module PASS state for selected platforms."""
    result = {}
    for platform, row in ((status.get("modules") or {}).get("platforms") or {}).items():
        verify = row.get("verify") or {}
        result[platform] = {name: bool((verify.get(name) or {}).get("ok"))
                            for name in ("sriov", "timesync", "virtual_nvme")}
    return result


def compact_progress(status: dict[str, Any]) -> dict[str, Any]:
    """Return the operator-facing progress summary without verbose evidence trees."""
    return {
        "lifecycle": lifecycle_progress(status),
        "fault_matrix": fault_progress(status),
        "modules": module_progress(status),
        "native_storage": bool(((status.get("acceptance") or {}).get("native_storage") or {}).get("ok")),
    }


def stage_row(status: str, detail: str) -> dict[str, str]:
    """Return one compact roadmap execution-state row."""
    return {"status": status, "detail": detail}


def roadmap_stage_state(live_pass: bool, finalization: dict[str, Any] | None = None) -> dict[str, Any]:
    """Map real qualification/release evidence onto Stages 7.17 through 7.21."""
    final = finalization or {}
    sealed = bool((final.get("sealed") or {}).get("ok"))
    defects = final.get("defect_gate") or {}
    promotion = final.get("promotion") or {}
    readiness = final.get("readiness") or {}
    publication = final.get("publication") or {}
    return {
        "7.17": stage_row("pass" if live_pass else "pending", "real-hardware integrated qualification"),
        "7.18": stage_row("pass" if sealed else "pending", "deterministic cluster evidence closure"),
        "7.19": stage_row("pass" if defects.get("ok") else ("blocked" if sealed else "pending"),
                          "field-defect closure gate"),
        "7.20": stage_row("pass" if readiness.get("ready") else ("blocked" if promotion else "pending"),
                          "promotion and production readiness"),
        "7.21": stage_row("pass" if publication.get("published") else ("blocked" if publication else "pending"),
                          "authorized production publication"),
    }


def report_payload(args: argparse.Namespace, workspace: dict[str, Any], actions: list[str],
                   state: dict[str, Any], fragment: dict[str, Any]) -> dict[str, Any]:
    """Build compact stdout data while retaining full detail in a sidecar report."""
    overall = state["overall"]
    platform = WORKSPACE.detect_local_platform()
    payload = {
        "schema": 2, "kind": "pve-toolkit-final-qualification",
        "suite_version": workspace["suite_version"], "root": str(args.root),
        "controller_mode": args.controller_mode,
        "local_platform": platform, "local_node": local_node_name(),
        "auto_actions": actions, "local_fragment": fragment,
        "progress": compact_progress(state["scoped"]),
        "qualification_mode": args.qualification_mode,
        "capability_plans": {name: row.get("plan") for name, row in (state["scoped"].get("fault_matrices") or {}).items()},
        "cluster_readiness": readiness_summary(args.root, platform),
        "complete": bool(overall.get("ok")), "acceptance_ok": bool(overall.get("ok")),
        "roadmap_stages": roadmap_stage_state(bool(overall.get("ok"))),
        "next": public_next_action(args, state["scoped"]),
        "_details": {"status": state["scoped"], "acceptance": overall},
    }
    policy=getattr(args,"_qa_policy",None)
    payload["automation_next"]=typed_next(state["scoped"].get("next"),campaign=getattr(args,"qa_campaign",""),round_id=getattr(args,"qa_round",""),scope=policy["resources"] if policy else {})
    if policy:
        payload["automation"]={"campaign":args.qa_campaign,"round":args.qa_round,"policy_sha256":args.qa_policy_sha256,"actor":args.qa_actor}
        payload["browser_evidence"]=getattr(args,"_browser_verification",{})
    if needs_vm_configuration(state["scoped"]):
        payload["vm_candidates"] = vm_candidates()
    return payload


def needs_vm_configuration(status: dict[str, Any]) -> bool:
    """Return whether the next local action requires selecting a real VM."""
    next_row = status.get("next") or {}
    section = str(next_row.get("section") or "")
    return section in {"modules/timesync-config", "modules/virtual-nvme-config"}


def markdown(report: dict[str, Any]) -> str:
    """Render a concise operator summary from the final JSON report."""
    lines = ["# PVE Toolkit final qualification", "",
             f"Suite: `{report.get('suite_version', '')}`",
             f"Local platform: `{report.get('local_platform', '')}`",
             f"Complete: **{str(bool(report.get('complete'))).lower()}**", ""]
    next_row = report.get("next") or {}
    if next_row:
        lines.extend(["## Next required action", "", f"Section: `{next_row.get('section', '')}`",
                      f"Command: `{next_row.get('command', '')}`"])
        instruction = next_row.get("operator_instruction")
        if instruction:
            lines.append(f"Operator action: {instruction}")
    else:
        lines.append("No live qualification action remains.")
    return "\n".join(lines) + "\n"


def public_report(report: dict[str, Any]) -> dict[str, Any]:
    """Return the operator-facing report without verbose internal evidence trees."""
    return {key: value for key, value in report.items() if key != "_details"}


def persist_report(args: argparse.Namespace, report: dict[str, Any]) -> None:
    """Persist compact status plus a separate full-detail sidecar on every run."""
    output = args.output or args.root / "final-qualification-report.json"
    md = args.markdown or args.root / "final-qualification-report.md"
    details = args.root / "final-qualification-details.json"
    stage_state = args.root / "final-release-stage-state.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    compact = public_report(report)
    PREFLIGHT.atomic_write(output, json.dumps(compact, indent=2, sort_keys=True) + "\n")
    PREFLIGHT.atomic_write(details, json.dumps(report.get("_details") or {}, indent=2, sort_keys=True) + "\n")
    PREFLIGHT.atomic_write(stage_state, json.dumps(report.get("roadmap_stages") or {}, indent=2, sort_keys=True) + "\n")
    PREFLIGHT.atomic_write(md, markdown(compact))



def progress_update(args: argparse.Namespace, phase: str, progress: int, detail: str = "") -> None:
    """Write one bounded machine-readable progress sidecar when requested."""
    path = getattr(args, "progress_file", None)
    if not path:
        return
    payload = {
        "phase": phase[:64], "progress": max(0, min(100, int(progress))),
        "detail": detail[:256],
        "updated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    PREFLIGHT.atomic_write(path, json.dumps(payload, indent=2, sort_keys=True) + "\n")

def parser() -> argparse.ArgumentParser:
    """Build the single public qualification CLI."""
    root = argparse.ArgumentParser(prog="pve-toolkit-final-qualification", description=__doc__)
    root.add_argument("--root", type=Path, default=Path(f"/root/pve-toolkit-live-{SUITE_VERSION}"))
    root.add_argument("--pve8-manifest", type=Path, default=KIT_ROOT / "manifests/pve8.json")
    root.add_argument("--pve9-manifest", type=Path, default=KIT_ROOT / "manifests/pve9.json")
    root.add_argument("--native-storage-report", type=Path, default=DEFAULT_NATIVE)
    root.add_argument("--browser-native-storage-confirmed", action="store_true")
    root.add_argument("--browser-native-storage-note", default="")
    root.add_argument("--platform", choices=("local", "all", "pve8", "pve9"), default="local")
    root.add_argument("--import-fragment", type=Path, action="append", default=[])
    root.add_argument("--import-dir", type=Path, help="import every evidence fragment from one directory")
    root.add_argument("--timesync-vm", action="append", default=[])
    root.add_argument("--auto-select-vms", action=argparse.BooleanOptionalAction, default=True,
                      help="safely auto-select an unambiguous healthy Time Sync VM")
    root.add_argument("--scan-cluster", action=argparse.BooleanOptionalAction, default=True,
                      help="read same-cluster node SR-IOV/VM readiness before choosing the next action")
    root.add_argument("--virtual-nvme-vmid")
    root.add_argument("--fragment-output", type=Path)
    root.add_argument("--artifact-dir", type=Path, default=Path("/root"))
    root.add_argument("--source-root", type=Path)
    root.add_argument("--signatures", type=Path)
    root.add_argument("--publication-auth", type=Path)
    root.add_argument("--release-artifact", type=Path, action="append", default=[],
                      help="exact signed delivery artifact to include in publication preflight")
    root.add_argument("--publish-gitlab", action="store_true",
                      help="publish exact release artifacts only after every release gate passes")
    root.add_argument("--release-only", action="store_true",
                      help="finalize already collected PASS evidence without repeating hardware checks")
    root.add_argument("--controller-mode", choices=("standalone", "embedded"), default="standalone",
                      help="embedded mode defers self-destructive lifecycle steps to the standalone kit")
    root.add_argument("--gitlab-package", default="pve-toolkit")
    root.add_argument("--output", type=Path)
    root.add_argument("--markdown", type=Path)
    root.add_argument("--progress-file", type=Path, help=argparse.SUPPRESS)
    root.add_argument("--qualification-mode", choices=("strict", "adaptive"), default="adaptive")
    root.add_argument("--advance", action="store_true",
                      help="capture/verify exactly one next evidence step after the operator prepared its lab state")
    root.add_argument('--qa-deadline',type=float,default=0)
    root.add_argument('--browser-admitted-at',type=int,default=0)
    root.add_argument('--prepared-admitted-at',type=int,default=0)
    for name in ('prepared-evidence','qa-operation','qa-prior-round','qa-action-id'):root.add_argument('--'+name,default='')
    for name in ("qa-lab-policy","qa-policy-sha256","qa-actor","qa-campaign","qa-round","browser-evidence"):
        root.add_argument("--"+name,default="")
    root.add_argument("--verbose", action="store_true")
    return root


def finish_report(args: argparse.Namespace, workspace: dict[str, Any],
                  report: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Finalize release stages after real PASS or retain a pending live state."""
    if not report["complete"]:
        report["live_pass"] = False
        report["release_ready"] = False
        report["roadmap_stages"] = roadmap_stage_state(False)
        return report, 2
    progress_update(args, "finalization", 94)
    report["live_pass"] = True
    report["finalization"] = seal_and_promote(args, workspace)
    report["release_ready"] = bool(report["finalization"]["release_ready"])
    report["roadmap_stages"] = roadmap_stage_state(True, report["finalization"])
    return report, 0


def run_release_only(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    """Finalize an already completed live campaign without repeating hardware actions."""
    workspace = WORKSPACE.load_workspace(args.root)
    require_current_workspace(args, workspace)
    acceptance = CAMPAIGN.ACCEPTANCE.acceptance(args.root)
    if not acceptance.get("ok"):
        report = {
            "schema": 2, "kind": "pve-toolkit-final-qualification",
            "suite_version": workspace.get("suite_version"), "complete": False,
            "live_pass": False, "release_ready": False,
            "roadmap_stages": roadmap_stage_state(False),
            "next": {"operator_instruction": "complete real-hardware qualification first"},
        }
        return report, 2
    finalization = seal_and_promote(args, workspace)
    report = {
        "schema": 2, "kind": "pve-toolkit-final-qualification",
        "suite_version": workspace.get("suite_version"), "complete": True,
        "live_pass": True, "release_ready": bool(finalization.get("release_ready")),
        "finalization": finalization,
        "roadmap_stages": roadmap_stage_state(True, finalization),
    }
    return report, 0


def advance_requested_action(args: argparse.Namespace, platforms: tuple[str, ...],
                             actions: list[str], state: dict[str, Any]) -> dict[str, Any]:
    """Advance one ready evidence step or retain the operator-action boundary."""
    if not args.advance or state["overall"].get("ok") or "await-module-preflight" in actions:
        return state
    next_row = state["scoped"].get("next") or {}
    if not next_row:
        actions.append("await-strict-acceptance")
        return state
    if next_row.get("external_controller_required"):
        actions.append("defer-external-lifecycle")
        return state
    if next_row.get("action_class") in {"operator-required", "unsupported-topology"}:
        actions.append("await-operator-fault-state")
        logger.info("Fault-matrix state is not ready; operator action is still required")
        return state
    if not internal_action_command(next_row):
        actions.append("await-operator-configuration")
        logger.info("Next qualification action requires configuration or a physical lab change")
        return state
    progress_update(args, "advance-evidence", 82)
    automation_guard(args)
    result = execute_internal_action(next_row)
    if result.get("pending"):
        actions.append("await-operator-evidence")
        logger.info("Evidence preflight is not ready; operator action is still required")
        return state
    actions.append("advance-next-evidence")
    logger.info("Advanced one evidence step: {}", " ".join(result["argv"]))
    return acceptance_state(args, platforms)


def automation_guard(args):
    if not getattr(args,"qa_lab_policy",""):return
    policy=read_policy(args.qa_lab_policy,actor=args.qa_actor)
    if automation_digest(policy)!=args.qa_policy_sha256:raise ValueError("QA policy changed during execution")
    if time.time()>=getattr(args,'qa_deadline',0):raise ValueError("Node-side automation deadline reached")
    if getattr(args,'qa_operation','') not in policy['allowed_operations']:raise ValueError("Node-side operation is not authorized")
    from qa_lab_resources import require_authority
    require_authority(policy,args.qa_actor,subprocess.run)


def run(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    """Execute every safe qualification check and return one unified verdict."""
    if getattr(args,"qa_lab_policy",""):
        policy=read_policy(args.qa_lab_policy,actor=args.qa_actor)
        if automation_digest(policy)!=args.qa_policy_sha256 or policy["provenance"]["suite_version"]!=SUITE_VERSION:raise ValueError("Automation policy/build changed")
        if args.auto_select_vms or args.publish_gitlab or args.release_only:raise ValueError("Unattended selection/publication is not authorized")
        expected=[str(v)+":"+policy["resources"]["timesync_modes"][str(v)] for v in policy["resources"]["timesync_vmids"]]
        if args.timesync_vm!=expected or str(args.virtual_nvme_vmid or "")!=str(policy["resources"]["virtual_nvme_vmid"] or ""):raise ValueError("Runner VM selection outside approved policy")
        args._qa_policy=policy
        from qa_lab_resources import validate_resources, require_authority
        require_authority(policy,args.qa_actor,subprocess.run)
        def query(route,params=None):
            result=subprocess.run(["/usr/bin/pvesh","get",route,"--output-format","json",*(params or [])],capture_output=True,text=True,timeout=8,check=True)
            return json.loads(result.stdout)
        validate_resources(query,policy)
        if args.browser_evidence:args._browser_verification=verify_signed(args.browser_evidence,policy,kind="browser",campaign=args.qa_campaign,round_id=args.qa_round,admitted_at=args.browser_admitted_at or None)
        if args.qa_operation=='capture-prepared':
            verify_signed(args.prepared_evidence,policy,kind='prepared',campaign=args.qa_campaign,round_id=args.qa_prior_round,action_id=args.qa_action_id,admitted_at=args.prepared_admitted_at or None)
        automation_guard(args)
    os.environ["PVE_TOOLKIT_QA_MODE"] = args.qualification_mode
    workspace, actions = ensure_workspace(args)
    progress_update(args, "workspace", 5)
    automation_guard(args)
    progress_update(args, "native-storage", 15)
    ensure_native_storage(args, actions)
    capture_native_storage_local(args, actions)
    progress_update(args, "sriov", 26)
    configure_local_sriov(args, workspace, actions)
    progress_update(args, "cluster-readiness", 36)
    capture_cluster_readiness(args, actions)
    progress_update(args, "evidence-import", 44)
    import_fragments(args, actions)
    aggregate_native_storage(args, actions)
    automation_guard(args)
    progress_update(args, "module-config", 54)
    configure_local_modules(args, actions)
    workspace = WORKSPACE.load_workspace(args.root)
    progress_update(args, "campaign-prepare", 64)
    platforms = prepare_campaign(args, actions)
    state = acceptance_state(args, platforms)
    automation_guard(args)
    progress_update(args, "safe-baselines", 74)
    state = advance_safe_baselines(args, platforms, actions, state)
    state = advance_requested_action(args, platforms, actions, state)
    progress_update(args, "evidence-fragment", 88)
    fragment = export_local_fragment(args, actions)
    report = report_payload(args, workspace, actions, state, fragment)
    return finish_report(args, workspace, report)


def main() -> int:
    """Refuse legacy qualification while native acceptance is migrated."""
    parser().parse_args()
    print(json.dumps({"ok": False, "complete": False,
                      "code": "NATIVE_SAN_QUALIFICATION_PENDING"}))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
