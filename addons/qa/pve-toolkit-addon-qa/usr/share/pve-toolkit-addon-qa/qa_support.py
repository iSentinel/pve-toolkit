#!/usr/bin/python3
"""Manage optional PVE Toolkit qualification jobs and support archives."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))

STATE_ROOT = Path("/var/lib/pve-toolkit/optional-support/qa-support")
JOB_ROOT = STATE_ROOT / "jobs"
PROGRESS_ROOT = STATE_ROOT / "progress"
WORKSPACE = STATE_ROOT / "workspace"
LOCK_FILE = STATE_ROOT / ".job.lock"
RUNNER = Path("/usr/sbin/pve-toolkit-final-qualification")
SUPPORT = Path("/usr/sbin/pve-toolkit-support")
QUALIFICATION_ROOT = Path("/usr/share/pve-toolkit-addon-qa/qualification")
MANIFEST_ROOT = QUALIFICATION_ROOT / "manifests"
LOG_FILE = STATE_ROOT / "qualification.log"
BOOT_ID_FILE = Path("/proc/sys/kernel/random/boot_id")
QA_PACKAGE = "pve-toolkit-addon-qa"
CORE_PACKAGE = "pve-toolkit-core"
MAX_JOBS = 20
MAX_JOB_AGE = 14 * 24 * 60 * 60
MAX_JOB_RUNTIME = 2 * 60 * 60
START_GRACE = 30
LOCK_DEPTH = 0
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
    """Atomically persist one private JSON state file."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with temp.open("w", encoding="utf-8") as handle:
        handle.write(json.dumps(data, indent=2, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(temp, 0o600)
    os.replace(temp, path)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


@contextmanager
def job_lock():
    """Serialize qualification job lifecycle changes on this node."""
    global LOCK_DEPTH
    if LOCK_DEPTH:
        yield
        return
    STATE_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    with LOCK_FILE.open("a+", encoding="utf-8") as handle:
        os.chmod(LOCK_FILE, 0o600)
        deadline = time.monotonic() + 8
        while True:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("QA state is busy; retry the request") from None
                time.sleep(0.05)
        LOCK_DEPTH += 1
        try:
            yield
        finally:
            LOCK_DEPTH -= 1
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def job_path(job: str) -> Path:
    """Return a validated job-state path."""
    if len(job) != 32 or any(ch not in "0123456789abcdef" for ch in job):
        raise ValueError("invalid job id")
    return JOB_ROOT / f"{job}.json"


def read_job(job: str) -> dict:
    """Load one retained qualification job."""
    path = job_path(job)
    if not path.is_file():
        raise FileNotFoundError("qualification job not found")
    state = json.loads(path.read_text())
    if not isinstance(state, dict) or state.get("job") != job or state.get("status") not in ACTIVE_STATES | TERMINAL_STATES:
        raise ValueError("retained qualification job has invalid identity or status")
    return state


def persist_job(state: dict) -> None:
    """Persist under the lifecycle lock without resurrecting terminal jobs."""
    with job_lock():
        path = job_path(str(state["job"]))
        if path.exists():
            previous = read_job(str(state["job"]))
            if previous.get("status") in TERMINAL_STATES:
                state.clear()
                state.update(previous)
                return
        atomic_write(path, state)


def run_json(command: list[str], timeout: int = 300) -> tuple[int, dict, str]:
    """Execute a bounded command expected to emit one JSON object."""
    result = subprocess.run(
        command, text=True, capture_output=True, check=False, timeout=timeout,
    )
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        data = {}
    return result.returncode, data, (result.stderr or "").strip()


def log_event(action: str, message: str, **fields: object) -> None:
    """Append one bounded JSONL qualification event."""
    STATE_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    event = {"timestamp": now(), "action": action, "message": message, **fields}
    try:
        with LOG_FILE.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, sort_keys=True) + "\n")
        os.chmod(LOG_FILE, 0o600)
        rotate_log()
    except OSError:
        pass


def rotate_log() -> None:
    """Bound the package-owned JSONL log without external rotation state."""
    if not LOG_FILE.is_file() or LOG_FILE.stat().st_size <= 2 * 1024 * 1024:
        return
    data = LOG_FILE.read_bytes()[-1024 * 1024:]
    LOG_FILE.write_bytes(data.partition(b"\n")[2])
    os.chmod(LOG_FILE, 0o600)


def job_rows() -> list[Path]:
    """Return retained job files from newest to oldest."""
    if not JOB_ROOT.is_dir():
        return []
    return sorted(
        JOB_ROOT.glob("*.json"), key=lambda path: path.stat().st_mtime,
        reverse=True,
    )


def prune_jobs() -> None:
    """Retain only recent terminal job records while preserving active state."""
    import qa_admission
    admission = qa_admission.retained()
    campaign = admission.get("campaign") if admission and not admission.get("retired") else None
    pinned = {entry["job"] for entry in admission.get("jobs", {}).values()} if campaign else set()
    now_ts = time.time()
    for index, path in enumerate(job_rows()):
        try:
            row = json.loads(path.read_text())
            stale = now_ts - path.stat().st_mtime > MAX_JOB_AGE
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(row, dict):
            continue
        if row.get("automation") or row.get("request_id") or row.get("status") in ACTIVE_STATES or campaign and row.get("campaign_id") == campaign or path.stem in pinned:
            pinned.add(path.stem)
            continue
        if index >= MAX_JOBS or stale:
            path.unlink(missing_ok=True)
            progress_path(path.stem).unlink(missing_ok=True)
    if PROGRESS_ROOT.is_dir():
        for path in PROGRESS_ROOT.glob("*.json"):
            if path.stem not in pinned and now_ts - path.stat().st_mtime > MAX_JOB_AGE:
                path.unlink(missing_ok=True)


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
    """Terminate only a process group whose immutable identity still matches."""
    if not process_matches(state, prefix):
        return False
    try:
        os.killpg(int(state[f"{prefix}pid"]), signal.SIGTERM)
    except OSError:
        return False
    deadline = time.monotonic() + 3
    while process_matches(state, prefix) and time.monotonic() < deadline:
        time.sleep(0.05)
    if process_matches(state, prefix):
        try:
            os.killpg(int(state[f"{prefix}pid"]), signal.SIGKILL)
        except ProcessLookupError:
            pass
    return True


def terminate_job_processes(state: dict) -> None:
    """Terminate the qualification runner first, then its detached controller."""
    terminate_process_group(state, "runner_")
    terminate_process_group(state)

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
    """Close an orphaned/reused/expired worker and stop owned processes."""
    terminate_job_processes(state)
    update = {
        "ok": False, "status": "error", "phase": "worker-lost",
        "progress": 100, "error": reason, "completed_utc": now(),
    }
    if state.get("kind", QUALIFICATION_KIND) == QUALIFICATION_KIND:
        update["qualification_status"] = "error"
    state.update(update)
    persist_job(state)
    progress_path(str(state["job"])).unlink(missing_ok=True)
    log_event("job.stale", reason, job=state["job"])
    return state


def active_job() -> dict | None:
    """Return the newest active qualification job and repair stale records."""
    return active_kind(QUALIFICATION_KIND)


def active_archive_job() -> dict | None:
    """Return the newest active cluster-archive job."""
    return active_kind(ARCHIVE_KIND)


def active_kind(kind: str, repair: bool = True) -> dict | None:
    """Return one active job kind after repairing stale process state."""
    for path in job_rows():
        try:
            row = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if row.get("kind", QUALIFICATION_KIND) != kind:
            continue
        if row.get("status") not in ACTIVE_STATES:
            continue
        reason = stale_reason(row)
        if reason:
            if repair:
                close_stale_job(row, reason)
                continue
            row = dict(row, stale_reason=reason)
            # An orphan is still active until maintenance proves it stopped.
        return row
    return None


def refresh_job(job: str) -> dict:
    """Return one job after repairing stale active process identity."""
    state = read_job(job)
    reason = stale_reason(state)
    return dict(state, stale_reason=reason) if reason else state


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
    """Launch the package-owned detached worker process."""
    command = [sys.executable, __file__, "worker", "--job", job]
    return subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
    )


def register_worker(state: dict, proc: subprocess.Popen) -> dict:
    """Bind one new job to an immutable Linux process identity."""
    identity = worker_identity(proc.pid)
    if not identity["pid_start_ticks"] or not identity["boot_id"]:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except OSError:
            pass
        raise RuntimeError("unable to record detached job worker identity")
    state.update(identity)
    state.update({"status": "running", "phase": "starting", "progress": 2})
    persist_job(state)
    return state


def reset_campaign(confirmation: str) -> dict:
    """Archive the workspace without deleting jobs/evidence; refuse active workers."""
    with job_lock():
        removal_check_unlocked = active_kind(QUALIFICATION_KIND, repair=False) or active_kind(ARCHIVE_KIND, repair=False)
        if removal_check_unlocked:
            raise RuntimeError('Active QA job prevents campaign reset')
        previous = latest()
        campaign = previous.get('campaign_id', '')
        if not campaign or confirmation != 'RESET '+campaign:
            raise ValueError('Type RESET followed by the retained campaign ID')
        archive = STATE_ROOT / 'archived-workspaces' / (campaign+'-'+uuid.uuid4().hex)
        if WORKSPACE.exists():
            with (WORKSPACE / '.runner.lock').open('a+') as handle:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError as exc:
                    raise RuntimeError('Qualification workspace is still in use') from exc
                archive.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                WORKSPACE.rename(archive)
        for path in JOB_ROOT.glob('*.json'):
            state = json.loads(path.read_text())
            if state.get('campaign_id') == campaign:
                state['campaign_reset'] = True
                atomic_write(path, state)
        return {'ok': True, 'campaign_id': campaign, 'archived_workspace': str(archive), 'evidence_retained': True}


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
    """Pessimistic terminal receipt before authorization/probes, never a worker intent."""
    if not JOB_RE.fullmatch(job):raise ValueError("Invalid reservation")
    with job_lock():
        JOB_ROOT.mkdir(parents=True,exist_ok=True,mode=0o700)
        if active_job() or job_path(job).exists():raise RuntimeError("Existing worker/reservation blocks launch")
        state=initial_state(job,campaign,False,False,"")
        state.update(status="error",phase="prewrite-refused",progress=100,prewrite_refused=True,
                     admission_round=admission_round,compatibility=meta,coordinator=coordinator,
                     role="coordinator" if socket.gethostname().split(".")[0]==coordinator else "observer",
                     error="Launch did not reach worker spawn; inspect retained refusal and reset campaign")
        if automation:state["automation"]=automation
        persist_job(state)


def start(campaign: str, advance: bool, browser_confirmed: bool, browser_note: str, *, job_id: str = "", admission_round: str = "", lab_policy: str = "", browser_evidence: str = "", actor: str = "root@pam", prepared_evidence: str = "") -> dict:
    """Start one serialized qualification job and reject duplicate active runs."""
    meta = require_compatible()
    context=automation_authorize(lab_policy,actor) if lab_policy else None
    if browser_evidence and not context:raise ValueError("Browser evidence requires an approved lab policy")
    coordinator = coordinator_node()
    local = socket.gethostname().split(".")[0]
    role = "coordinator" if local == coordinator else "observer"
    if role == "observer" and advance:
        raise ValueError("observer cannot advance the qualification state machine")
    campaign = campaign or uuid.uuid4().hex
    if not CAMPAIGN_RE.fullmatch(campaign):
        raise ValueError("invalid campaign id")
    with job_lock():
        JOB_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
        prune_jobs()
        active = active_job()
        if active:
            raise RuntimeError(f"qualification job already active: {active.get('job')}")
        previous = latest()
        if previous.get("campaign_reset"):
            previous = {}
        if previous.get("campaign_id") and previous["campaign_id"] != campaign:
            raise RuntimeError("A retained campaign owns this workspace; continue it or explicitly archive/reset the workspace first")
        if advance and not previous.get("campaign_id"):
            raise RuntimeError("No retained campaign to continue")
        job = job_id or uuid.uuid4().hex
        if not JOB_RE.fullmatch(job):raise ValueError("Invalid reserved job")
        if job_path(job).exists():
            reserved=read_job(job)
            if reserved.get("prewrite_refused") is not True or reserved.get("campaign_id")!=campaign or reserved.get("admission_round")!=admission_round:
                raise ValueError("Invalid or already retained reserved job")
        state = initial_state(job, campaign, advance, browser_confirmed, browser_note)
        if admission_round:
            state["admission_round"] = admission_round
        state.update({"compatibility": meta, "role": role, "coordinator": coordinator})
        if context:
            import qa_admission
            admitted=qa_admission.retained()
            if admitted.get('campaign')!=campaign or admitted.get('round')!=admission_round or not admitted.get('control'):raise ValueError("Node-side automation admission is missing")
            state['automation_control']=admitted['control']
            state["automation"]={"policy_id":lab_policy,"policy_sha256":context["policy_sha256"],"actor":actor,"browser_evidence":browser_evidence,"prepared_evidence":prepared_evidence,"observed_resources":context["observed_resources"]}
            if browser_evidence:
                from qa_browser_evidence import verify_signed
                state["automation"]["browser_verification"]=verify_signed(browser_evidence,context["policy"],kind="browser",campaign=campaign,round_id=admission_round)
        persist_job(state)
        try:
            state = register_worker(state, launch_worker(job))
        except Exception as exc:
            close_stale_job(state, f"unable to launch qualification worker: {exc}")
            raise
    log_event(
        "job.start",
        "Qualification job started",
        job=job,
        advance=bool(advance),
        browser_confirmed=bool(browser_confirmed),
        pid=state["pid"],
        automation_actor=actor if context else "root@pam",
        lab_policy=lab_policy,
        campaign_id=campaign,
    )
    return state


def support_bundle(node: str) -> dict:
    """Create one normal Suite node support bundle after a qualification pass."""
    rc, data, err = run_json([str(SUPPORT), "bundle", "--node", node], timeout=180)
    if rc == 0 and data.get("ok"):
        return data
    message = data.get("error") or err or f"support bundle exit {rc}"
    return {"ok": False, "error": message}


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
    """Copy bounded runner progress into the server-owned job state."""
    path = progress_path(str(state["job"]))
    try:
        row = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return
    try:
        progress = max(2, min(95, int(row.get("progress") or 0)))
    except (TypeError, ValueError):
        return
    phase = str(row.get("phase") or "qualification")[:64]
    detail = str(row.get("detail") or "")[:256]
    state.update({"phase": phase, "progress": progress, "progress_detail": detail})
    persist_job(state)


def bind_runner(state: dict, proc: subprocess.Popen) -> None:
    """Record immutable identity for the nested final qualification runner."""
    identity = worker_identity(proc.pid)
    state["runner_pid"] = identity["pid"]
    state["runner_pid_start_ticks"] = identity["pid_start_ticks"]
    state["runner_boot_id"] = identity["boot_id"]
    persist_job(state)


def runner_result(proc: subprocess.Popen, out, err, report_after: float = 0) -> tuple[int, dict, str]:
    """Return bounded JSON/stdout result after the runner exits."""
    proc.wait()
    out.seek(0); err.seek(0)
    stderr = err.read()[-8192:]
    try:
        report_path = WORKSPACE / "final-qualification-report.json"
        if report_path.stat().st_mtime < report_after:
            raise OSError("qualification report belongs to an earlier invocation")
        report = json.loads(report_path.read_text())
    except (OSError, json.JSONDecodeError):
        out.seek(0)
        try:
            report = json.loads(out.read())
        except json.JSONDecodeError:
            report = {"ok": False, "error": "qualification report is missing or invalid"}
    rc = int(proc.returncode or 0)
    if not isinstance(report, dict):
        report = {"ok": False, "error": "qualification report is not an object"}
        rc = 1
    if rc == 0 and (report.get("complete") is not True or report.get("live_pass") is not True):
        rc = 1
        stderr += "\nRunner exited successfully without a fresh completed live-PASS report"
    return rc, report, stderr.strip()


def run_runner(state: dict) -> tuple[int, dict, str]:
    """Run the final qualifier while mirroring progress with a hard timeout."""
    progress_path(str(state["job"])).unlink(missing_ok=True)
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as out, \
            tempfile.TemporaryFile(mode="w+", encoding="utf-8") as err:
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        report_after = time.time()
        proc = subprocess.Popen(
            runner_command(state), stdout=out, stderr=err, text=True, env=env,
            start_new_session=True, close_fds=True,
        )
        runner_identity = {"runner_" + key: value for key, value in worker_identity(proc.pid).items()}
        deadline = time.monotonic() + MAX_JOB_RUNTIME - 60
        try:
            bind_runner(state, proc)
            while proc.poll() is None and time.monotonic() < deadline:
                sync_runner_progress(state)
                if state.get("status") in TERMINAL_STATES:
                    return 1, {}, "qualification job was cancelled or closed"
                time.sleep(0.75)
            if proc.poll() is None:
                return 1, {}, "qualification runner exceeded the job runtime limit"
            sync_runner_progress(state)
            return runner_result(proc, out, err, report_after)
        finally:
            if proc.poll() is None:
                terminate_process_group(runner_identity, "runner_")
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    if process_matches(runner_identity, "runner_"):
                        os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait(timeout=5)



def worker(job: str) -> dict:
    """Run qualification, collect support evidence, and persist terminal state."""
    with job_lock():
        state = read_job(job)
        if int(state.get("pid") or 0) != os.getpid() or not process_matches(state):
            raise RuntimeError("qualification worker identity does not match job state")
        state.update({
            "status": "running", "phase": "qualification", "progress": 4,
            "started_utc": now(),
        })
        persist_job(state)
    if state.get("role") == "observer":
        state.update({"qualification_status": "delegated", "qualification_state": "delegated",
                      "qualification_exit": None, "qualification": {}, "next": None})
        return finish_job(state, 0, support_bundle(socket.gethostname().split(".")[0]))
    try:
        rc, report, err = run_runner(state)
    except Exception as exc:  # noqa: BLE001 - job boundary must retain failure.
        rc, report, err = 1, {}, str(exc)
    qstatus = "pass" if rc == 0 else ("pending" if rc == 2 else "error")
    state.update({
        "qualification_exit": rc, "qualification": report,
        "qualification_status": qstatus, "qualification_stderr": err[-8192:],
        "phase": "support-bundle", "progress": 97,
    })
    persist_job(state)
    bundle = support_bundle(socket.gethostname().split(".")[0]) if rc == 0 else {"ok": True, "skipped": "full support archive is collected only after PASS"}
    return finish_job(state, rc, bundle)

def finish_job(state: dict, rc: int, bundle: dict) -> dict:
    """Persist one terminal job record."""
    qstatus = "delegated" if state.get("role") == "observer" else ("pass" if rc == 0 else ("pending" if rc == 2 else "error"))
    state.update({
        "ok": rc in (0, 2) and bool(bundle.get("ok")),
        "status": "done" if rc in (0, 2) else "error",
        "phase": "complete",
        "progress": 100,
        "qualification_status": qstatus,
        "next": state.get("qualification", {}).get("next"),
        "support_bundle": bundle,
        "completed_utc": now(),
    })
    persist_job(state)
    progress_path(str(state["job"])).unlink(missing_ok=True)
    log_event(
        "job.complete",
        "Qualification job reached terminal state",
        job=state["job"],
        qualification_status=qstatus,
        exit_code=rc,
        bundle=bundle.get("file") or "",
    )
    return state


def cancel(job: str) -> dict:
    """Cancel one active detached job without risking an unrelated reused PID."""
    with job_lock():
        state = read_job(job)
        if state.get("status") not in ACTIVE_STATES:
            return state
        terminate_job_processes(state)
        state.update({
            "ok": True,
            "status": "cancelled",
            "phase": "cancelled",
            "progress": 100,
            "completed_utc": now(),
        })
        persist_job(state)
        progress_path(job).unlink(missing_ok=True)
    log_event("job.cancel", "Qualification job cancelled", job=job)
    return state


def latest() -> dict:
    """Return the newest retained qualification job state."""
    for path in job_rows():
        try:
            row = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if row.get("kind", QUALIFICATION_KIND) == QUALIFICATION_KIND:
            return row
    return {"ok": False, "error": "no qualification job has been run"}


def sha256(path: Path) -> str:
    """Return a file SHA-256, or an empty string when unavailable."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def payload_files(root: Path) -> list[Path]:
    """Return immutable qualification files while excluding runtime bytecode."""
    rows = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(root)
        if "__pycache__" in relative.parts or path.suffix in {".pyc", ".pyo"}:
            continue
        rows.append(path)
    return sorted(rows)


def tree_sha256(root: Path) -> str:
    """Hash immutable qualification payload names and bytes deterministically."""
    if not root.is_dir():
        return ""
    digest = hashlib.sha256()
    try:
        for path in payload_files(root):
            digest.update(path.relative_to(root).as_posix().encode())
            digest.update(b"\0")
            with path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(chunk)
    except OSError:
        return ""
    return digest.hexdigest()


def package_version(package: str) -> str:
    """Return one installed Debian package version."""
    try:
        result = subprocess.run(
            ["dpkg-query", "-W", "-f=${Version}", package],
            text=True,
            capture_output=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def pve_major() -> int:
    """Return the local Proxmox major version, or zero when undetectable."""
    try:
        result = subprocess.run(
            ["pveversion"], text=True, capture_output=True, check=False, timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 0
    match = re.search(r"pve-manager/([0-9]+)", result.stdout)
    return int(match.group(1)) if result.returncode == 0 and match else 0


def local_manifest() -> tuple[str, Path, dict]:
    """Load the exact embedded flavor manifest for this Proxmox host."""
    major = pve_major()
    flavor = "pve9" if major == 9 else ""
    if not flavor:
        raise RuntimeError("unable to determine supported Proxmox major")
    path = MANIFEST_ROOT / f"{flavor}.json"
    data = json.loads(path.read_text())
    return flavor, path, data


def required_core_version(manifest: dict) -> str:
    """Return the Core Debian version embedded in one flavor manifest."""
    filename = str(manifest.get("core_package") or "")
    parts = filename.split("_", 2)
    return parts[1] if len(parts) == 3 else ""


def version_ge(installed: str, required: str) -> bool:
    """Compare Debian versions using dpkg semantics."""
    if not installed or not required:
        return False
    try:
        result = subprocess.run(
            ["dpkg", "--compare-versions", installed, "ge", required],
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def compatibility() -> dict:
    """Return qualification package/runtime provenance and compatibility state."""
    try:
        flavor, manifest_path, manifest = local_manifest()
    except (OSError, RuntimeError, json.JSONDecodeError) as exc:
        return {"ok": False, "errors": [str(exc)]}
    core = package_version(CORE_PACKAGE)
    required = required_core_version(manifest)
    package = package_version(QA_PACKAGE)
    runner = QUALIFICATION_ROOT / "tools/pve_toolkit_suite_final_qualification.py"
    suite = str(manifest.get("suite_version") or "")
    manifest_hash = sha256(manifest_path)
    runner_hash = sha256(runner)
    payload_hash = tree_sha256(QUALIFICATION_ROOT)
    errors = ["QA migration incomplete: native SAN and PVE 9 contracts not qualified"]
    if not core or not required or not (version_ge(core, required) and version_ge(required, core)):
        errors.append(f"This QA payload requires exactly {CORE_PACKAGE} {required}; installed: {core or 'none'}. Install the QA archive matching the current Suite on every node.")
    if not package:
        errors.append(f"{QA_PACKAGE} package metadata is unavailable")
    if not suite or not required:
        errors.append("embedded flavor manifest is incomplete")
    if not runner_hash or not payload_hash or not manifest_hash:
        errors.append("embedded qualification payload integrity could not be measured")
    return {
        "ok": not errors,
        "suite_version": suite,
        "flavor": flavor,
        "package_version": package,
        "core_version": core,
        "required_core_version": required,
        "manifest_sha256": manifest_hash,
        "runner_sha256": runner_hash,
        "qualification_payload_sha256": payload_hash,
        "errors": errors,
    }


def require_compatible() -> dict:
    """Return local provenance or reject a qualification mutation."""
    meta = compatibility()
    if not meta.get("ok"):
        errors = meta.get("errors") or [meta.get("error") or "incompatible QA runtime"]
        raise RuntimeError("; ".join(str(item) for item in errors))
    return meta


def pvesh_json(path: str, params: list[str] | None = None) -> object:
    """Read one PVE API path as JSON through the local authenticated CLI."""
    command = ["pvesh", "get", path, "--output-format", "json"]
    command.extend(params or [])
    rc, data, err = run_json(command, timeout=20)
    if rc != 0:
        raise RuntimeError(err or f"pvesh failed for {path}")
    return data


def cluster_node_state() -> dict:
    """Return configured and online cluster nodes from one PVE snapshot."""
    data = pvesh_json("/cluster/resources", ["--type", "node"])
    if not isinstance(data, list):
        raise RuntimeError("cluster node inventory returned invalid JSON")
    configured = sorted({
        str(row.get("node") or "") for row in data if isinstance(row, dict)
    })
    online = sorted({
        str(row.get("node") or "") for row in data if isinstance(row, dict)
        and str(row.get("status") or "") == "online"
    })
    if not configured or any(not NODE_RE.fullmatch(node) for node in configured):
        raise RuntimeError("cluster node inventory is empty or invalid")
    return {"configured": configured, "online": online}


def online_cluster_nodes() -> list[str]:
    """Return the exact online-node set used for cluster evidence closure."""
    nodes = cluster_node_state()["online"]
    if not nodes:
        raise RuntimeError("cluster online-node inventory is empty")
    return nodes


def archive_readiness() -> dict:
    """Return whether a consolidated archive is safe to build now."""
    state = cluster_node_state()
    missing = sorted(set(state["configured"]) - set(state["online"]))
    return {
        "ready": not missing,
        "configured_nodes": state["configured"],
        "online_nodes": state["online"],
        "missing_nodes": missing,
        "reason": "" if not missing else "cluster archive deferred until all cluster nodes are online",
    }


def require_quorum(nodes: list[str]) -> None:
    """Fail closed when a multi-node cluster is not quorate."""
    if len(nodes) == 1:
        return
    data = pvesh_json("/cluster/status")
    rows = data if isinstance(data, list) else []
    cluster = next((row for row in rows if isinstance(row, dict) and row.get("type") == "cluster"), {})
    if int(cluster.get("quorate") or 0) != 1:
        raise RuntimeError("cluster is not quorate; refusing qualification archive")


def node_api(node: str, endpoint: str, params: list[str] | None = None) -> dict:
    """Read one QA endpoint from a node without trusting browser-supplied evidence."""
    data = pvesh_json(f"/nodes/{node}/scan/{endpoint}", params)
    if not isinstance(data, dict):
        raise RuntimeError(f"{node}: QA endpoint returned invalid JSON")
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
    """Persist coordinator-side server-verified qualification provenance."""
    summary = {
        "schema": 2, "kind": "pve-toolkit-pve-qa-cluster-summary",
        "created_utc": now(), "coordinator": socket.gethostname().split(".")[0],
        "campaign_id": members[0]["campaign_id"],
        "members_sha256": members_sha256(members),
        "compatibility": meta, "members": members,
    }
    path = STATE_ROOT / "cluster-qualification-last.json"
    atomic_write(path, summary)
    return path


def build_cluster_archive(members_json: str) -> dict:
    """Verify cluster evidence server-side, then consolidate support archives."""
    readiness = archive_readiness()
    if not readiness["ready"]:
        return {"ok": True, "deferred": True, **readiness}
    meta = require_compatible()
    try:
        requested = json.loads(members_json)
    except json.JSONDecodeError as exc:
        raise ValueError("invalid QA cluster member JSON") from exc
    members = verify_cluster_members(requested, meta)
    summary_path = write_cluster_summary(members, meta)
    coordinator = socket.gethostname().split(".")[0]
    fresh = support_bundle(coordinator)
    fresh_file = str(fresh.get("file") or "")
    if not fresh.get("ok") or not BUNDLE_RE.fullmatch(fresh_file):
        raise RuntimeError("unable to create coordinator support bundle with QA summary")
    support_members = []
    for row in members:
        filename = str(row["file"])
        if row["node"] == coordinator and fresh.get("ok"):
            filename = fresh_file
        support_members.append({"node": row["node"], "file": filename})
    command = [
        str(SUPPORT), "cluster-bundle", "--members-json",
        json.dumps(support_members, separators=(",", ":")),
    ]
    readiness = archive_readiness()
    if not readiness["ready"]:
        return {"ok": True, "deferred": True, **readiness}
    rc, data, err = run_json(command, timeout=360)
    if rc == 0 and data.get("ok"):
        data.update({
            "qa_summary": str(summary_path),
            "campaign_id": members[0]["campaign_id"],
            "members_sha256": members_sha256(members),
        })
        return data
    message = data.get("error") or err or f"cluster bundle exit {rc}"
    if "all cluster nodes must be online" in message:
        current = archive_readiness()
        return {"ok": True, "deferred": True, **current}
    return {"ok": False, "error": message}

def launch_archive_worker(job: str) -> subprocess.Popen:
    """Launch one detached cluster-archive worker."""
    command = [sys.executable, __file__, "cluster-archive-worker", "--job", job]
    return subprocess.Popen(
        command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True,
    )


def start_cluster_archive(members_json: str, request_id: str = "", actor: str = "root@pam") -> dict:
    """Queue cluster consolidation, or defer it while a node is offline."""
    if request_id and not JOB_RE.fullmatch(request_id):raise ValueError("Invalid archive request ID")
    meta=require_compatible()
    coordinator = coordinator_node()
    if socket.gethostname().split(".")[0] != coordinator:
        raise RuntimeError(f"cluster archive must be started on coordinator {coordinator}")
    readiness = archive_readiness()
    if not readiness["ready"]:
        log_event("archive.defer", readiness["reason"], missing=readiness["missing_nodes"])
        return {"ok": True, "status": "deferred", "deferred": True, **readiness}
    requested = json.loads(members_json)
    if not isinstance(requested, list) or not requested:
        raise ValueError("QA cluster members must be a non-empty list")
    with job_lock():
        JOB_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
        prune_jobs()
        fingerprint=hashlib.sha256(json.dumps(requested,sort_keys=True,separators=(",",":")).encode()).hexdigest()
        receipt=STATE_ROOT/"archive-requests"/(request_id+".json") if request_id else None
        if receipt:
            if not JOB_RE.fullmatch(request_id):raise ValueError("Invalid archive request ID")
            if receipt.exists():
                previous=automation_tools().secure_json(receipt)
                if previous.get("members_sha256")!=fingerprint:raise ValueError("Archive request scope changed")
                result=read_job(previous["job"])
                if result.get("kind")!=ARCHIVE_KIND or result.get("request_id")!=request_id:raise ValueError("Archive request outcome unknown; never replay")
                return result
        active = active_archive_job()
        if active:
            raise RuntimeError(f"cluster archive job already active: {active.get('job')}")
        job = uuid.uuid4().hex
        state = {
            "ok": True, "kind": ARCHIVE_KIND, "job": job, "status": "queued",
            "phase": "queued", "progress": 0, "created_utc": now(),
            "members_json": members_json,
            "request_id":request_id,"request_members_sha256":fingerprint,"compatibility":meta,"actor":actor,
        }
        if receipt:atomic_write(receipt,{"request_id":request_id,"job":job,"members_sha256":fingerprint,"phase":"RESERVED"})
        persist_job(state)
        state = register_worker(state, launch_archive_worker(job))
    log_event("archive.start", "Cluster archive job started", job=job)
    return state


def archive_request_status(request_id):
    if not JOB_RE.fullmatch(request_id):raise ValueError("Invalid archive request ID")
    receipt=automation_tools().secure_json(STATE_ROOT/"archive-requests"/(request_id+".json"))
    job=read_job(receipt["job"])
    if receipt.get("request_id")!=request_id or job.get("request_id")!=request_id or job.get("kind")!=ARCHIVE_KIND:raise ValueError("Unknown retained archive outcome")
    return {"ok":True,"request_id":request_id,"job":job}


def archive_worker(job: str) -> dict:
    """Run server-verified cluster consolidation outside the HTTP request."""
    with job_lock():
        state = read_job(job)
        if state.get("kind") != ARCHIVE_KIND or int(state.get("pid") or 0) != os.getpid() or not process_matches(state):
            raise RuntimeError("cluster archive worker identity does not match job state")
        state.update({"status": "running", "phase": "consolidating", "progress": 10})
        persist_job(state)
    try:
        result = build_cluster_archive(str(state.get("members_json") or ""))
        if not result.get("ok"):
            raise RuntimeError(str(result.get("error") or "cluster archive failed"))
        state.update(result)
        if result.get("deferred"):
            state.update({"ok": True, "status": "deferred", "phase": "waiting-cluster-online", "progress": 100})
        else:
            state.update({"ok": True, "status": "done", "phase": "complete", "progress": 100})
    except Exception as exc:  # noqa: BLE001 - detached job must become terminal.
        state.update({"ok": False, "status": "error", "phase": "failed", "progress": 100, "error": str(exc)})
    state.pop("members_json", None)
    state["completed_utc"] = now()
    persist_job(state)
    log_event("archive.complete", "Cluster archive job reached terminal state", job=job, status=state["status"])
    return state


def maintenance() -> dict:
    """Close stale jobs under the lock; called by the timer or an explicit command."""
    with job_lock():
        active_kind(QUALIFICATION_KIND)
        active_kind(ARCHIVE_KIND)
        prune_jobs()
    return {"ok": True}


def removal_check() -> dict:
    """Fail closed on active jobs, orphan runners or a locked workspace."""
    import qa_admission
    qa_admission.removal_guard(sys.modules[__name__])
    maintenance()
    with job_lock():
        if active_kind(QUALIFICATION_KIND, False) or active_kind(ARCHIVE_KIND, False):
            raise RuntimeError("QA jobs are active; cancel and wait before upgrade/removal")
        if WORKSPACE.exists():
            with (WORKSPACE / ".runner.lock").open("a+") as handle:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError as exc:
                    raise RuntimeError("Qualification workspace is still in use") from exc
    return {"ok": True}


def coordinator_node() -> str:
    """Keep campaign ownership on the deterministic coordinator; never auto-fail over."""
    return cluster_node_state()["configured"][0]


def status() -> dict:
    """Return bounded module availability, compatibility, and latest job state."""
    current = active_kind(QUALIFICATION_KIND, repair=False)
    archive_current = active_kind(ARCHIVE_KIND, repair=False)
    newest = latest()
    meta = compatibility()
    import qa_admission
    admission = qa_admission.retained()
    return {
        "admission": admission,
        "ok": True,
        "installed": True,
        "package": QA_PACKAGE,
        "version": meta.get("package_version") or "unknown",
        "compatibility": meta,
        "active": current,
        "archive_active": archive_current,
        "latest": newest,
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
        require_compatible(),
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
    sub.add_parser("removal-check", help="Refuse removal while the workspace is in use")
    reset = sub.add_parser('reset-campaign', help='Archive an inactive campaign and retain its evidence')
    reset.add_argument('--confirmation', required=True)
    return root


def inspect_prerequisites():
    """Прочитать требования QA без запуска заданий и записи bytecode."""
    sys.dont_write_bytecode = True
    import qa_readiness

    try:
        _flavor, _path, manifest = local_manifest()
    except (OSError, RuntimeError, ValueError):
        manifest = {}
    return qa_readiness.inspect_local(compatibility(), manifest)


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
