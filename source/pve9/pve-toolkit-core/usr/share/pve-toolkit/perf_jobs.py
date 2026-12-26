"""Start, run, observe and cancel the background jobs."""
from __future__ import annotations

import os
import socket
import stat
import subprocess
import time
import uuid
from typing import Any

import perf_inventory
import perf_process
import perf_state
import perf_storage

ADMITTED_BACKGROUND_KINDS = {'pveperf', 'disk-usage'}
SELF = '/usr/sbin/pve-toolkit-performance'
TERMINAL_JOB_STATES = {'complete', 'error', 'cancelled'}
MAX_ERROR_BYTES = 4096


def _job_lifetime(kind: str, params: dict[str, Any]) -> int:
    if kind == 'pveperf':
        return 240
    if kind == 'disk-usage':
        return 900
    duration = int(params.get('duration') or 10)
    return max(90, duration + 75)


def _public_job_state(state: dict[str, Any]) -> dict[str, Any]:
    hidden = {'params', 'pid', 'identity', 'owner'}
    return {key: value for key, value in state.items() if key not in hidden}


def _job_process_alive(state: dict[str, Any]) -> bool:
    pid = state.get('pid')
    if type(pid) is not int or pid <= 1 or not isinstance(state.get('identity'), dict):
        return state.get('status') == 'queued'
    try:
        return perf_process.process_identity(pid) == state['identity']
    except (OSError, ValueError, IndexError):
        return False


def start_background_job(kind: str, params: dict[str, Any], owner: str) -> dict[str, Any]:
    """Start background job."""
    perf_state.validate_owner(owner)
    perf_state.require_fresh_namespace()
    _validate_background_job(kind, params)
    now = int(time.time())
    job = uuid.uuid4().hex
    state = {
        'schema': perf_state.JOB_SCHEMA, 'owner': owner,
        'ok': True, 'job': job, 'kind': kind, 'status': 'queued',
        'node': socket.gethostname().split('.')[0], 'created': now,
        'expires': now + _job_lifetime(kind, params), 'params': params,
    }
    with perf_state.state_lock(create=True) as directory:
        perf_state.require_state_capacity()
        reservation = perf_state.write_state(job, state, directory=directory, create_only=True)
    try:
        subprocess.Popen(
            [SELF, '--owner', owner, 'job-worker', '--job', job], stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True, close_fds=True)
    except OSError as exc:
        state.update(ok=False, status='error', error=bounded_error(exc),
                     finished=int(time.time()))
        with perf_state.state_lock() as directory:
            perf_state.write_state(job, state, directory=directory, expected=reservation)
        raise RuntimeError(f'Unable to start performance worker: {exc}') from exc
    return _public_job_state(state)


def _sync_cancellation_marker(directory: int, name: str) -> None:
    """Durably acknowledge intent, including retries after uncertain sync."""
    perf_state._directory_identity(directory)
    flags = os.O_NOFOLLOW | os.O_NONBLOCK
    created = False
    try:
        fd = os.open(name, flags | os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                     0o600, dir_fd=directory)
        created = True
    except FileExistsError:
        info = os.stat(name, dir_fd=directory, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError('Unsafe cancellation marker')
        fd = os.open(name, flags | os.O_RDONLY, dir_fd=directory)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
            raise ValueError('Unsafe cancellation marker')
        try:
            if created:
                data = (str(int(time.time())) + '\n').encode('ascii')
                if os.write(fd, data) != len(data):
                    raise OSError('Incomplete cancellation marker write')
            os.fsync(fd)
            os.fsync(directory)
            named = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if perf_state._file_identity(os.fstat(fd)) != perf_state._file_identity(named):
                raise ValueError('Cancellation marker changed')
            perf_state._directory_identity(directory)
        except (OSError, ValueError) as exc:
            # The intent may already be observed. Never remove it on failure.
            raise perf_state.StateDurabilityUncertain(
                'Cancellation intent visible; durability unknown; observe job') from exc
    finally:
        os.close(fd)


def cancel_job(job: str, owner: str) -> dict[str, Any]:
    """Durably request cancellation only for an owned background job."""
    with perf_state.state_lock() as directory:
        snapshot = perf_state._state_snapshot(directory, job)
        state = perf_state._validate_job_state(perf_state._decode_state_record(snapshot[0]), job, owner)
        if state['status'] in TERMINAL_JOB_STATES:
            return _public_job_state(state)
        _sync_cancellation_marker(directory, perf_state.cancel_file(job).name)
        if perf_state._state_snapshot(directory, job) != snapshot:
            raise perf_state.StateDurabilityUncertain(
                'Cancellation reservation changed; intent retained; observe job')
    return {'ok': True, 'job': job, 'status': 'cancelling'}


def job_status(job: str, owner: str) -> dict[str, Any]:
    """Return a read-only observation, not a persisted task transition."""
    fd = perf_state.open_state_directory()
    try:
        snapshot = perf_state._state_snapshot(fd, job)
        state = perf_state._validate_job_state(perf_state._decode_state_record(snapshot[0]), job, owner)
        public = _observe_job_status(state)
        if perf_state._state_snapshot(fd, job) != snapshot:
            raise ValueError('Performance state changed during observation')
        return public
    finally:
        os.close(fd)


def _observe_job_status(state: dict[str, Any]) -> dict[str, Any]:
    """Project a process observation without modifying the saved job."""
    status = state.get('status')
    now = int(time.time())
    reason = None
    created = state.get('created')
    if status == 'queued' and (type(created) is not int or created <= 0):
        reason = 'Worker creation time unavailable; outcome unknown'
    elif status == 'queued' and now - created > 10:
        reason = 'Worker start not observed; outcome unknown'
    elif status == 'running' and not _job_process_alive(state):
        reason = 'Worker identity no longer observed; outcome unknown'
    public = _public_job_state(state)
    if reason:
        # Keep the existing polling error contract, without changing the record
        # or asserting that the underlying command failed or was rolled back.
        public.update(ok=False, status='error', error=reason,
                      persisted_status=status, observation_only=True)
    return public


def _execute_background_job(state: dict[str, Any]) -> dict[str, Any]:
    """Execute only a currently admitted background kind."""
    if state.get('kind') not in ADMITTED_BACKGROUND_KINDS:
        raise ValueError('Network benchmark admission is held')
    params = dict(state.get('params') or {})
    guard = params.pop('endpoint_guard', None)
    if guard is not None:
        perf_inventory.validate_endpoint_guard(guard)
    kind = str(state.get('kind') or '')
    job = str(state['job'])
    if kind == 'pveperf':
        return perf_storage.do_pveperf(str(params['path']), job)
    if kind == 'disk-usage':
        return perf_storage.do_disk_usage(str(params['path']), int(params['depth']), int(params['top']), job)
    raise ValueError(f'Unsupported performance job kind: {kind}')


def _claim_worker(job: str, owner: str
                  ) -> tuple[dict[str, Any], tuple[bytes, tuple[int, ...]]]:
    """Claim one queued reservation and retain its exact file identity."""
    perf_state.require_fresh_namespace()
    with perf_state.state_lock() as directory:
        original = perf_state._state_snapshot(directory, job)
        state = perf_state._validate_job_state(perf_state._decode_state_record(original[0]), job, owner)
        if state['status'] != 'queued':
            raise ValueError('Performance job is not queued')
        expires = state.get('expires')
        if type(expires) is not int or expires <= int(time.time()):
            raise ValueError('Performance reservation expired; outcome requires review')
        if perf_state._cancel_requested(job):
            state.update(ok=False, status='cancelled',
                         error='Benchmark cancelled by user', finished=int(time.time()))
        else:
            state.update(status='running', pid=os.getpid(), started=int(time.time()))
            state['identity'] = perf_process.process_identity(os.getpid())
        claimed = perf_state.write_state(job, state, directory=directory, expected=original)
        return state, claimed


def claim_worker(job: str, owner: str) -> dict[str, Any]:
    """Claim one queued reservation once; never replay a running job."""
    return _claim_worker(job, owner)[0]


def bounded_error(exc: Exception) -> str:
    """Bound diagnostic error text, preserving a visible truncation marker."""
    raw = str(exc).encode('utf-8', errors='replace')
    if len(raw) <= MAX_ERROR_BYTES:
        return raw.decode('utf-8')
    suffix = ' [truncated]'
    return raw[:MAX_ERROR_BYTES - len(suffix)].decode('utf-8', errors='ignore') + suffix


def terminal_state(state: dict[str, Any]) -> dict[str, Any]:
    """Execute once; distinguish a returned result from successful retention."""
    report = dict(state)
    returned = False
    try:
        data = _execute_background_job(state)
    except perf_state.BenchmarkCancelled as exc:
        report.update(ok=False, status='cancelled', error=bounded_error(exc))
    except perf_process.ProcessCleanupUncertain as exc:
        report.update(ok=False, status='error', operation_outcome='unknown',
                      cleanup='unverified', error=bounded_error(exc))
    except perf_state.ExecutionStateUncertain as exc:
        report.update(ok=False, status='error', operation_outcome='unknown',
                      error=bounded_error(exc))
    except Exception as exc:  # noqa: BLE001 - report worker failure without replay.
        report.update(ok=False, status='error', error=bounded_error(exc))
    else:
        returned = True
        report.update(ok=True, status='complete', result=data)
    report['finished'] = int(time.time())
    try:
        perf_state.encode_state(report)
    except (ValueError, TypeError, OverflowError, RecursionError):
        report.pop('result', None)
        report.update(ok=False, status='error', result_retention='unavailable',
                      operation_outcome='returned' if returned else 'unknown',
                      error='Worker finished; result exceeds retention contract; do not replay')
        perf_state.encode_state(report)
    return report


def _reconcile_terminal_cancel(directory: int, job: str, report: dict[str, Any],
                               observed: tuple[int, ...] | None) -> None:
    """Withhold a definite terminal result when cancellation evidence conflicts."""
    try:
        marker = perf_state._cancel_identity(directory, job)
        uncertain = (observed is not None and marker != observed
                     or report['status'] == 'complete' and marker is not None
                     or report['status'] == 'cancelled' and observed is None)
    except OSError:
        uncertain = True
    if uncertain:
        report.pop('result', None)
        report.update(ok=False, status='error', operation_outcome='unknown',
                      error='Cancellation evidence changed or arrived late; do not replay')


def run_job_worker(job: str, owner: str) -> dict[str, Any]:
    """Execute exactly one claimed reservation; no automatic replay."""
    state, claimed = _claim_worker(job, owner)
    if state['status'] == 'cancelled':
        return _public_job_state(state)
    fd = perf_state.open_state_directory()
    try:
        if perf_state._state_snapshot(fd, job) != claimed:
            raise ValueError('Performance reservation changed before execution')
        token = perf_state._EXECUTION_CLAIM.set((job, fd, claimed))
        cancel_token = perf_state._OBSERVED_CANCEL.set(None)
        try:
            report = terminal_state(state)
            observed_cancel = perf_state._OBSERVED_CANCEL.get()
        finally:
            perf_state._OBSERVED_CANCEL.reset(cancel_token)
            perf_state._EXECUTION_CLAIM.reset(token)
    finally:
        os.close(fd)
    with perf_state.state_lock() as directory:
        if (state['pid'] != os.getpid()
                or state['identity'] != perf_process.process_identity(os.getpid())):
            raise ValueError('Performance worker identity changed; do not replay')
        _reconcile_terminal_cancel(directory, job, report, observed_cancel)
        perf_state.write_state(job, report, directory=directory, expected=claimed)
        # Retain cancellation intent until an explicit retention policy exists.
    return _public_job_state(report)


def start_disk_usage_job(path: str, depth: int, top: int, owner: str) -> dict[str, Any]:
    """Start one cancellable read-only filesystem analysis job."""
    perf_storage.validate_disk_scan(path, depth, top)
    return start_background_job('disk-usage', {'path': path, 'depth': depth, 'top': top}, owner)


def _validate_background_job(kind: str, params: dict[str, Any]) -> None:
    """Refuse held job kinds before validating any endpoint or command."""
    if kind not in ADMITTED_BACKGROUND_KINDS:
        raise ValueError('Network benchmark admission is held')
    params = dict(params)
    guard = params.pop('endpoint_guard', None)
    if guard is not None:
        perf_inventory.validate_endpoint_guard(guard)
    if kind == 'pveperf':
        perf_storage.validate_pveperf_path(str(params['path']))
        return
    if kind == 'disk-usage':
        perf_storage.validate_disk_scan(str(params['path']), int(params['depth']), int(params['top']))
        return
    raise ValueError(f'Unsupported performance job kind: {kind}')


def start_pveperf_job(path: str, owner: str) -> dict[str, Any]:
    """Start pveperf job."""
    return start_background_job('pveperf', {'path': path}, owner)
