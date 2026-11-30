#!/usr/bin/python3
"""Collect unified diagnostics for installed PVE Toolkit Proxmox modules."""

from __future__ import annotations

import argparse
import hashlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid

CORE_DIR = Path(__file__).resolve().parent
if str(CORE_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_DIR))

CORE_VERSION = "0.1.0"
SUITE_VERSION = "0.1.0"
CLUSTER_BRIDGE = Path("/usr/share/pve-toolkit/cluster_bridge.pl")
BUNDLE_ROOT = Path("/var/tmp/pve-toolkit-bundles")
OPTIONAL_SUPPORT_ROOT = Path("/var/lib/pve-toolkit/optional-support")
JOB_ROOT = BUNDLE_ROOT / ".jobs"
LOG_FILE = Path("/var/log/pve-toolkit/manager.log")
MAX_BUNDLE_SIZE = 24 * 1024 * 1024
MAX_CLUSTER_BUNDLE_SIZE = 96 * 1024 * 1024
MAX_RETAINED = 10
MAX_RETAINED_BYTES = 256 * 1024 * 1024
MAX_RETAINED_AGE = 14 * 24 * 60 * 60
COMMAND_TIMEOUT = 8
HEAVY_COMMAND_TIMEOUT = 20
HEAVY_COMMANDS = {"pvesh", "pvesm", "qm"}

PACKAGES = {
    "initiator": "pve-toolkit-storage",
    "sriov": "pve-toolkit-sriov",
    "timesync": "pve-toolkit-timesync",
    "virtual-nvme": "pve-toolkit-vnvme",
}
LOGS = {
    "suite": LOG_FILE,
}
CONFIGS = [
    Path("/etc/iscsi/iscsid.conf"),
    Path("/etc/default/pve-toolkit-sriov"),
    Path("/etc/default/pve-toolkit-timesync"),
    Path("/etc/chrony/conf.d/pve-toolkit-timesync.conf"),
    Path("/etc/pve/storage.cfg"),
]
COMMANDS = {
    "suite-modules-api.json.txt": ["pvesh", "get", "/nodes/localhost/scan/pve-toolkit-modules", "--output-format", "json"],
    "pve-management-journal.txt": ["journalctl", "-u", "pvedaemon.service", "-u", "pveproxy.service", "-n", "500", "--no-pager", "-o", "short-iso"],
    "pveversion.txt": ["pveversion", "-v"],
    "uname.txt": ["uname", "-a"],
    "storage.txt": ["pvesm", "status"],
    "rdma-inventory.json.txt": ["/usr/sbin/pve-toolkit-rdma-inventory"],
    "nvme.txt": ["nvme", "list-subsys"],
    "nvme-kernel-journal.txt": ["journalctl", "-k", "-b", "-n", "200", "--no-pager", "-o", "short-iso", "--case-sensitive=no", "--grep=nvme|nvmf|fabrics"],
    "nvme-version.txt": ["nvme", "version"],
    "nvme-connect-help.txt": ["nvme", "connect", "--help"],
    "iscsi.txt": ["iscsiadm", "-m", "session"],
    "iscsi-detail.txt": ["iscsiadm", "-m", "session", "-P", "1"],
    "pve-api-integration.txt": [
        "grep", "-nE",
        "PVE-TOOLKIT|PVEToolkitScan",
        "/usr/share/perl5/PVE/API2/Storage/Scan.pm",
    ],
    "pve-ui-integration.txt": [
        "grep", "-nE", "PVE-TOOLKIT|pve-toolkit.js",
        "/usr/share/pve-manager/index.html.tpl",
    ],
    "pve-http-integration.txt": [
        "grep", "-nE", "PVE-TOOLKIT request dispatcher",
        "/usr/share/perl5/PVE/APIServer/AnyEvent.pm",
    ],
    "pve-qemu-integration.txt": [
        "grep", "-nE", "PVE-TOOLKIT VM pre-start hook|PVE-TOOLKIT native guard",
        "/usr/share/perl5/PVE/API2/Qemu.pm",
    ],
    "lsblk.json.txt": ["lsblk", "-J", "-b", "-o", "NAME,KNAME,PATH,TYPE,SIZE,WWN,SERIAL,VENDOR,MODEL,FSTYPE,PKNAME,MOUNTPOINTS"],
    "pvs.json.txt": ["pvs", "--reportformat", "json", "-o", "pv_name,pv_uuid,vg_name,vg_uuid,pv_size,pv_free"],
    "vgs.json.txt": ["vgs", "--reportformat", "json", "-o", "vg_name,vg_uuid,pv_count,vg_missing_pv_count"],
    "dmsetup.txt": ["dmsetup", "info", "-c"],
    "pve-unused-disks.json.txt": ["pvesh", "get", "/nodes/localhost/disks/list", "--type", "unused", "--include-partitions", "1", "--output-format", "json"],
    "multipath.txt": ["multipath", "-ll"],
    "pci.txt": ["lspci", "-nn"],
    "chrony.txt": ["chronyc", "tracking"],
    "rdma-link.txt": ["rdma", "link", "show"],
    "rdma-dev.txt": ["rdma", "dev", "show"],
    "ibstat.txt": ["ibstat"],
    "ibv-devinfo.txt": ["ibv_devinfo", "-v"],
    "ip-address.json.txt": ["ip", "-j", "address", "show"],
    "ip-link.json.txt": ["ip", "-j", "link", "show"],
    "ib-send-bw-version.txt": ["ib_send_bw", "--version"],
    "iperf3-version.txt": ["iperf3", "--version"],
    "vms.txt": ["qm", "list"],
    "timesync-runtime.txt": ["pve-toolkit-timesyncd", "--version"],
    "virtual-nvme-route.txt": [
        "pvesh", "get", "/nodes/localhost/scan/virtual-nvme",
        "--output-format", "json",
    ],
    "qa-api-status.json.txt": [
        "pvesh", "get", "/nodes/localhost/scan/pve-toolkit-qa-status",
        "--output-format", "json",
    ],
}
SYSTEMD_UNITS = [
    "pve-toolkit-sriovd.service",
    "pve-toolkit-sriov-restore.service",
    "pve-toolkit-timesyncd.service",
    "pve-toolkit-vnvme-activate.service",
    "pveproxy.service",
    "pvedaemon.service",
]
SECRET = re.compile(
    r"(?i)(password|passwd|token|secret|cookie|authorization|credential|"
    r"keyring|private[_ -]?key|chap|ticket|api[_-]?key)"
)


def utc_now() -> str:
    """Return a stable UTC timestamp for JSONL diagnostics."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def log_event(action: str, status: str, message: str, **fields: object) -> None:
    """Write a fail-open suite diagnostic record."""
    event = {
        "timestamp": utc_now(),
        "level": "ERROR" if status == "error" else "WARNING" if status == "warning" else "INFO",
        "action": action,
        "status": status,
        "pid": os.getpid(),
        "message": message,
        **fields,
    }
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, sort_keys=True) + "\n")
    except OSError:
        pass


def package_version(package: str) -> str | None:
    """Return an installed Debian package version or None."""
    try:
        result = subprocess.run(
            ["dpkg-query", "-W", "-f=${Status}\t${Version}", package],
            text=True,
            capture_output=True,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    status, _, version = result.stdout.strip().partition("\t")
    return version if result.returncode == 0 and status in {
        "install ok installed",
        "install ok triggers-pending",
        "install ok triggers-awaited",
        "hold ok installed", "hold ok triggers-pending", "hold ok triggers-awaited",
    } else None


def redact(text: str) -> str:
    """Use the Core-owned structured redactor shared with initiator support."""
    from support_redaction import redact_text
    return redact_text(text)


def redact_line(line: str) -> str:
    """Retain the public single-line redaction compatibility contract."""
    from support_redaction import redact_line as scrub
    return scrub(line)


def run_command(command: list[str], timeout: int = COMMAND_TIMEOUT) -> str:
    """Run one optional diagnostic command without aborting collection."""
    header = "$ " + " ".join(command) + "\n"
    try:
        result = subprocess.run(
            command,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except Exception as exc:  # noqa: BLE001 - diagnostics must be fail-safe.
        return header + f"[unavailable: {exc}]\n"
    output = result.stdout
    if result.stderr:
        output += "\n--- stderr ---\n" + result.stderr
    return header + output + f"\n[exit={result.returncode}]\n"


def tail_file(path: Path, limit: int = 1024 * 1024) -> str:
    """Read and redact at most the last MiB of a module log."""
    try:
        with path.open("rb") as stream:
            stream.seek(0, os.SEEK_END)
            size = stream.tell()
            stream.seek(max(0, size - limit))
            data = stream.read(limit)
        # Never include a partial first record which could omit a secret's key.
        if size > limit:
            data = data.partition(b"\n")[2]
        return redact(data.decode("utf-8", "replace"))
    except OSError as exc:
        return f"Unavailable: {exc}\n"


def installed_modules() -> dict[str, str]:
    """Return versions of installed suite module packages."""
    result: dict[str, str] = {}
    for module_id, package in PACKAGES.items():
        version = package_version(package)
        if version:
            result[module_id] = version
    return result


def package_state(package: str) -> dict[str, str]:
    """Return dpkg status/version even when a Suite package is incomplete."""
    try:
        result = subprocess.run(
            ["dpkg-query", "-W", "-f=${Status}\t${Version}", package],
            text=True, capture_output=True, timeout=3, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"status": "unavailable", "version": "", "error": str(exc)}
    status, _, version = result.stdout.strip().partition("\t")
    if result.returncode != 0:
        return {"status": "not installed", "version": ""}
    return {"status": status, "version": version}


def module_package_states() -> dict[str, dict[str, str]]:
    """Return install state for every Suite module, including half-configured."""
    return {module_id: package_state(package) for module_id, package in PACKAGES.items()}




def write_optional_support(destination: Path) -> None:
    """Copy bounded optional-module evidence into the support tree."""
    destination.mkdir(exist_ok=True)
    if not OPTIONAL_SUPPORT_ROOT.is_dir():
        return
    budget = 12 * 1024 * 1024
    used = 0
    for source in sorted(OPTIONAL_SUPPORT_ROOT.rglob("*")):
        if source.is_symlink() or not source.is_file():
            continue
        try:
            relative = source.relative_to(OPTIONAL_SUPPORT_ROOT)
            size = source.stat().st_size
        except OSError:
            continue
        if size > 2 * 1024 * 1024 or used + size > budget:
            continue
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            target.write_text(redact(source.read_text(encoding="utf-8", errors="replace")), encoding="utf-8")
            used += size
        except OSError:
            continue

def write_module_logs(destination: Path) -> None:
    """Write current module logs into the support tree."""
    destination.mkdir()
    for module_id, path in LOGS.items():
        (destination / f"{module_id}.log").write_text(
            tail_file(path), encoding="utf-8"
        )


def config_output_name(path: Path) -> str:
    """Return a collision-safe diagnostic filename for an absolute path."""
    return path.as_posix().strip("/").replace("/", "__") + ".redacted"


def write_configs(destination: Path) -> None:
    """Copy known useful configuration files with credential redaction."""
    destination.mkdir()
    for path in CONFIGS:
        if not path.exists():
            continue
        target = destination / config_output_name(path)
        try:
            target.write_text(redact(path.read_text(errors="replace")), encoding="utf-8")
        except OSError as exc:
            target.with_suffix(".error.txt").write_text(str(exc) + "\n", encoding="utf-8")


def diagnostic_jobs() -> dict[str, list[str]]:
    """Build the bounded host-command inventory."""
    jobs = dict(COMMANDS)
    fields = ["LoadState", "ActiveState", "SubState", "Result", "ExecMainStatus",
              "MainPID", "FragmentPath", "ExecStart"]
    for unit in SYSTEMD_UNITS:
        command = ["systemctl", "show", unit]
        for field in fields:
            command.extend(["-p", field])
        jobs[f"systemd-{unit}.txt"] = command
    return jobs


def _write_command_output(destination: Path, name: str, command: list[str], timeout: int) -> None:
    """Run one diagnostic command and preserve a failure without aborting the bundle."""
    try:
        content = redact(run_command(command, timeout))
    except Exception as exc:  # noqa: BLE001 - preserve other diagnostics.
        content = f"Collector failure: {exc}\n"
    (destination / name).write_text(content, encoding="utf-8")


def _collect_light_jobs(destination: Path, jobs: dict[str, list[str]]) -> None:
    """Collect commands that do not re-enter the Proxmox management stack."""
    with ThreadPoolExecutor(max_workers=6) as executor:
        futures = {executor.submit(run_command, cmd): name for name, cmd in jobs.items()}
        for future in as_completed(futures):
            name = futures[future]
            try:
                content = redact(future.result())
            except Exception as exc:  # noqa: BLE001 - preserve other diagnostics.
                content = f"Collector failure: {exc}\n"
            (destination / name).write_text(content, encoding="utf-8")


def _multipath_sysfs() -> list[dict[str, object]]:
    """Return dm-multipath topology without running an external command."""
    topology: list[dict[str, object]] = []
    for device in sorted(Path('/sys/class/block').glob('dm-*')):
        try:
            uuid = (device/'dm/uuid').read_text().strip()
            if uuid.startswith('mpath-'):
                topology.append({'kernel_name': device.name, 'uuid': uuid,
                    'name': (device/'dm/name').read_text().strip(),
                    'slaves': sorted(p.name for p in (device/'slaves').iterdir())})
        except OSError as exc:
            topology.append({'kernel_name': device.name, 'error': str(exc)})
    return topology


def write_system_diagnostics(destination: Path) -> None:
    """Collect light commands concurrently and Proxmox-heavy commands serially."""
    destination.mkdir()
    topology = _multipath_sysfs()
    (destination/'multipath-sysfs.json').write_text(json.dumps(topology, indent=2)+'\n')
    jobs = diagnostic_jobs()
    heavy = {name: cmd for name, cmd in jobs.items() if cmd[0] in HEAVY_COMMANDS}
    light = {name: cmd for name, cmd in jobs.items() if name not in heavy}
    _collect_light_jobs(destination, light)
    for name, command in heavy.items():
        _write_command_output(destination, name, command, HEAVY_COMMAND_TIMEOUT)


def safe_node_name(node: str) -> str:
    """Normalize the node part used in generated filenames."""
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", node) or "node"


def prune_old_bundles() -> None:
    """Bound retained Suite bundles by count, age, and aggregate bytes."""
    files = sorted(
        list(BUNDLE_ROOT.glob("pve-toolkit-support-*.tar.gz")) +
        list(BUNDLE_ROOT.glob("pve-toolkit-cluster-support-*.tar.gz")),
        key=lambda path: path.stat().st_mtime, reverse=True)
    now, retained = time.time(), 0
    for index, path in enumerate(files):
        try:
            size = path.stat().st_size
            stale = now - path.stat().st_mtime > MAX_RETAINED_AGE
            overflow = retained + size > MAX_RETAINED_BYTES
            if index >= MAX_RETAINED or stale or overflow:
                path.unlink(missing_ok=True)
            else:
                retained += size
        except OSError:
            continue


class BundleCancelled(RuntimeError):
    """Raised when an operator cancels a background bundle job."""


def _job_id(value: str) -> str:
    """Validate and return an opaque support job identifier."""
    if not re.fullmatch(r"[a-f0-9]{32}", value or ""):
        raise ValueError("invalid support bundle job id")
    return value


def _job_state_path(job_id: str) -> Path:
    """Return the state path for one validated job id."""
    return JOB_ROOT / f"{_job_id(job_id)}.json"


def _job_cancel_path(job_id: str) -> Path:
    """Return the cancellation marker for one validated job id."""
    return JOB_ROOT / f"{_job_id(job_id)}.cancel"


def _write_job(job_id: str, state: dict[str, object]) -> None:
    """Atomically persist background support collection state."""
    JOB_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(JOB_ROOT, 0o700)
    target = _job_state_path(job_id)
    temporary = target.with_suffix(".tmp")
    payload = {**state, "job": job_id, "updated_utc": utc_now()}
    temporary.write_text(json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(temporary, 0o600)
    os.replace(temporary, target)


def bundle_job_status(job_id: str) -> dict[str, object]:
    """Return persisted job state for API polling."""
    path = _job_state_path(job_id)
    if not path.is_file():
        return {"ok": False, "error": "support bundle job not found", "job": job_id}
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"ok": False, "error": f"unable to read support bundle job: {exc}", "job": job_id}
    return state if isinstance(state, dict) else {"ok": False, "error": "invalid support bundle job", "job": job_id}


def _support_process_identity(pid: int) -> str:
    try:
        boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        stat = Path(f'/proc/{pid}/stat').read_text()
        ticks = stat[stat.rfind(')')+1:].split()[19]
        return boot + ':' + ticks
    except (OSError, IndexError):
        return ''


def _active_job(node: str) -> dict[str, object] | None:
    """Return one active job for this node to avoid duplicate heavy collectors."""
    if not JOB_ROOT.exists():
        return None
    for path in sorted(JOB_ROOT.glob("*.json"), key=lambda item: item.stat().st_mtime, reverse=True):
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if state.get("node") == node and state.get("status") in {"queued", "running", "cancelling"}:
            try:
                age = time.time() - datetime.fromisoformat(str(state.get("created_utc"))).timestamp()
            except (ValueError, TypeError):
                age = 3601
            pid = int(state.get("pid") or 0)
            live = bool(pid > 1 and _support_process_identity(pid) == state.get("process_identity"))
            if live or (not pid and age < 30):
                return state
            _write_job(path.stem, {**state, "ok": False, "status": "error", "phase": "worker-lost",
                                  "error": "support worker disappeared; a new collection may be started"})

    return None


def start_bundle_job(node: str) -> dict[str, object]:
    """Start an asynchronous support collection worker and return immediately."""
    node_name = safe_node_name(node or socket.gethostname())
    active = _active_job(node_name)
    if active:
        return {**active, "reused": True}
    job_id = uuid.uuid4().hex
    state = {
        "ok": True,
        "status": "queued",
        "progress": 0,
        "phase": "queued",
        "node": node_name,
        "created_utc": utc_now(),
    }
    _write_job(job_id, state)
    subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "bundle-worker", "--job", job_id, "--node", node_name],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
    )
    log_event("support_bundle.job", "running", "Background support collection queued", node=node_name, job=job_id)
    return bundle_job_status(job_id)


def cancel_bundle_job(job_id: str) -> dict[str, object]:
    """Request cooperative cancellation without deleting a completed bundle."""
    current = bundle_job_status(job_id)
    if not current.get("ok"):
        return current
    if current.get("status") in {"done", "error", "cancelled"}:
        return current
    marker = _job_cancel_path(job_id)
    marker.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    marker.write_text(utc_now() + "\n", encoding="utf-8")
    _write_job(job_id, {**current, "status": "cancelling", "phase": "cancellation requested"})
    return bundle_job_status(job_id)


def _cancelled(job_id: str | None) -> bool:
    """Return whether cooperative cancellation was requested."""
    return bool(job_id and _job_cancel_path(job_id).exists())


def _progress(job_id: str | None, state: dict[str, object], value: int, phase: str) -> None:
    """Persist progress and abort between phases when cancellation was requested."""
    if _cancelled(job_id):
        raise BundleCancelled("support bundle collection cancelled")
    if job_id:
        _write_job(job_id, {**state, "ok": True, "status": "running", "progress": value, "phase": phase})


def create_bundle(node: str, job_id: str | None = None) -> dict[str, object]:
    """Create one redacted, bounded support archive with optional job progress."""
    start = time.monotonic()
    node_name = safe_node_name(node or socket.gethostname())
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    filename = f"pve-toolkit-support-{node_name}-{stamp}-{uuid.uuid4().hex}.tar.gz"
    final = BUNDLE_ROOT / filename
    state = {"node": node_name, "created_utc": utc_now(), "pid": os.getpid(), "process_identity": _support_process_identity(os.getpid())}
    log_event("support_bundle.create", "running", "Suite support collection started", node=node_name)
    try:
        _collect_archive(final, node_name, stamp, job_id, state)
        prune_old_bundles()
    except Exception as exc:
        log_event("support_bundle.create", "error", str(exc), node=node_name)
        raise
    duration_ms = int((time.monotonic() - start) * 1000)
    result = {"ok": True, "file": filename, "path": str(final), "size": final.stat().st_size}
    log_event(
        "support_bundle.create", "ok", "Suite support collection completed",
        node=node_name, path=str(final), size=final.stat().st_size, duration_ms=duration_ms,
    )
    return result


def _collect_archive(
    final: Path,
    node: str,
    stamp: str,
    job_id: str | None = None,
    state: dict[str, object] | None = None,
) -> None:
    """Build a temporary support tree and atomically publish its archive."""
    state = state or {"node": node}
    BUNDLE_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(BUNDLE_ROOT, 0o700)
    with tempfile.TemporaryDirectory(prefix=".collect-", dir=BUNDLE_ROOT) as temp:
        root = Path(temp) / "pve-toolkit-support"
        root.mkdir(mode=0o700)
        _progress(job_id, state, 5, "inventory")
        manifest = {
            "bundle_format": 2,
            "suite_version": SUITE_VERSION,
            "core_version": CORE_VERSION,
            "node": node,
            "created_utc": stamp,
            "modules": installed_modules(),
            "package_states": module_package_states(),
            "qa_support_version": package_version("pve-toolkit-addon-qa") or "",
        }
        (root / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        from module_inventory import inventory, record_inventory
        snapshot = inventory()
        record_inventory(snapshot)
        (root / "module-inventory.json").write_text(json.dumps(snapshot, indent=2) + "\n")
        _progress(job_id, state, 20, "logs")
        write_module_logs(root / "logs")
        write_optional_support(root / "optional-support")
        _progress(job_id, state, 35, "configuration")
        write_configs(root / "config")
        _progress(job_id, state, 55, "system diagnostics")
        write_system_diagnostics(root / "system")
        _progress(job_id, state, 72, "performance diagnostics")
        _progress(job_id, state, 85, "archive")
        publish_archive(root, final)
        if job_id:
            _write_job(job_id, {**state, "ok": True, "status": "running", "progress": 95, "phase": "publishing"})


def publish_archive(source: Path, final: Path, max_size: int = MAX_BUNDLE_SIZE) -> None:
    """Create and atomically publish a size-limited tar.gz archive."""
    partial = BUNDLE_ROOT / ("." + final.name + ".partial")
    try:
        with partial.open("xb") as handle:
            os.chmod(partial, 0o600)
            with tarfile.open(fileobj=handle, mode="w:gz") as archive:
                archive.add(source, arcname=source.name)
        if partial.stat().st_size > max_size:
            raise RuntimeError(f"suite support bundle exceeds {max_size // (1024 * 1024)} MiB safety limit")
        os.replace(partial, final)
    finally:
        partial.unlink(missing_ok=True)


def _safe_bundle_filename(filename: str) -> str:
    """Validate one package-generated per-node support filename."""
    if not re.fullmatch(r"pve-toolkit-support-[A-Za-z0-9_.-]+\.tar\.gz", filename or ""):
        raise ValueError("invalid per-node support bundle filename")
    return filename


def _cluster_members() -> list[str]:
    """Return the exact current online cluster set; fail closed on partial clusters."""
    members_path = Path("/etc/pve/.members")
    local = socket.gethostname().split(".")[0]
    if not members_path.is_file():
        return [local]
    try:
        members = json.loads(members_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"unable to read PVE cluster membership: {exc}") from exc
    known = members.get("nodelist") or {}
    if len(known) <= 1:
        return sorted(known) or [local]
    if (members.get("cluster") or {}).get("quorate") != 1:
        raise RuntimeError("PVE cluster has no quorum; consolidated support bundle is blocked")
    offline = [name for name, data in known.items() if data.get("online") != 1]
    if offline:
        raise RuntimeError("all cluster nodes must be online for consolidated support: " + ", ".join(sorted(offline)))
    return sorted(known)


def _ssh_command(node: str) -> list[str]:
    """Ask PVE for its host-key-pinned SSH command for a current cluster node."""
    result = subprocess.run(
        ["/usr/bin/perl", str(CLUSTER_BRIDGE), "ssh-command", node],
        text=True, capture_output=True, timeout=15, check=False,
    )
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout).strip() or f"unable to prepare SSH for {node}")
    try:
        command = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"invalid PVE SSH helper response for {node}") from exc
    if not isinstance(command, list) or not command or not all(isinstance(item, str) for item in command):
        raise RuntimeError(f"invalid PVE SSH command for {node}")
    return command


def _read_node_bundle(node: str, filename: str) -> bytes:
    """Read one already-redacted node bundle locally or through PVE-pinned SSH."""
    filename = _safe_bundle_filename(filename)
    local = socket.gethostname().split(".")[0]
    if node == local:
        path = (BUNDLE_ROOT / filename).resolve()
        root = BUNDLE_ROOT.resolve()
        if path.parent != root or not path.is_file():
            raise RuntimeError(f"local support bundle not found: {filename}")
        payload = path.read_bytes()
    else:
        command = _ssh_command(node) + ["cat", str(BUNDLE_ROOT / filename)]
        result = subprocess.run(command, capture_output=True, timeout=120, check=False)
        if result.returncode:
            error = result.stderr.decode("utf-8", "replace")[-4096:]
            raise RuntimeError(f"unable to retrieve support bundle from {node}: {error.strip()}")
        payload = result.stdout
    if not payload or len(payload) > MAX_BUNDLE_SIZE:
        raise RuntimeError(f"invalid support bundle size from {node}")
    # Verify that the transferred object is a readable gzip tar before embedding it.
    with tempfile.NamedTemporaryFile(prefix=".verify-bundle-", suffix=".tar.gz", dir=BUNDLE_ROOT) as temp:
        temp.write(payload); temp.flush()
        try:
            with tarfile.open(temp.name, mode="r:gz") as archive:
                if not archive.getmembers():
                    raise RuntimeError(f"empty support archive from {node}")
        except tarfile.TarError as exc:
            raise RuntimeError(f"invalid support archive from {node}: {exc}") from exc
    return payload


def _cluster_bundle_members(members_json: str) -> tuple[dict[str, str], list[str]]:
    """Validate requested node bundles against the current online membership."""
    try:
        requested = json.loads(members_json)
    except json.JSONDecodeError as exc:
        raise ValueError("invalid cluster bundle member JSON") from exc
    if not isinstance(requested, list) or not requested or len(requested) > 32:
        raise ValueError("cluster bundle members must be a non-empty list")
    rows: dict[str, str] = {}
    for item in requested:
        if not isinstance(item, dict):
            raise ValueError("invalid cluster bundle member")
        node = str(item.get("node") or "")
        filename = _safe_bundle_filename(str(item.get("file") or ""))
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,62}", node) or node in rows:
            raise ValueError("invalid or duplicate cluster node")
        rows[node] = filename
    expected = _cluster_members()
    if sorted(rows) != expected:
        raise RuntimeError("consolidated bundle requires one completed archive from every online cluster node")
    return rows, expected


def _stage_cluster_bundles(root: Path, rows: dict[str, str], nodes: list[str]) -> list[dict[str, object]]:
    """Copy verified node bundles into one temporary cluster tree."""
    manifest_nodes: list[dict[str, object]] = []
    (root / "nodes").mkdir(parents=True, mode=0o700)
    for node in nodes:
        payload = _read_node_bundle(node, rows[node])
        destination = root / "nodes" / safe_node_name(node)
        destination.mkdir(mode=0o700)
        target = destination / rows[node]
        target.write_bytes(payload)
        os.chmod(target, 0o600)
        manifest_nodes.append({
            "node": node, "file": rows[node], "size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
        })
    return manifest_nodes


def create_cluster_bundle(members_json: str) -> dict[str, object]:
    """Consolidate completed support bundles from every online cluster node."""
    rows, expected = _cluster_bundle_members(members_json)
    BUNDLE_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(BUNDLE_ROOT, 0o700)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    coordinator = safe_node_name(socket.gethostname().split(".")[0])
    filename = f"pve-toolkit-cluster-support-{coordinator}-{stamp}-{uuid.uuid4().hex}.tar.gz"
    final = BUNDLE_ROOT / filename
    log_event("support_bundle.cluster", "running", "Consolidating support bundles", nodes=expected)
    with tempfile.TemporaryDirectory(prefix=".cluster-collect-", dir=BUNDLE_ROOT) as temp:
        root = Path(temp) / "pve-toolkit-cluster-support"
        manifest_nodes = _stage_cluster_bundles(root, rows, expected)
        manifest = {
            "bundle_format": 1, "kind": "cluster-consolidated",
            "suite_version": SUITE_VERSION, "core_version": CORE_VERSION,
            "coordinator": coordinator, "created_utc": utc_now(), "nodes": manifest_nodes,
        }
        (root / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        publish_archive(root, final, MAX_CLUSTER_BUNDLE_SIZE)
    prune_old_bundles()
    result = {"ok": True, "file": filename, "path": str(final), "size": final.stat().st_size, "nodes": expected}
    log_event("support_bundle.cluster", "ok", "Consolidated cluster support bundle ready", **result)
    return result


def latest_bundle() -> dict[str, object] | None:
    """Return metadata for the newest retained bundle."""
    if not BUNDLE_ROOT.exists():
        return None
    files = sorted(
        [
            *BUNDLE_ROOT.glob("pve-toolkit-support-*.tar.gz"),
            *BUNDLE_ROOT.glob("pve-toolkit-cluster-support-*.tar.gz"),
        ],
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    if not files:
        return None
    path = files[0]
    return {"ok": True, "file": path.name, "path": str(path), "size": path.stat().st_size}


def run_bundle_worker(job_id: str, node: str) -> dict[str, object]:
    """Run one detached worker and persist a terminal state."""
    initial = bundle_job_status(job_id)
    state = {"node": safe_node_name(node), "created_utc": initial.get("created_utc", utc_now()), "pid": os.getpid(), "process_identity": _support_process_identity(os.getpid())}
    try:
        _progress(job_id, state, 1, "starting")
        result = create_bundle(node, job_id)
        final = {**state, **result, "status": "done", "progress": 100, "phase": "complete"}
        _write_job(job_id, final)
        return final
    except BundleCancelled as exc:
        final = {**state, "ok": False, "status": "cancelled", "progress": 100, "phase": "cancelled", "error": str(exc)}
        _write_job(job_id, final)
        return final
    except Exception as exc:  # Diagnostics worker must always publish a terminal state.
        final = {**state, "ok": False, "status": "error", "progress": 100, "phase": "failed", "error": str(exc)}
        _write_job(job_id, final)
        return final
    finally:
        _job_cancel_path(job_id).unlink(missing_ok=True)


def build_parser() -> argparse.ArgumentParser:
    """Create the helper command-line parser."""
    parser = argparse.ArgumentParser(
        prog="pve-toolkit-support", description=__doc__
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    bundle = subparsers.add_parser("bundle")
    bundle.add_argument("--node", default=socket.gethostname())
    start = subparsers.add_parser("bundle-start")
    start.add_argument("--node", default=socket.gethostname())
    status = subparsers.add_parser("bundle-status")
    status.add_argument("--job", required=True)
    cancel = subparsers.add_parser("bundle-cancel")
    cancel.add_argument("--job", required=True)
    worker = subparsers.add_parser("bundle-worker")
    worker.add_argument("--job", required=True)
    worker.add_argument("--node", required=True)
    cluster = subparsers.add_parser("cluster-bundle")
    cluster.add_argument("--members-json", required=True)
    subparsers.add_parser("last")
    subparsers.add_parser("status")
    return parser


def main() -> int:
    """Run the requested support helper action."""
    args = build_parser().parse_args()
    if args.command != "status":
        print(json.dumps({"ok": False, "code": "SUPPORT_SCOPE_UNQUALIFIED"}))
        return 2
    result = {
        "ok": True,
        "suite_version": SUITE_VERSION,
        "core_version": CORE_VERSION,
        "modules": installed_modules(),
    }
    print(json.dumps(result))
    return 0 if result.get("ok") or result.get("status") == "cancelled" else 1


if __name__ == "__main__":
    raise SystemExit(main())
