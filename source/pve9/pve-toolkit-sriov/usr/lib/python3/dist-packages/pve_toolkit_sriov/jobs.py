"""Small serialized job runner for privileged dashboard mutations."""

import json
import math
import os
import re
import stat
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, replace
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from contextlib import contextmanager
from contextvars import ContextVar

from loguru import logger

from .audit import write_event
from .system import atomic_write
from . import state_init, writer_lock

JOB_DIR = Path("/var/lib/pve-toolkit-sriov/jobs")
MAX_JOB_BYTES = 1024 * 1024
MAX_SCAN_BYTES = 16 * 1024 * 1024
MAX_JOB_ENTRIES = 200
SCAN_SECONDS = 2
_ROOT_INTENT = ContextVar("sriov_root_intent", default=None)
JOB_ID = re.compile(r"[0-9a-f]{32}")
JOB_STATES = {"queued", "running", "success", "failed", "interrupted"}
JOB_KINDS = {"adapter-apply", "boot-config-apply", "vm-vf-apply",
             "firmware-tool-install", "firmware-online-update",
             "preflight-packages", "preflight-repair", "backup-restore",
             "restore-all", "support-bundle"}


class JobObservationError(RuntimeError):
    """A retained job observation cannot be trusted."""


class JobPublicationError(JobObservationError):
    """A job transition was not confirmed; execution must stop."""


@contextmanager
def _job_directory(path: Path):
    """Open an existing root-owned directory without following its final link."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        yield None
        return
    except OSError as exc:
        raise JobObservationError("Job directory unavailable") from exc
    try:
        info = os.fstat(fd)
        if info.st_uid != os.geteuid() or info.st_mode & 0o022:
            raise JobObservationError("Unsafe job directory")
        yield fd
    finally:
        os.close(fd)


def _unique_fields(items: list[tuple]) -> dict:
    """Reject ambiguous JSON keys."""
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("Duplicate job field")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    """Reject non-finite JSON constants."""
    raise ValueError("Invalid job number")


def _finite_float(value: str) -> float:
    """Reject overflow to non-finite numbers in nested JSON values."""
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Invalid job number")
    return number


def _decode_job(raw: bytes, job_id: str) -> "Job":
    """Validate retained identity and the fields used by admission."""
    data = json.loads(raw, object_pairs_hook=_unique_fields,
                      parse_constant=_reject_constant, parse_float=_finite_float)
    job = Job(**data)
    if (job.id != job_id or job.state not in JOB_STATES
            or job.kind not in JOB_KINDS):
        raise ValueError("Invalid job identity or state")
    if not all(isinstance(v, str) and 0 < len(v) <= 256 for v in
               (job.actor, job.kind, job.created_at, job.updated_at)):
        raise ValueError("Invalid job metadata")
    if job.context is not None and not isinstance(job.context, dict):
        raise ValueError("Invalid job context")
    if job.result is not None and not isinstance(job.result, dict):
        raise ValueError("Invalid job result")
    if job.error is not None and not isinstance(job.error, str):
        raise ValueError("Invalid job error")
    return job


def _read_job(fd: int, job_id: str, budget: int) -> tuple["Job", int]:
    """Read one private regular file within the remaining scan budget."""
    if not isinstance(job_id, str) or not JOB_ID.fullmatch(job_id):
        raise JobObservationError("Invalid job identifier")
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        record_fd = os.open(job_id + ".json", flags, dir_fd=fd)
        try:
            info = os.fstat(record_fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or info.st_uid != os.geteuid() or info.st_mode & 0o077):
                raise ValueError("Unsafe job record")
            limit = min(MAX_JOB_BYTES, budget - 1)
            if limit < 0 or info.st_size > limit:
                raise ValueError("Job read budget exceeded")
            with os.fdopen(record_fd, "rb", closefd=False) as stream:
                raw = stream.read(limit + 1)
            if len(raw) > limit:
                raise ValueError("Job read budget exceeded")
        finally:
            os.close(record_fd)
        return _decode_job(raw, job_id), len(raw)
    except FileNotFoundError:
        raise
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        raise JobObservationError("Invalid or unavailable job record") from exc


def _scan_jobs(fd: int) -> list["Job"]:
    """Read a bounded complete directory snapshot or reject it."""
    deadline = time.monotonic() + SCAN_SECONDS
    budget = MAX_SCAN_BYTES
    jobs = []
    with os.scandir(fd) as entries:
        for index, entry in enumerate(entries):
            if index >= MAX_JOB_ENTRIES or time.monotonic() >= deadline:
                raise JobObservationError("Job scan limit exceeded")
            if not entry.name.endswith(".json"):
                raise JobObservationError("Unrecognized job directory entry")
            job, count = _read_job(fd, entry.name[:-5], budget)
            jobs.append(job)
            budget -= count
            if time.monotonic() >= deadline:
                raise JobObservationError("Job scan deadline exceeded")
    return jobs



def _begin_intent(marker: Path, content: bytes = b"") -> None:
    """Publish a private exclusive intent before any protected operation."""
    with _job_directory(marker.parent) as parent:
        if parent is None:
            raise JobObservationError("Job parent directory unavailable")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        fd = os.open(marker.name, flags, 0o600, dir_fd=parent)
        try:
            if content and os.write(fd, content) != len(content):
                raise OSError("Incomplete intent write")
            os.fsync(fd)
        finally:
            os.close(fd)
        os.fsync(parent)


def _finish_intent(marker: Path) -> None:
    """Remove a confirmed operation's intent under its cooperating lock."""
    with _job_directory(marker.parent) as parent:
        if parent is None:
            raise JobObservationError("Job parent directory unavailable")
        os.unlink(marker.name, dir_fd=parent)
        os.fsync(parent)


def _intent_identity(marker: Path, expected: bytes) -> tuple:
    """Observe the same private marker and its exact bounded content."""
    with _job_directory(marker.parent) as parent:
        if parent is None:
            raise JobPublicationError("Root-local intent directory unavailable")
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        fd = os.open(marker.name, flags, dir_fd=parent)
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                    or info.st_nlink != 1 or info.st_mode & 0o077
                    or info.st_size != len(expected)
                    or os.read(fd, len(expected) + 1) != expected):
                raise JobPublicationError("Root-local intent identity unconfirmed")
            identity = (info.st_dev, info.st_ino, info.st_ctime_ns, info.st_mtime_ns)
            current = os.stat(marker.name, dir_fd=parent, follow_symlinks=False)
            if identity != (current.st_dev, current.st_ino, current.st_ctime_ns, current.st_mtime_ns):
                raise JobPublicationError("Root-local intent changed")
            return identity
        finally:
            os.close(fd)


def require_root_restore_scope() -> None:
    """Only the admitted boot/CLI restore callback may restore all PFs."""
    scope = _ROOT_INTENT.get()
    if scope is None or scope[0] != "restore-all":
        raise RuntimeError("Root-local restore requires an active admitted intent")
    scope[1]()


def _intent_guards(marker: Path, content: bytes) -> tuple:
    """Return a check of the intent, a guard for writes and the write log."""
    identity = _intent_identity(marker, content)
    writes = []

    def check():
        writer_lock.require_default_lock_held()
        if _intent_identity(marker, content) != identity:
            raise JobPublicationError("Root-local intent changed; preserve evidence")

    def guard():
        check()
        writes.append(True)

    return check, guard, writes


def _run_admitted(action: str, function: Callable, guards: tuple) -> dict:
    """Run the operation; drop its intent when it failed before any write."""
    check, guard, writes = guards
    with writer_lock.execution_scope(guard):
        check()
        try:
            result = function()
        except Exception:
            # Every cooperating write calls the guard first.
            if action == "adapter-apply" and not writes:
                check()
                _finish_intent(writer_lock.PUBLICATION_MARKER)
            raise
        check()
    return result


def execute_root_local_intent(action: str, function: Callable[[], dict]) -> dict:
    """Run one admitted operation and keep its intent while in doubt.

    The intent is removed after success, and after a failure that is known
    to have left nothing half done. Otherwise it stays for a review.
    """
    if action not in {"adapter-apply", "restore-all"}:
        raise ValueError("Unsupported root-local operation")
    writer_lock.require_default_lock_held()
    require_root_local_admission()
    marker = writer_lock.PUBLICATION_MARKER
    content = f"root-local:{action}\n".encode("ascii")
    _begin_intent(marker, content)
    guards = _intent_guards(marker, content)
    token = _ROOT_INTENT.set((action, guards[0]))
    try:
        result = _run_admitted(action, function, guards)
    finally:
        _ROOT_INTENT.reset(token)
    if not isinstance(result, dict) or type(result.get("ok")) is not bool:
        raise JobPublicationError("Root-local outcome unconfirmed; intent retained")
    if result["ok"] or result.get("outcome_uncertain") is False:
        _finish_intent(marker)
    return result


def require_root_local_admission() -> None:
    """Check retained jobs under the caller's default node writer lock."""
    writer_lock.require_default_lock_held()
    writer_lock.require_clear_publication(writer_lock.PUBLICATION_MARKER)
    require_no_unresolved_work()


def require_no_unresolved_work() -> None:
    """Refuse while jobs, restores or recovery notes are unresolved."""
    from .backups import BACKUP_DIR, transaction_completion_observation
    from .reboot_state import RECOVERY_MARKER

    # The state folder must match its install marker; see state_init.
    state_init.require_initialized(JOB_DIR.parent)
    with _job_directory(JOB_DIR) as fd:
        retained = [] if fd is None else _scan_jobs(fd)
    if any(job.state in {"queued", "running", "interrupted"}
           for job in retained):
        raise JobObservationError("Unresolved SR-IOV jobs require review")
    if transaction_completion_observation()["state"] != "clear":
        raise JobObservationError("Restore transaction completion unconfirmed")
    for marker in (RECOVERY_MARKER, BACKUP_DIR / "restore-intent.json"):
        try:
            marker.lstat()
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise JobObservationError("Recovery evidence unavailable") from exc
        raise JobObservationError("Recovery evidence requires review")


@dataclass
class Job:
    """Persistent status for one background operation."""

    id: str
    kind: str
    actor: str
    state: str
    created_at: str
    updated_at: str
    result: dict | None = None
    error: str | None = None
    duration_ms: int | None = None
    context: dict | None = None


class JobManager:
    """Execute one privileged mutation at a time and persist status."""

    def __init__(self, directory: Path = JOB_DIR) -> None:
        self.directory = Path(directory)
        self.marker = self.directory.parent / "job-publication.pending"
        self.writer_path = (writer_lock.LOCK_PATH if self.directory == JOB_DIR
                            else self.directory.parent / "job-writer.lock")
        self.executor = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix="sriov-job",
        )
        self.lock = threading.Lock()
        self.jobs: dict[str, Job] = {}
        self.publication_failed = False
        self.uncertain_jobs: set[str] = set()

    def reconcile(self) -> None:
        """Observe unresolved retained jobs without rewriting their evidence.

        A publication marker is not remembered here. At boot it may belong
        to the restore that is still running. Each change checks it again.
        """
        with self.lock:
            if any(job.state in {"queued", "running", "interrupted"}
                   for job in self._disk_jobs()):
                self.publication_failed = True
                logger.warning("SR-IOV retained jobs require independent review")

    def _require_publication(self) -> None:
        """Refuse work after any unconfirmed publication or startup hold."""
        if self.publication_failed or self._marker_present():
            raise JobPublicationError("Job publication held; review retained state")

    def _marker_present(self) -> bool:
        """Conservatively reject any marker, including inaccessible entries."""
        try:
            writer_lock.require_clear_publication(self.marker)
            return False
        except RuntimeError:
            return True

    def _begin_publication(self) -> None:
        """Persist an exclusive intent before replacing any job record."""
        _begin_intent(self.marker)

    def _finish_publication(self) -> None:
        """Clear intent only after the state file and directory are synced."""
        _finish_intent(self.marker)

    def _publish(self, job: Job) -> None:
        """Latch failures and install a live snapshot only after durable save."""
        self._require_publication()
        try:
            self._begin_publication()
            self._save(job)
            self._finish_publication()
        except Exception as exc:
            self.publication_failed = True
            self.uncertain_jobs.add(job.id)
            raise JobPublicationError("Job publication unconfirmed") from exc
        self.jobs[job.id] = job

    def submit(
        self, kind: str, actor: str, function: Callable[[], dict],
        context: dict | None = None,
    ) -> Job:
        """Create a queued job and return immediately."""
        if kind == "support-bundle":
            raise ValueError("Legacy SR-IOV support archives are retired")
        if kind not in JOB_KINDS:
            raise ValueError("Unsupported SR-IOV job kind")
        from .backups import transaction_completion_observation
        job = self._new_job(kind, actor, context)
        with writer_lock.mutation_lock(self.writer_path), self.lock:
            self._require_publication()
            if self.directory == JOB_DIR:
                state_init.require_initialized(JOB_DIR.parent)
            if transaction_completion_observation()["state"] != "clear":
                raise JobObservationError("Restore transaction completion unconfirmed")
            retained = self._disk_jobs()
            if len(self.jobs) >= MAX_JOB_ENTRIES or len(retained) >= MAX_JOB_ENTRIES:
                raise JobObservationError("Job capacity reached; retained state requires review")
            if any(item.state in {"queued", "running", "interrupted"}
                   and item.id not in self.jobs for item in retained):
                self.publication_failed = True
                self._require_publication()
            if any(item.state in {"queued", "running", "interrupted"}
                   for item in retained + list(self.jobs.values())):
                raise JobObservationError("Unresolved jobs block new submission")
            if any(item.id == job.id for item in retained):
                raise JobObservationError("Job identifier collision")
            self._publish(job)
        logger.bind(
            job_id=job.id, kind=kind, actor=actor
        ).info("SR-IOV job queued")
        write_event(
            "INFO", "mutation.queued", "SR-IOV job queued",
            job_id=job.id, operation=kind, actor=actor, status="queued",
            context=job.context or {},
        )
        try:
            self.executor.submit(self._run, job.id, function)
        except Exception as exc:
            with self.lock:
                self.publication_failed = True
            raise JobPublicationError("Job scheduling unconfirmed") from exc
        return deepcopy(job)

    def get(self, job_id: str) -> Job | None:
        """Return the persisted snapshot, never a mutable live object."""
        if not isinstance(job_id, str) or not JOB_ID.fullmatch(job_id):
            return None
        with self.lock, _job_directory(self.directory) as fd:
            if self._marker_present() or job_id in self.uncertain_jobs:
                raise JobPublicationError("Job publication unconfirmed")
            if fd is None:
                return None
            try:
                job = _read_job(fd, job_id, MAX_JOB_BYTES + 1)[0]
                if self._marker_present():
                    raise JobPublicationError("Job publication unconfirmed")
                return job
            except FileNotFoundError:
                return None

    def list_recent(self, actor: str, limit: int = 50) -> list[Job]:
        """Return newest retained jobs belonging to the exact principal."""
        with self.lock:
            if self._marker_present():
                return []
            jobs = self._disk_jobs()
            if self._marker_present():
                return []
            owned = [job for job in jobs if job.actor == actor
                     and job.kind != "support-bundle"
                     and job.id not in self.uncertain_jobs]
        return sorted(owned, key=lambda item: item.created_at,
                      reverse=True)[:min(50, max(0, limit))]

    def admission_observation(self) -> dict:
        """Return a conservative read-only snapshot, never release authority."""
        result = {"schema": 1, "state": "unknown", "reasons": [],
                  "unresolved_jobs": None, "release_allowed": False,
                  "changes_allowed": False}
        if not self.lock.acquire(blocking=False):
            result["reasons"] = ["worker-state-busy"]
            return result
        try:
            return self._observe_admission(result)
        except (JobObservationError, OSError):
            result["reasons"].append("job-state-unavailable")
            return result
        finally:
            self.lock.release()

    def _observe_admission(self, result: dict) -> dict:
        """Inspect all retained records while holding the local snapshot lock."""
        from .backups import transaction_completion_observation
        from .reboot_state import marker_presence
        reasons = result["reasons"]
        if transaction_completion_observation()["state"] != "clear":
            reasons.append("restore-transaction-completion-unconfirmed")
        if self.publication_failed:
            reasons.append("publication-unconfirmed")
        if marker_presence(self.marker) != "absent":
            reasons.append("publication-intent-retained-or-unavailable")
        with _job_directory(self.directory.parent) as parent:
            if parent is None:
                raise JobObservationError("Job parent unavailable")
        retained = self._disk_jobs()
        if len(self.jobs) > MAX_JOB_ENTRIES:
            raise JobObservationError("Live job capacity exceeded")
        active = {job.id for job in retained + list(self.jobs.values())
                  if job.state in {"queued", "running", "interrupted"}}
        result["unresolved_jobs"] = len(active)
        if active:
            reasons.append("unresolved-jobs")
        if max(len(retained), len(self.jobs)) >= MAX_JOB_ENTRIES:
            reasons.append("job-capacity-reached")
        if marker_presence(self.marker) != "absent" and not any(
                reason.startswith("publication-intent") for reason in reasons):
            reasons.append("publication-intent-retained-or-unavailable")
        result.update(state="held" if reasons else "clear",
                      changes_allowed=not reasons)
        return result

    def recovery_observation(self) -> dict:
        """Inspect all persisted and live jobs; never authorize marker removal."""
        with self.lock:
            retained = self._disk_jobs()
            if len(self.jobs) > MAX_JOB_ENTRIES:
                raise JobObservationError("Live job capacity exceeded")
            active = {job.id for job in retained + list(self.jobs.values())
                      if job.state in {"queued", "running", "interrupted"}}
            unresolved = max(len(active), int(self._marker_present()))
        return {"unresolved_jobs": unresolved, "release_allowed": False}

    def _new_job(
        self, kind: str, actor: str, context: dict | None
    ) -> Job:
        """Build a queued job with UTC timestamps."""
        now = _now()
        return Job(
            id=uuid.uuid4().hex, kind=kind, actor=actor, state="queued",
            created_at=now, updated_at=now, context=deepcopy(context or {}),
        )

    def _run(self, job_id: str, function: Callable[[], dict]) -> None:
        """Serialize the worker with cooperating node writers."""
        try:
            with writer_lock.mutation_lock(self.writer_path):
                self._run_owned(job_id, function)
        except Exception:
            with self.lock:
                self.publication_failed = True
            logger.error("SR-IOV worker admission held")

    def _run_owned(self, job_id: str, function: Callable[[], dict]) -> None:
        """Run only after confirmed publication; never retry a failed save."""
        job = self.jobs[job_id]
        audit = logger.bind(job_id=job.id, kind=job.kind, actor=job.actor)
        started = time.monotonic()
        try:
            self._update(job_id, state="running")
            audit.info("SR-IOV job started")
            write_event("INFO", "mutation.start", "SR-IOV job started",
                        operation=job.kind, status="running")
            try:
                result = self._execute(job, function)
            except Exception as exc:
                self._update(job_id, state="failed", error=str(exc),
                             duration_ms=_duration_ms(started))
                audit.error("SR-IOV job execution failed")
                write_event("ERROR", "mutation.failed", "SR-IOV job failed",
                            operation=job.kind, status="failed")
                return
            duration = _duration_ms(started)
            if result.get("ok") is False:
                self._record_result_failure(job, result, duration, audit)
                return
            self._update(job_id, state="success", result=result,
                         duration_ms=duration)
            audit.info("SR-IOV job completed")
            write_event("INFO", "mutation.complete", "SR-IOV job completed",
                        operation=job.kind, status="success", duration_ms=duration)
        except JobPublicationError:
            audit.error("SR-IOV job publication held; independent review required")
        except Exception:
            with self.lock:
                self.publication_failed = True
                self.uncertain_jobs.add(job_id)
            audit.error("SR-IOV worker bookkeeping held; independent review required")

    def _execute(self, job: Job, function: Callable[[], dict]) -> dict:
        """Check the recovery gate and invoke the operation once."""
        from .reboot_state import manual_recovery_state
        if job.kind == "support-bundle":
            raise RuntimeError("Legacy SR-IOV support archives are retired")
        recovery = manual_recovery_state()
        if job.kind == "backup-restore" and recovery.get("restore_allowed") is not True:
            raise RuntimeError("Backup restore admission unconfirmed")
        if job.kind != "backup-restore" and recovery["required"]:
            raise RuntimeError("Manual recovery required; queued mutation refused. Do not reboot.")
        result = function()
        if not isinstance(result, dict):
            raise RuntimeError("Invalid operation result")
        return result

    def _record_result_failure(self, job, result, duration, audit) -> None:
        """Persist an aggregate operation that reports explicit failures."""
        error = _result_error(result)
        self._update(
            job.id, state="failed", result=result, error=error,
            duration_ms=duration,
        )
        audit.error("SR-IOV job completed with failures")
        write_event(
            "ERROR", "mutation.failed", "SR-IOV job completed with failures",
            job_id=job.id, operation=job.kind, actor=job.actor,
            status="failed", duration_ms=duration, error=error, result=result,
            context=job.context or {},
        )

    def _update(self, job_id: str, **changes) -> None:
        """Publish a detached candidate before replacing the live snapshot."""
        with self.lock:
            self._require_publication()
            job = self.jobs[job_id]
            allowed = {"queued": {"running"}, "running": {"success", "failed"}}
            if changes.get("state") not in allowed.get(job.state, set()):
                self.publication_failed = True
                raise JobPublicationError("Invalid job state transition")
            try:
                candidate = replace(job, updated_at=_now(), **deepcopy(changes))
            except Exception as exc:
                self.publication_failed = True
                raise JobPublicationError("Job candidate unavailable") from exc
            self._publish(candidate)

    def _save(self, job: Job) -> None:
        """Validate bounded JSON and synchronize new directory publication."""
        if not JOB_ID.fullmatch(job.id):
            raise JobObservationError("Invalid job identifier")
        content = json.dumps(asdict(job), indent=2, sort_keys=True,
                             allow_nan=False) + "\n"
        raw = content.encode("utf-8")
        if len(raw) > MAX_JOB_BYTES:
            raise JobObservationError("Job write budget exceeded")
        _decode_job(raw, job.id)
        # The package-owned parent must already exist. Do not create ancestors.
        self.directory.mkdir(mode=0o700, exist_ok=True)
        with _job_directory(self.directory) as fd:
            if fd is None:
                raise JobObservationError("Job directory unavailable")
            with _job_directory(self.directory.parent) as parent:
                if parent is None:
                    raise JobObservationError("Job parent directory unavailable")
                os.fsync(parent)
            atomic_write(self.directory / f"{job.id}.json", content, mode=0o600)

    def _disk_jobs(self) -> list[Job]:
        """Read all retained jobs within aggregate bounds, failing closed."""
        try:
            with _job_directory(self.directory) as fd:
                return [] if fd is None else _scan_jobs(fd)
        except OSError as exc:
            raise JobObservationError("Job inventory unavailable") from exc


def _now() -> str:
    """Return a stable UTC ISO timestamp."""
    return datetime.now(timezone.utc).isoformat()


def _duration_ms(started: float) -> int:
    """Return elapsed monotonic time as whole milliseconds."""
    return max(0, int((time.monotonic() - started) * 1000))

def _result_error(result: dict) -> str:
    """Build a concise message for an aggregate result with failures."""
    failed = result.get("failed") or []
    if isinstance(failed, list) and failed:
        details = [str(item.get("error") or item.get("message") or "failure")
                   for item in failed[:3] if isinstance(item, dict)]
        if details:
            return "; ".join(details)
    return str(result.get("error") or "Operation completed with failures.")

