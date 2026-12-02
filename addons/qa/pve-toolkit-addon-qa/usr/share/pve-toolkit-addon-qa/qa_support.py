#!/usr/bin/python3
"""Manage optional PVE Toolkit qualification jobs and support archives."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))

STATE_ROOT = Path("/var/lib/pve-toolkit/optional-support/qa-support")
JOB_ROOT = STATE_ROOT / "jobs"
PROGRESS_ROOT = STATE_ROOT / "progress"
WORKSPACE = STATE_ROOT / "workspace"
LOCK_FILE = STATE_ROOT / ".job.lock"
RUNNER = Path("/usr/sbin/pve-toolkit-final-qualification")
QUALIFICATION_ROOT = Path("/usr/share/pve-toolkit-addon-qa/qualification")
MANIFEST_ROOT = QUALIFICATION_ROOT / "manifests"
LOG_FILE = STATE_ROOT / "qualification.log"
BOOT_ID_FILE = Path("/proc/sys/kernel/random/boot_id")
QA_PACKAGE = "pve-toolkit-addon-qa"
CORE_PACKAGE = "pve-toolkit-core"
MAX_JOB_BYTES = 1024 * 1024
MAX_JOB_SCAN_BYTES = 16 * 1024 * 1024
MAX_JOB_ENTRIES = 128
JOB_SCAN_SECONDS = 2
MAX_JOB_RUNTIME = 2 * 60 * 60
START_GRACE = 30
ACTIVE_STATES = {"queued", "running", "starting"}
TERMINAL_STATES = {"done", "error", "cancelled", "deferred"}
ARCHIVE_KIND = "cluster-archive"
QUALIFICATION_KIND = "qualification"
CAMPAIGN_RE = re.compile(r"^[a-f0-9]{32}$")
JOB_RE = re.compile(r"^[a-f0-9]{32}$")
HASH_RE = re.compile(r"^[a-f0-9]{64}$")
NODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
BUNDLE_RE = re.compile(r"^pve-toolkit-support-[A-Za-z0-9_.-]+\.tar\.gz$")
PROVENANCE_FIELDS = (
    "suite_version", "flavor", "package_version", "core_version",
    "manifest_sha256", "runner_sha256", "qualification_payload_sha256",
)


def now() -> str:
    """Return one UTC timestamp suitable for evidence metadata."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def atomic_write(path: Path, data: dict) -> None:
    """Refuse unqualified legacy publication before file I/O."""
    raise RuntimeError("QA legacy publication is held")


def job_lock():
    """Refuse unqualified legacy writable lock acquisition."""
    raise RuntimeError("QA writable job lock is held")


def job_path(job: str) -> Path:
    """Return a validated job-state path."""
    if len(job) != 32 or any(ch not in "0123456789abcdef" for ch in job):
        raise ValueError("invalid job id")
    return JOB_ROOT / f"{job}.json"


def _metadata(info: os.stat_result) -> tuple:
    """Bind observations to identity, ownership, size and change times."""
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid,
            info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _private_directory(info: os.stat_result) -> None:
    """Reject non-private or foreign retained state directories."""
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != 0o700):
        raise ValueError("Invalid QA state directory")


def _same_entry(fd: int, name: str, expected: tuple) -> None:
    """Verify that the observed directory entry has not been replaced."""
    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
    if _metadata(info) != expected:
        raise ValueError("QA retained state changed")


@contextmanager
def _job_directory():
    """Open the private namespace without following its final components."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    root_fd = os.open(STATE_ROOT, flags)
    try:
        root_info = os.fstat(root_fd)
        _private_directory(root_info)
        root_snapshot = _metadata(root_info)
        try:
            jobs_fd = os.open(JOB_ROOT.name, flags, dir_fd=root_fd)
        except FileNotFoundError:
            yield None
            try:
                os.stat(JOB_ROOT.name, dir_fd=root_fd, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise ValueError("QA job directory appeared")
        else:
            try:
                info = os.fstat(jobs_fd)
                _private_directory(info)
                snapshot = _metadata(info)
                yield jobs_fd
                if _metadata(os.fstat(jobs_fd)) != snapshot:
                    raise ValueError("QA job directory changed")
                _same_entry(root_fd, JOB_ROOT.name, snapshot)
            finally:
                os.close(jobs_fd)
        if (_metadata(os.fstat(root_fd)) != root_snapshot
                or _metadata(STATE_ROOT.lstat()) != root_snapshot):
            raise ValueError("QA state directory changed")
    finally:
        os.close(root_fd)


def _decode_job(raw: bytes, job: str) -> dict:
    """Validate legacy identity and fields used in read-only decisions."""
    from qa_readiness import decode_observation
    row = decode_observation(raw)
    if (type(row) is not dict or row.get("job") != job
            or type(row.get("status")) is not str
            or row["status"] not in ACTIVE_STATES | TERMINAL_STATES
            or row.get("kind", QUALIFICATION_KIND) not in
            (QUALIFICATION_KIND, ARCHIVE_KIND)):
        raise ValueError("Invalid retained QA record")
    for field in ("pid", "pid_start_ticks", "runner_pid",
                  "runner_pid_start_ticks"):
        if field in row and (type(row[field]) is not int or row[field] < 0):
            raise ValueError("Invalid retained QA process identity")
    return row


def _read_job_entry(fd: int, job: str, limit: int) -> tuple:
    """Read a bounded regular file and corroborate its retained identity."""
    name = f"{job}.json"
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    file_fd = os.open(name, flags, dir_fd=fd)
    with os.fdopen(file_fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1
                or not 0 < info.st_size <= limit):
            raise ValueError("Invalid retained QA file")
        before = _metadata(info)
        raw = handle.read(info.st_size + 1)
        if (len(raw) != info.st_size
                or _metadata(os.fstat(handle.fileno())) != before):
            raise ValueError("QA retained state changed")
        row = _decode_job(raw, job)
        _same_entry(fd, name, before)
    return row, before, len(raw)


def read_job(job: str) -> dict:
    """Distinguish stable absence from invalid or unavailable state."""
    job_path(job)
    missing = False
    try:
        with _job_directory() as fd:
            if fd is None:
                missing = True
            else:
                try:
                    row, _, _ = _read_job_entry(fd, job, MAX_JOB_BYTES)
                except FileNotFoundError:
                    # A failed read is absence only if the name is still absent.
                    try:
                        os.stat(f"{job}.json", dir_fd=fd, follow_symlinks=False)
                    except FileNotFoundError:
                        missing = True
                    else:
                        raise ValueError("QA retained state changed")
    except (OSError, ValueError, RecursionError, TypeError):
        raise RuntimeError("QA retained state unavailable or invalid") from None
    if missing:
        raise FileNotFoundError("qualification job not found")
    return row


def persist_job(state: dict) -> None:
    """Refuse legacy unqualified retained-state publication."""
    raise RuntimeError("QA retained job publication is held")


def log_event(action: str, message: str, **fields: object) -> None:
    """Refuse unqualified legacy log publication."""
    raise RuntimeError("QA legacy log publication is held")


def rotate_log() -> None:
    """Preserve existing logs until retention authority is qualified."""
    raise RuntimeError("QA legacy log rotation is held")


def _scan_jobs() -> list[dict]:
    """Acquire all retained records within a shared cooperative budget."""
    deadline = time.monotonic() + JOB_SCAN_SECONDS
    rows = []
    remaining = MAX_JOB_SCAN_BYTES
    try:
        with _job_directory() as fd:
            if fd is None:
                return []
            with os.scandir(fd) as entries:
                for entry in entries:
                    if (len(rows) >= MAX_JOB_ENTRIES
                            or time.monotonic() >= deadline
                            or not entry.name.endswith(".json")
                            or not JOB_RE.fullmatch(entry.name[:-5])):
                        raise ValueError("Invalid or excessive QA entries")
                    row, snapshot, size = _read_job_entry(
                        fd, entry.name[:-5], min(MAX_JOB_BYTES, remaining))
                    rows.append((row, snapshot, entry.name))
                    remaining -= size
            for _, snapshot, name in rows:
                if time.monotonic() >= deadline:
                    raise ValueError("QA scan deadline exceeded")
                _same_entry(fd, name, snapshot)
        if time.monotonic() >= deadline:
            raise ValueError("QA scan deadline exceeded")
    except (OSError, ValueError, RecursionError, TypeError):
        raise RuntimeError("QA retained state unavailable or invalid") from None
    rows.sort(key=lambda item: (item[1][-2], item[2]), reverse=True)
    return [row for row, _, _ in rows]


def job_rows() -> list[Path]:
    """Return paths for a complete validated retained observation."""
    return [job_path(row["job"]) for row in _scan_jobs()]


def prune_jobs() -> None:
    """Preserve historical evidence pending qualified retention authority."""
    return None


def boot_id() -> str:
    """Return the current Linux boot id used to reject stale PIDs."""
    try:
        return BOOT_ID_FILE.read_text().strip()
    except OSError:
        return ""


def process_start_ticks(pid: int) -> int:
    """Return /proc start ticks for one process, or zero if it vanished."""
    try:
        text = Path(f"/proc/{pid}/stat").read_text()
        tail = text[text.rfind(")") + 1:].split()
        return int(tail[19]) if len(tail) > 19 else 0
    except (OSError, ValueError):
        return 0


def worker_identity(pid: int) -> dict[str, object]:
    """Return the identity fields required to validate a detached worker."""
    return {
        "pid": pid,
        "pid_start_ticks": process_start_ticks(pid),
        "boot_id": boot_id(),
    }


def process_matches(state: dict, prefix: str = "") -> bool:
    """Return whether one recorded process identity still matches Linux state."""
    pid = int(state.get(f"{prefix}pid") or 0)
    expected_ticks = int(state.get(f"{prefix}pid_start_ticks") or 0)
    expected_boot = str(state.get(f"{prefix}boot_id") or state.get("boot_id") or "")
    if pid <= 1 or not expected_ticks or not expected_boot:
        return False
    return boot_id() == expected_boot and process_start_ticks(pid) == expected_ticks


def terminate_process_group(state: dict, prefix: str = "") -> bool:
    """Refuse unqualified process-group signalling."""
    raise RuntimeError("QA process signalling is held")


def terminate_job_processes(state: dict) -> None:
    """Refuse unqualified termination before process observation."""
    raise RuntimeError("QA process signalling is held")

def job_age(state: dict) -> float:
    """Return seconds since the job started or was created."""
    value = str(state.get("started_utc") or state.get("created_utc") or "")
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        return MAX_JOB_RUNTIME + 1
    return max(0.0, time.time() - stamp.timestamp())


def stale_reason(state: dict) -> str:
    """Return why an active job must be closed, or an empty string."""
    if state.get("status") not in ACTIVE_STATES:
        return ""
    if job_age(state) > MAX_JOB_RUNTIME:
        return "job worker exceeded the maximum runtime"
    if not state.get("pid") and job_age(state) <= START_GRACE:
        return ""
    if not process_matches(state):
        return "job worker disappeared or its PID identity changed"
    return ""


def close_stale_job(state: dict, reason: str) -> dict:
    """Refuse automatic process termination and historical state repair."""
    raise RuntimeError("QA stale job repair is held")


def active_job() -> dict | None:
    """Return an observed active qualification job without repair."""
    return active_kind(QUALIFICATION_KIND)


def active_archive_job() -> dict | None:
    """Return an observed active archive job without repair."""
    return active_kind(ARCHIVE_KIND)


def active_kind(kind: str, repair: bool = True) -> dict | None:
    """Return the first observed active claim without repair."""
    if kind not in (QUALIFICATION_KIND, ARCHIVE_KIND):
        raise ValueError("Invalid QA job kind")
    return _first_active(_scan_jobs(), kind)


def refresh_job(job: str) -> dict:
    """Report retained metadata without claiming worker liveness."""
    return dict(read_job(job), lifecycle_verified=False)


def initial_state(job: str, campaign: str, advance: bool, browser: bool, note: str) -> dict:
    """Build one bounded initial job record."""
    return {
        "ok": True,
        "kind": QUALIFICATION_KIND,
        "job": job,
        "campaign_id": campaign,
        "status": "queued",
        "progress": 0,
        "phase": "queued",
        "created_utc": now(),
        "advance": bool(advance),
        "browser_confirmed": bool(browser),
        "browser_note": note[:512],
    }


def launch_worker(job: str) -> subprocess.Popen:
    """Refuse detached legacy worker launch before process I/O."""
    raise RuntimeError("QA worker launch is held")


def register_worker(state: dict, proc: subprocess.Popen) -> dict:
    """Refuse unqualified worker registration without modifying inputs."""
    raise RuntimeError("QA worker registration is held")


def reset_campaign(confirmation: str) -> dict:
    """Refuse unqualified legacy campaign reset before I/O."""
    raise RuntimeError("QA campaign reset is held")


def automation_tools():
    sys.path.insert(0,str(QUALIFICATION_ROOT/"tools"))
    import qa_automation_contract
    return qa_automation_contract


def automation_authorize(policy_id,actor):
    contract=automation_tools();meta=require_compatible();nodes=cluster_node_state()
    if nodes["configured"]!=nodes["online"]:raise ValueError("Every configured lab node must be online")
    require_quorum(nodes["configured"])
    policy=contract.read_policy(policy_id,actor=actor,meta=meta,nodes=nodes["configured"])
    if not set(policy["allowed_operations"]) & {"capture-evidence","capture-prepared"}:raise ValueError("Read-only observe policy cannot launch qualification")
    if policy["external_interlock_required"]:raise ValueError("Certified shared CVC/Suite ledger is unavailable")
    from qa_lab_resources import validate_resources, require_authority
    require_authority(policy,actor,subprocess.run)
    resources=validate_resources(pvesh_json,policy)
    return {"ok":True,"policy":policy,"policy_sha256":contract.digest(policy),"nodes":policy["nodes"],"vmids":policy["resources"]["vmids"],"storages":policy["resources"]["storages"],"observed_resources":resources}


def reserve_start(job,campaign,admission_round,meta,coordinator,automation=None):
    """Refuse unqualified reservation before any writable lock."""
    raise RuntimeError("QA launch reservation is held")


def start(campaign: str, advance: bool, browser_confirmed: bool, browser_note: str, *, job_id: str = "", admission_round: str = "", lab_policy: str = "", browser_evidence: str = "", actor: str = "root@pam", prepared_evidence: str = "") -> dict:
    """Refuse unqualified direct launch before any probe or write."""
    raise RuntimeError("QA direct launch is held")


def support_bundle(node: str) -> dict:
    """Refuse the unqualified legacy support collection before any I/O."""
    return {"ok": False, "error": "QA support archive collection is held"}


def progress_path(job: str) -> Path:
    """Return the private progress sidecar for one qualification job."""
    return PROGRESS_ROOT / f"{job}.json"


def runner_command(state: dict) -> list[str]:
    """Build the single final-runner invocation for one job."""
    command = [
        str(RUNNER), "--root", str(WORKSPACE),
        "--controller-mode", "embedded",
        "--progress-file", str(progress_path(str(state["job"]))),
    ]
    mode_path = Path("/etc/pve-toolkit/qa-support.json")
    try:
        mode = json.loads(mode_path.read_text()).get("qualification_mode", "adaptive")
    except (OSError, ValueError, json.JSONDecodeError):
        mode = "adaptive"
    if mode not in ("strict", "adaptive"):
        raise ValueError("qualification_mode must be strict or adaptive")
    command.extend(["--qualification-mode", mode])
    automation=state.get("automation")
    if automation:
        context=automation_authorize(automation["policy_id"],automation["actor"])
        if context["policy_sha256"]!=automation["policy_sha256"]:raise ValueError("Approved lab policy changed while queued")
        policy=context["policy"];command[command.index("--qualification-mode")+1]=policy["qualification_mode"]
        command.extend(["--no-auto-select-vms","--qa-lab-policy",automation["policy_id"],"--qa-policy-sha256",automation["policy_sha256"],"--qa-actor",automation["actor"],"--qa-campaign",state["campaign_id"],"--qa-round",state["admission_round"]])
        for vmid in policy["resources"]["timesync_vmids"]:command.extend(["--timesync-vm",str(vmid)+":"+policy["resources"]["timesync_modes"][str(vmid)]])
        if policy["resources"]["virtual_nvme_vmid"]:command.extend(["--virtual-nvme-vmid",str(policy["resources"]["virtual_nvme_vmid"])])
        control=state.get('automation_control') or {}
        if not control.get('deadline') or control.get('operation') not in policy['allowed_operations']:raise ValueError("Node-side capture budget/action is missing")
        command.extend(['--qa-deadline',str(control['deadline']),'--qa-operation',control['operation']])
        if control.get('operation')=='capture-prepared':
            command.extend(['--prepared-evidence',automation['prepared_evidence'],'--qa-prior-round',control['prior_round'],'--qa-action-id',control['action']['action_id'],'--prepared-admitted-at',str(control['prepared_verification']['verified_at'])])
        if automation["browser_evidence"]:
            command.extend(["--browser-evidence",automation["browser_evidence"],'--browser-admitted-at',str(automation['browser_verification']['verified_at'])])
    if state.get("advance"):
        command.append("--advance")
    if state.get("browser_confirmed"):
        note = str(state.get("browser_note") or "Browser schema verified by QA UI")
        command.extend([
            "--browser-native-storage-confirmed",
            "--browser-native-storage-note", note,
        ])
    return command


def sync_runner_progress(state: dict) -> None:
    """Reject unbound progress rather than modify a retained job from it."""
    raise RuntimeError("QA runner progress acquisition is held")


def bind_runner(state: dict, proc: subprocess.Popen) -> None:
    """Refuse unqualified runner binding without modifying inputs."""
    raise RuntimeError("QA runner binding is held")


def runner_result(proc: subprocess.Popen, out, err,
                  report_after: float = 0) -> tuple[int, dict, str]:
    """Reject legacy unbound reports without reading or waiting on inputs."""
    return 1, {}, "QA runner result acquisition is held"


def run_runner(state: dict) -> tuple[int, dict, str]:
    """Refuse unqualified runner execution before any process or file I/O."""
    return 1, {}, "QA runner execution is held"


def worker(job: str) -> dict:
    """Keep legacy worker invocation held without rewriting retained jobs."""
    raise RuntimeError("QA worker execution is held")


def finish_job(state: dict, rc: int, bundle: dict) -> dict:
    """Refuse unqualified legacy terminal publication before I/O."""
    raise RuntimeError("QA terminal publication is held")


def cancel(job: str) -> dict:
    """Refuse unqualified legacy cancellation before I/O."""
    raise RuntimeError("QA cancellation is held")


def latest() -> dict:
    """Return the latest validated record or stable observed absence."""
    return _latest_qualification(_scan_jobs())


MAX_PAYLOAD_BYTES = 16 * 1024 * 1024
MAX_PAYLOAD_ENTRIES = 512
MAX_MANIFEST_BYTES = 64 * 1024


def sha256(path: Path) -> str:
    """Measure bounded local bytes; never imply package authenticity."""
    from qa_observation import stable_read
    try:
        raw, _, _ = stable_read(path, MAX_PAYLOAD_BYTES)
        return hashlib.sha256(raw).hexdigest() if raw is not None else ""
    except (OSError, ValueError):
        return ""


def _payload_census(root: Path, deadline: float) -> tuple:
    """Bound traversal, refuse links/special files and retain directory metadata."""
    pending, files, directories = [root], [], {}
    count = 0
    while pending:
        if time.monotonic() >= deadline:
            raise ValueError("Qualification traversal deadline exceeded")
        directory = pending.pop()
        info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError("Invalid qualification directory")
        directories[directory] = _metadata(info)
        with os.scandir(directory) as entries:
            for entry in entries:
                count += 1
                if count > MAX_PAYLOAD_ENTRIES or time.monotonic() >= deadline:
                    raise ValueError("Qualification traversal limit exceeded")
                path = Path(entry.path)
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode):
                    if path.name != "__pycache__":
                        pending.append(path)
                elif stat.S_ISREG(info.st_mode):
                    if path.suffix not in {".pyc", ".pyo"}:
                        files.append((path, _metadata(info)))
                else:
                    raise ValueError("Invalid qualification payload entry")
    return sorted(files), directories


def tree_sha256(root: Path, deadline: float | None = None) -> str:
    """Measure a bounded, repeated local census with the legacy digest format."""
    from qa_observation import stable_read
    local_deadline = time.monotonic() + 2
    deadline = local_deadline if deadline is None else min(deadline, local_deadline)
    digest = hashlib.sha256()
    remaining = MAX_PAYLOAD_BYTES
    try:
        files, directories = _payload_census(root, deadline)
        if not files:
            return ""
        for path, expected in files:
            if time.monotonic() >= deadline:
                return ""
            raw, observed, _ = stable_read(path, remaining)
            if raw is None or observed != expected:
                return ""
            remaining -= len(raw)
            digest.update(path.relative_to(root).as_posix().encode())
            digest.update(b"\0")
            digest.update(raw)
        if (_payload_census(root, deadline) != (files, directories)
                or time.monotonic() >= deadline):
            return ""
    except (OSError, ValueError):
        return ""
    return digest.hexdigest()


def _metadata_command(argv: list[str], deadline: float | None = None) -> str:
    """Admit only exact local manager and two package queries."""
    import qa_readiness
    allowed = [["/usr/bin/pveversion"]] + [
        ["/usr/bin/dpkg-query", "-W", "-f=${Status}\t${Version}", package]
        for package in (CORE_PACKAGE, QA_PACKAGE)]
    if argv not in allowed:
        return ""
    try:
        local_deadline = time.monotonic() + 5
        deadline = local_deadline if deadline is None else min(deadline, local_deadline)
        raw = qa_readiness._capture_probe(argv, deadline, 16384)
        qa_readiness._remaining(deadline)
        return raw.decode('ascii').strip()
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return ""


def package_version(package: str) -> str:
    """Observe an installed package version, rejecting partial dpkg states."""
    import qa_readiness
    if package not in (CORE_PACKAGE, QA_PACKAGE):
        return ""
    value = _metadata_command(["/usr/bin/dpkg-query", "-W",
                               "-f=${Status}\t${Version}", package])
    status, separator, version = value.partition("\t")
    if (separator and status == "install ok installed"
            and re.fullmatch(qa_readiness.VERSION_PATTERN, version)):
        return version
    return ""


def pve_major(deadline: float | None = None) -> int:
    """Observe a single native manager version line with bounded output."""
    raw = _metadata_command(["/usr/bin/pveversion"], deadline)
    match = re.fullmatch(r"pve-manager/([0-9]{1,2})\.[^\r\n]{1,512}", raw)
    return int(match.group(1)) if match else 0


def _manifest_observation(deadline: float) -> tuple:
    """Return exact manifest bytes, identity and parsed matrix under one budget."""
    from qa_observation import stable_read
    from qa_readiness import _remaining, decode_observation, package_matrix
    _remaining(deadline)
    if pve_major(deadline) != 9:
        raise RuntimeError("unable to determine supported Proxmox major")
    path = MANIFEST_ROOT / "pve9.json"
    _remaining(deadline)
    snapshot = stable_read(path, MAX_MANIFEST_BYTES)
    data = decode_observation(snapshot[0])
    package_matrix(data)
    _remaining(deadline)
    return path, data, snapshot


def local_manifest() -> tuple[str, Path, dict]:
    """Load a bounded embedded PVE9 manifest; no provenance authority."""
    path, data, _ = _manifest_observation(time.monotonic() + 5)
    return "pve9", path, data


def required_core_version(manifest: dict) -> str:
    """Return the Core Debian version embedded in one flavor manifest."""
    filename = manifest.get("core_package")
    if type(filename) is not str:
        return ""
    match = re.fullmatch(r"pve-toolkit-core_([0-9][A-Za-z0-9.+:~\-]{0,127})_all\.deb", filename)
    return match.group(1) if match else ""


def version_ge(installed: str, required: str) -> bool:
    """Compare Debian versions using dpkg semantics."""
    from qa_readiness import VERSION_PATTERN
    if not all(type(v) is str and re.fullmatch(VERSION_PATTERN, v)
               for v in (installed, required)):
        return False
    try:
        result = subprocess.run(
            ["/usr/bin/dpkg", "--compare-versions", installed, "ge", required],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, check=False,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def _matching_payload(deadline: float) -> tuple[str, str]:
    """Corroborate the runner observation around the bounded payload census."""
    from qa_observation import stable_read
    from qa_readiness import _remaining
    runner = QUALIFICATION_ROOT / "tools/pve_toolkit_suite_final_qualification.py"
    _remaining(deadline)
    initial = stable_read(runner, MAX_PAYLOAD_BYTES)
    payload_hash = tree_sha256(QUALIFICATION_ROOT, deadline)
    _remaining(deadline)
    if not payload_hash or initial[0] is None or stable_read(
            runner, MAX_PAYLOAD_BYTES) != initial:
        raise ValueError("Qualification payload unavailable or changed")
    _remaining(deadline)
    return hashlib.sha256(initial[0]).hexdigest(), payload_hash


def _compatibility_observation(deadline: float) -> tuple[dict, dict, dict]:
    """Acquire one corroborated package/manifest view; never authorize QA."""
    from qa_observation import stable_read
    from qa_readiness import _remaining, observe_packages, package_matrix
    errors = ["QA migration incomplete: native qualification unverified"]
    held = {"ok": False, "provenance_verified": False, "errors": errors,
            "observation_matched": False}
    try:
        path, manifest, snapshot = _manifest_observation(deadline)
        wanted = package_matrix(manifest)
        installed = observe_packages(wanted, deadline)
        runner_hash, payload_hash = _matching_payload(deadline)
        final_packages = observe_packages(wanted, deadline)
        _remaining(deadline)
        if (final_packages != installed or
                stable_read(path, MAX_MANIFEST_BYTES) != snapshot):
            raise ValueError("Qualification metadata changed")
        _remaining(deadline)
        suite = manifest.get("suite_version")
        if type(suite) is not str or not re.fullmatch(
                r"[0-9][A-Za-z0-9.+:~\-]{0,127}", suite):
            raise ValueError("Invalid suite version")
    except (OSError, RuntimeError, ValueError, TypeError, RecursionError):
        errors.append("QA compatibility observation unavailable or changed")
        return held, {}, {}
    if any(status not in ("install ok installed", "hold ok installed")
           or version != wanted[name] for name, (status, version) in installed.items()):
        errors.append("Suite package state or version mismatch")
    held.update(observation_matched=True, suite_version=suite, flavor="pve9",
                package_version=installed[QA_PACKAGE][1],
                core_version=installed[CORE_PACKAGE][1],
                required_core_version=wanted[CORE_PACKAGE],
                manifest_sha256=hashlib.sha256(snapshot[0]).hexdigest(),
                runner_sha256=runner_hash, qualification_payload_sha256=payload_hash)
    return held, manifest, installed


def compatibility() -> dict:
    """Return bounded compatibility metadata, not package provenance authority."""
    meta, _, _ = _compatibility_observation(time.monotonic() + 45)
    return meta


def require_compatible() -> dict:
    """Return local provenance or reject a qualification mutation."""
    meta = compatibility()
    if not meta.get("ok"):
        errors = meta.get("errors") or [meta.get("error") or "incompatible QA runtime"]
        raise RuntimeError("; ".join(str(item) for item in errors))
    return meta


def _native_route(path: str, params: list[str] | None) -> type:
    """Admit exact GET routes and parameter shapes, never arbitrary argv."""
    if type(path) is not str or (params is not None and (
            type(params) is not list or any(type(arg) is not str
                                           for arg in params))):
        raise ValueError("QA native observation route refused")
    args = params if params is not None else []
    if path == "/cluster/resources" and args == ["--type", "node"]:
        return list
    if path == "/cluster/status" and not args:
        return list
    match = re.fullmatch(
        r"/nodes/[A-Za-z0-9][A-Za-z0-9-]{0,62}/scan/"
        r"(pve-toolkit-qa-status|pve-toolkit-qa-run-status)", path)
    if match:
        if match[1] == "pve-toolkit-qa-status" and not args:
            return dict
        if (match[1] == "pve-toolkit-qa-run-status" and len(args) == 2
                and args[0] == "--job" and JOB_RE.fullmatch(args[1])):
            return dict
    raise ValueError("QA native observation route refused")


def pvesh_json(path: str, params: list[str] | None = None,
               *, timeout: float = 8) -> dict | list:
    """Acquire one bounded GET; remote provenance and ACL remain unverified."""
    import qa_readiness

    expected = _native_route(path, params)
    if type(timeout) not in (int, float) or not 0 < timeout <= 20:
        raise ValueError("Invalid QA native observation timeout")
    deadline = time.monotonic() + min(timeout, 8)
    command = ["/usr/bin/pvesh", "get", path, "--output-format", "json",
               *(params or [])]
    try:
        raw = qa_readiness._capture_probe(command, deadline,
                                          qa_readiness.MAX_OUTPUT)
        data = qa_readiness.decode_observation(raw)
        if type(data) is not expected:
            raise ValueError("Unexpected native response shape")
        qa_readiness._remaining(deadline)
        return data
    except (OSError, ValueError, RecursionError, subprocess.TimeoutExpired):
        raise RuntimeError("QA native observation unavailable or invalid") from None


def cluster_node_state() -> dict:
    """Return strict visible node sets, not authenticated full membership."""
    import qa_readiness

    try:
        rows = pvesh_json("/cluster/resources", ["--type", "node"])
        nodes = qa_readiness.cluster_snapshot(rows)
    except (ValueError, RuntimeError):
        raise RuntimeError("QA visible node inventory unavailable or invalid") from None
    return {"configured": sorted(nodes),
            "online": sorted(node for node, status in nodes.items()
                             if status == "online")}


def online_cluster_nodes() -> list[str]:
    """Return the exact online-node set used for cluster evidence closure."""
    nodes = cluster_node_state()["online"]
    if not nodes:
        raise RuntimeError("cluster online-node inventory is empty")
    return nodes


def archive_readiness() -> dict:
    """Project visible nodes without granting archive admission."""
    state = cluster_node_state()
    missing = sorted(set(state["configured"]) - set(state["online"]))
    return {"ready": False, "configured_nodes": None,
            "visible_nodes": state["configured"],
            "online_nodes": state["online"], "missing_nodes": missing,
            "cluster_visibility_verified": False,
            "reason": "QA support archive admission is held"}


def require_quorum(nodes: list[str]) -> None:
    """Fail closed when a multi-node cluster is not quorate."""
    if len(nodes) == 1:
        return
    data = pvesh_json("/cluster/status")
    rows = data if isinstance(data, list) else []
    cluster = next((row for row in rows if isinstance(row, dict) and row.get("type") == "cluster"), {})
    if int(cluster.get("quorate") or 0) != 1:
        raise RuntimeError("cluster is not quorate; refusing qualification archive")


def node_api(node: str, endpoint: str, params: list[str] | None = None,
             *, timeout: float = 8) -> dict:
    """Read one exact QA endpoint, rejecting malformed locators before I/O."""
    if (type(node) is not str or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9-]{0,62}", node)
            or endpoint not in ("pve-toolkit-qa-status",
                                "pve-toolkit-qa-run-status")):
        raise ValueError("QA native observation route refused")
    data = pvesh_json(f"/nodes/{node}/scan/{endpoint}", params,
                      timeout=timeout)
    if type(data) is not dict or data.get("ok") is False:
        raise RuntimeError("QA native observation unavailable or invalid")
    return data


def validate_provenance(reference: dict, current: dict, node: str) -> None:
    """Require exact qualification provenance equality across the cluster."""
    for field in PROVENANCE_FIELDS:
        value = str(current.get(field) or "")
        if not value:
            raise RuntimeError(f"{node}: missing provenance field {field}")
        if value != str(reference.get(field) or ""):
            raise RuntimeError(f"{node}: qualification provenance mismatch: {field}")
    for field in ("manifest_sha256", "runner_sha256", "qualification_payload_sha256"):
        if not HASH_RE.fullmatch(str(current.get(field) or "")):
            raise RuntimeError(f"{node}: invalid {field}")


def requested_jobs(members: object, online: list[str]) -> dict[str, str]:
    """Reduce browser input to a strict node->job request map."""
    if not isinstance(members, list) or not members:
        raise ValueError("QA cluster members must be a non-empty list")
    rows: dict[str, str] = {}
    for item in members:
        if not isinstance(item, dict):
            raise ValueError("QA cluster member must be an object")
        node, job = str(item.get("node") or ""), str(item.get("job") or "")
        if not NODE_RE.fullmatch(node) or not JOB_RE.fullmatch(job):
            raise ValueError("QA cluster member node/job is invalid")
        if node in rows:
            raise ValueError(f"duplicate QA cluster member: {node}")
        rows[node] = job
    if set(rows) != set(online):
        raise RuntimeError("QA archive membership does not match all online cluster nodes")
    return rows


def canonical_member(node: str, job: str, reference: dict) -> dict:
    """Fetch and validate terminal evidence directly from one PVE node."""
    state = node_api(node, "pve-toolkit-qa-run-status", ["--job", job])
    current = node_api(node, "pve-toolkit-qa-status").get("compatibility") or {}
    captured = state.get("compatibility") or {}
    validate_provenance(reference, current, node)
    validate_provenance(reference, captured, node)
    if state.get("status") != "done" or state.get("phase") != "complete":
        raise RuntimeError(f"{node}: qualification job is not terminal-complete")
    qstatus, exit_code = state.get("qualification_status"), state.get("qualification_exit")
    coordinator = coordinator_node()
    if node == coordinator:
        valid = (qstatus, exit_code) in {("pass", 0), ("pending", 2)} and state.get("role") == "coordinator"
    else:
        valid = qstatus == "delegated" and exit_code is None and state.get("role") == "observer"
    if not valid:
        raise RuntimeError(f"{node}: inconsistent qualification terminal verdict")
    bundle = state.get("support_bundle") or {}
    filename = str(bundle.get("file") or "")
    if not bundle.get("ok") or not BUNDLE_RE.fullmatch(filename):
        raise RuntimeError(f"{node}: valid node support bundle is missing")
    campaign = str(state.get("campaign_id") or "")
    if not CAMPAIGN_RE.fullmatch(campaign):
        raise RuntimeError(f"{node}: campaign id is missing or invalid")
    import qa_admission
    admission = qa_admission.retained()
    if admission and not admission.get('retired'):
        entry = admission.get('jobs', {}).get(node, {})
        if admission['campaign'] != campaign or entry.get('job') != job or state.get('admission_round') != admission['round']:
            raise RuntimeError(f"{node}: evidence does not belong to the admitted cluster round")
    return {
        "node": node, "job": job, "campaign_id": campaign, "admission_round": state.get("admission_round", ""), "role": state.get("role"),
        "job_status": "done", "qualification_status": qstatus,
        "qualification_exit": exit_code, "phase": "complete",
        "completed_utc": str(state.get("completed_utc") or ""),
        "file": filename, "compatibility": captured,
    }


def verify_cluster_members(members: object, meta: dict) -> list[dict]:
    """Build canonical cluster evidence from server-fetched node job state."""
    online = online_cluster_nodes()
    require_quorum(online)
    jobs = requested_jobs(members, online)
    rows = [canonical_member(node, jobs[node], meta) for node in online]
    campaigns = {row["campaign_id"] for row in rows}
    if len(campaigns) != 1:
        raise RuntimeError("qualification jobs belong to different campaigns")
    return rows


def members_sha256(members: list[dict]) -> str:
    """Return deterministic SHA-256 for canonical per-node cluster evidence."""
    payload = json.dumps(members, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def write_cluster_summary(members: list[dict], meta: dict) -> Path:
    """Refuse unqualified cluster summary publication."""
    raise RuntimeError("QA cluster summary publication is held")


def build_cluster_archive(members_json: str) -> dict:
    """Refuse legacy archive collection before any summary or archive write."""
    return {"ok": False, "error": "QA support archive collection is held"}


def launch_archive_worker(job: str) -> subprocess.Popen:
    """Refuse detached legacy archive worker launch."""
    raise RuntimeError("QA archive worker launch is held")


def start_cluster_archive(members_json: str, request_id: str = "", actor: str = "root@pam") -> dict:
    """Refuse unqualified archive admission before any probe or write."""
    raise RuntimeError("QA archive admission is held")


def archive_request_status(request_id: str) -> dict:
    """Corroborate a legacy archive request without authorizing replay."""
    from qa_observation import stable_read
    from qa_readiness import decode_observation
    if type(request_id) is not str or not JOB_RE.fullmatch(request_id):
        raise ValueError("Invalid archive request ID")
    path = STATE_ROOT / "archive-requests" / (request_id + ".json")
    try:
        first = stable_read(path, 16384)
        identity = first[1]
        if (identity is None or identity[3] != os.geteuid()
                or identity[5] != 1 or identity[2] & 0o022):
            raise ValueError("Untrusted archive request file")
        receipt = decode_observation(first[0])
        if (type(receipt) is not dict or set(receipt) != {
                "request_id", "job", "members_sha256", "phase"}
                or receipt["request_id"] != request_id
                or type(receipt["job"]) is not str
                or not JOB_RE.fullmatch(receipt["job"])
                or receipt["phase"] != "RESERVED"
                or type(receipt["members_sha256"]) is not str
                or not HASH_RE.fullmatch(receipt["members_sha256"])):
            raise ValueError("Invalid archive request")
        with _job_directory() as fd:
            if fd is None:
                raise ValueError("Missing archive job")
            job, identity, _ = _read_job_entry(fd, receipt["job"], MAX_JOB_BYTES)
            if (job.get("request_id") != request_id or job.get("kind") != ARCHIVE_KIND
                    or job.get("request_members_sha256") != receipt["members_sha256"]
                    or stable_read(path, 16384) != first):
                raise ValueError("Archive request changed")
            _same_entry(fd, receipt["job"] + ".json", identity)
    except (OSError, ValueError, TypeError, RecursionError):
        raise RuntimeError("QA archive request unavailable or invalid") from None
    return {"ok": True, "request_id": request_id,
            "job": dict(job, lifecycle_verified=False), "replay_held": True}


def archive_worker(job: str) -> dict:
    """Refuse legacy archive workers without modifying retained jobs."""
    raise RuntimeError("QA archive worker execution is held")


def maintenance() -> dict:
    """Validate retained metadata without locks, process signals or cleanup."""
    _scan_jobs()
    return {"ok": True, "repair_held": True, "retention_held": True}


def removal_check() -> dict:
    """Refuse unqualified removal without opening locks or retained files."""
    raise RuntimeError("QA package removal and upgrade are held")


def coordinator_node() -> str:
    """Keep campaign ownership on the deterministic coordinator; never auto-fail over."""
    return cluster_node_state()["configured"][0]


def _first_active(rows: list[dict], kind: str) -> dict | None:
    """Select a representative active claim from one ordered observation."""
    for row in rows:
        if (row.get("kind", QUALIFICATION_KIND) == kind
                and row["status"] in ACTIVE_STATES):
            return dict(row, lifecycle_verified=False)
    return None


def _latest_qualification(rows: list[dict]) -> dict:
    """Project the newest observed qualification claim, not authenticated state."""
    for row in rows:
        if row.get("kind", QUALIFICATION_KIND) == QUALIFICATION_KIND:
            return dict(row, lifecycle_verified=False)
    return {"ok": False, "error": "no qualification job has been run",
            "lifecycle_verified": False}


def _project_job_status(rows: list[dict]) -> dict:
    """Derive all local fields from the same validated retained census."""
    counts = {QUALIFICATION_KIND: 0, ARCHIVE_KIND: 0}
    for row in rows:
        if row["status"] in ACTIVE_STATES:
            counts[row.get("kind", QUALIFICATION_KIND)] += 1
    return {
        "active": _first_active(rows, QUALIFICATION_KIND),
        "archive_active": _first_active(rows, ARCHIVE_KIND),
        "latest": _latest_qualification(rows),
        "retained_job_count": len(rows),
        "active_claim_counts": counts,
        "multiple_active_claims": sum(counts.values()) > 1,
        "lifecycle_verified": False,
        "removal_held": True,
    }


def status() -> dict:
    """Project one validated local job observation; do not infer release authority."""
    meta = compatibility()
    import qa_admission
    admission = qa_admission.retained()
    rows = _scan_jobs()
    return {
        "admission": admission,
        "ok": True,
        "installed": True,
        "package": QA_PACKAGE,
        "version": meta.get("package_version") or "unknown",
        "compatibility": meta,
        **_project_job_status(rows),
    }


def context_parser(sub):
    """Добавить справку для просмотра политик и подписей без запуска QA."""
    item = sub.add_parser(
        "automation-context",
        help="Inspect policy authority and signed evidence without starting jobs",
    )
    item.add_argument("--actor", required=True)
    for key in ("policy", "evidence", "campaign", "round"):
        item.add_argument("--" + key, default="")


def inspect_context(args):
    """Использовать точную установленную сборку для проверки контекста."""
    automation_tools()
    import qa_context

    result = qa_context.inspect(
        args.actor,
        compatibility(),
        args.policy,
        args.evidence,
        args.campaign,
        args.round,
    )
    result["node"] = socket.gethostname().split(".")[0]
    return result


def parser() -> argparse.ArgumentParser:
    """Build the internal package CLI."""
    root = argparse.ArgumentParser(prog="pve-toolkit-addon-qa", description=__doc__)
    sub = root.add_subparsers(dest="command", required=True)
    context_parser(sub)
    startp = sub.add_parser("start", help="Start or continue a qualification campaign")
    startp.add_argument("--campaign", default="")
    startp.add_argument("--round", required=True)
    internal = sub.add_parser("admitted-start", help="Internal native-lock launch")
    internal.add_argument("--payload", required=True)
    internal_reset = sub.add_parser("admitted-reset", help="Internal native-lock reset")
    internal_reset.add_argument("--confirmation", required=True)
    startp.add_argument("--advance", action="store_true")
    startp.add_argument("--browser-confirmed", action="store_true")
    startp.add_argument("--browser-note", default="")
    startp.add_argument("--lab-policy",default="");startp.add_argument("--browser-evidence",default="");startp.add_argument("--prepared-evidence",default="");startp.add_argument("--actor",default="root@pam")
    for name in ("job-status", "cancel", "worker", "cluster-archive-worker"):
        item = sub.add_parser(name, help={"job-status": "Read retained job status", "cancel": "Cancel a job and stop its owned processes", "worker": "Run an internal qualification worker", "cluster-archive-worker": "Run an internal cluster archive worker"}[name])
        item.add_argument("--job", required=True)
        if name=="job-status":item.add_argument("--automation-summary",action="store_true")
    archive = sub.add_parser("cluster-archive", help="Collect evidence from verified cluster members")
    archive.add_argument("--members-json", required=True)
    archive.add_argument("--request",default="");archive.add_argument("--actor",default="root@pam")
    archive_status=sub.add_parser("archive-request-status",help="Read exact durable archive request without replay")
    archive_status.add_argument("--request",required=True)
    sub.add_parser("last", help="Read the most recent retained job")
    sub.add_parser("prerequisites", help="Read local QA prerequisites without starting tests or changing state")
    sub.add_parser("status", help="Read module readiness and active jobs")
    sub.add_parser("automation-capabilities", help="Read versioned automation contract")
    authorizep=sub.add_parser("automation-authorize",help="Validate exact policy/actor and disposable resources without mutations")
    authorizep.add_argument("--policy",required=True);authorizep.add_argument("--actor",required=True)
    sub.add_parser("maintenance", help="Repair stale jobs with identity checks")
    sub.add_parser("removal-check", help="Refuse unqualified package removal or upgrade")
    reset = sub.add_parser('reset-campaign', help='Archive an inactive campaign and retain its evidence')
    reset.add_argument('--confirmation', required=True)
    return root


def inspect_prerequisites() -> dict:
    """Use one cooperative deadline and one corroborated package observation."""
    sys.dont_write_bytecode = True
    import qa_readiness

    deadline = time.monotonic() + 45
    meta, manifest, installed = _compatibility_observation(deadline)
    projection = qa_readiness.compatibility_preview(meta)
    result = qa_readiness.inspect_local(projection, manifest, deadline=deadline,
                                        installed=installed)
    if time.monotonic() >= deadline:
        raise RuntimeError("QA prerequisite observation deadline exceeded")
    return result


def inspect_job(args):
    """Вернуть состояние задания, убрав большие внутренние разделы по запросу."""
    data = refresh_job(args.job)
    if getattr(args, "automation_summary", False):
        data = dict(data)
        data["qualification"] = {
            k: v
            for k, v in data.get("qualification", {}).items()
            if k
            not in {
                "_details",
                "capability_plans",
                "vm_candidates",
                "cluster_readiness",
            }
        }
    return data


def dispatch_admission(args):
    """Передать операции допуска существующему контроллеру блокировок."""
    import qa_admission

    if args.command == "reset-campaign":
        return qa_admission.bridge(
            sys.modules[__name__], "qa-reset", args.confirmation
        )
    if args.command == "admitted-start":
        return qa_admission.start(
            sys.modules[__name__], **json.loads(args.payload)
        )
    if args.command == "admitted-reset":
        return qa_admission.reset(sys.modules[__name__], args.confirmation)
    payload = dict(
        campaign=args.campaign,
        attempt=args.round,
        advance=args.advance,
        browser_confirmed=args.browser_confirmed,
        browser_note=args.browser_note,
        lab_policy=getattr(args, "lab_policy", ""),
        browser_evidence=getattr(args, "browser_evidence", ""),
        prepared_evidence=getattr(args, "prepared_evidence", ""),
        actor=getattr(args, "actor", "root@pam"),
    )
    return qa_admission.bridge(
        sys.modules[__name__], "qa-start", json.dumps(payload)
    )


def dispatch(args):
    """Выбрать явную операцию CLI без неявного запуска при ошибке команды."""
    if args.command in {"reset-campaign", "start", "admitted-start", "admitted-reset"}:
        return dispatch_admission(args)
    if args.command == "automation-capabilities":
        return automation_tools().capabilities(sys.modules[__name__])
    if args.command == "automation-authorize":
        result = automation_authorize(args.policy, args.actor)
        result.pop("policy")
        return result
    if args.command == "cluster-archive":
        return start_cluster_archive(args.members_json, getattr(args, "request", ""),
                                     getattr(args, "actor", "root@pam"))
    commands = {
        "automation-context": lambda: inspect_context(args),
        "prerequisites": inspect_prerequisites, "maintenance": maintenance,
        "removal-check": removal_check, "job-status": lambda: inspect_job(args),
        "cancel": lambda: cancel(args.job), "worker": lambda: worker(args.job),
        "cluster-archive-worker": lambda: archive_worker(args.job),
        "archive-request-status": lambda: archive_request_status(args.request),
        "last": latest, "status": status,
    }
    if args.command not in commands:
        raise ValueError("Unsupported QA command")
    return commands[args.command]()


def main() -> int:
    """Run the internal QA/support controller."""
    args = parser().parse_args()
    try:
        data = dispatch(args)
    except Exception as exc:  # noqa: BLE001 - API boundary must return JSON.
        data = {"ok": False, "error": str(exc)}
    print(json.dumps(data, sort_keys=True))
    # Inspecting a retained failed job succeeded; the qualification itself did not.
    # Mutating commands and missing/invalid jobs keep their nonzero failure exit.
    if args.command in {"job-status", "last"} and isinstance(data, dict):
        job = str(data.get("job") or "")
        if JOB_RE.fullmatch(job) and data.get("status") in ACTIVE_STATES | TERMINAL_STATES:
            if args.command == "last" or job == args.job:
                return 0
    return 0 if data.get("ok") or data.get("status") in {"done", "cancelled"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
