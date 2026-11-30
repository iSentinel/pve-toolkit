"""Execute native PVE worker tasks and store independently scoped results."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import json
import math
import os
from pathlib import Path
import re
import stat
import sys
import subprocess
import time
from typing import Any, Iterator
import uuid

from .api.application import ApiApplication, ApiError
from .pve_auth import AuthUser, authorize_vm, authorize
from .system import CommandError, capture_observation

TASK_ROOT = Path('/run/pve-toolkit-timesync-results-v1')
SCHEMA = 'pve-toolkit/timesync-task/2'
WORKER_TYPE = 'pvetoolkittimesync'
MAX_BYTES = 1024 * 1024
MAX_RECORDS = 200
MAX_INVENTORY_BYTES = 16 * 1024 * 1024
MAX_RETAINED_BYTES = 16 * 1024 * 1024
INVENTORY_SECONDS = 2
ACTIONS = {
    'host.configure': ('POST', '/host/configure'),
    'host.inspect': ('GET', '/host'),
    'vm.configure': ('POST', '/vms/{vmid}/configure'),
    'vm.disable': ('POST', '/vms/{vmid}/disable'),
    'vm.inspect': ('POST', '/vms/{vmid}/inspect'),
    'node.inspect': ('GET', '/vms?inspect=1'),
}


def task_name(task_id: str) -> str:
    """Accept only the exact native task result identifier format."""
    if not isinstance(task_id, str) or not re.fullmatch(r'[a-f0-9]{64}', task_id):
        raise ValueError('Invalid task ID')
    return task_id + '.json'


class ResultDurabilityUncertain(OSError):
    """A published result transition was not acknowledged as durable."""


def open_result_directory(create: bool) -> int:
    """Validate the private directory and sync its existing parent on create."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open(TASK_ROOT.parent, flags)
    try:
        if create:
            try:
                os.mkdir(TASK_ROOT.name, mode=0o700, dir_fd=parent)
            except FileExistsError:
                pass
        fd = os.open(TASK_ROOT.name, flags, dir_fd=parent)
        try:
            info = os.fstat(fd)
            if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
                raise ValueError('Unsafe task result directory')
            if create:
                os.fsync(parent)
        except BaseException:
            os.close(fd)
            raise
        return fd
    finally:
        os.close(parent)


@contextmanager
def state_directory(create: bool = False) -> Iterator[int]:
    """Serialize readers and writers within the versioned private directory."""
    fd = open_result_directory(create)
    try:
        lock_directory(fd)
        yield fd
    finally:
        os.close(fd)


def lock_directory(fd: int) -> None:
    """Wait briefly for another cooperating task to finish its transaction."""
    deadline = time.monotonic() + 2
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.02)


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Reject ambiguous duplicate JSON keys."""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate task result field')
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    """Reject nonstandard JSON numeric constants."""
    raise ValueError('Invalid task result number')


def _finite_float(value: str) -> float:
    """Reject exponent overflow as well as literal nonfinite constants."""
    result = float(value)
    if not math.isfinite(result):
        raise ValueError('Invalid task result number')
    return result


def _file_identity(info: os.stat_result) -> tuple[int, ...]:
    """Fingerprint file metadata, excluding access time changed by reads."""
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid,
            info.st_gid, info.st_nlink, info.st_size, info.st_mtime_ns,
            info.st_ctime_ns)


def _directory_identity(fd: int) -> tuple[int, int]:
    """Check the open directory still names the configured namespace."""
    info = os.fstat(fd)
    named = os.stat(TASK_ROOT, follow_symlinks=False)
    if (not stat.S_ISDIR(named.st_mode) or named.st_uid != os.geteuid()
            or stat.S_IMODE(named.st_mode) != 0o700
            or (info.st_dev, info.st_ino) != (named.st_dev, named.st_ino)):
        raise ValueError('Task result directory changed')
    return info.st_dev, info.st_ino


def _record_snapshot(fd: int, task_id: str, limit: int) -> tuple[bytes, tuple[int, ...]]:
    """Read bounded bytes and corroborate open and named file identities."""
    directory = _directory_identity(fd)
    name = task_name(task_id)
    raw_fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(raw_fd, 'rb') as handle:
        info = os.fstat(handle.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
            raise ValueError('Unsafe task result file')
        raw = handle.read(limit)
        identity = _file_identity(info)
        named = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if (len(raw) != min(info.st_size, limit)
                or identity != _file_identity(os.fstat(handle.fileno()))
                or identity != _file_identity(named)
                or directory != _directory_identity(fd)):
            raise ValueError('Task result changed during read')
    return raw, directory + identity


def _read_record_bytes(fd: int, task_id: str, limit: int) -> bytes:
    """Read a bounded and corroborated record."""
    return _record_snapshot(fd, task_id, limit)[0]


def _decode_record(raw: bytes) -> dict[str, Any]:
    """Validate the bounded strict JSON envelope representation."""
    if len(raw) > MAX_BYTES:
        raise ValueError('Task result exceeds limit')
    row = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_pairs,
                     parse_constant=_reject_constant, parse_float=_finite_float)
    if not isinstance(row, dict):
        raise ValueError('Invalid task result')
    return row


def read_record(fd: int, task_id: str) -> dict[str, Any]:
    """Read at most one MiB plus an oversize sentinel from the private store."""
    return _decode_record(_read_record_bytes(fd, task_id, MAX_BYTES + 1))


def validate_upid(upid: str, node: str, userid: str, vmid: str) -> None:
    """Validate the exact native worker identity and its expected scope."""
    if not isinstance(upid, str) or len(upid) > 512:
        raise ValueError('Invalid native task identity')
    match = re.fullmatch(
        r'UPID:([a-zA-Z0-9](?:[a-zA-Z0-9-]*[a-zA-Z0-9])?):'
        r'([0-9A-Fa-f]{8}):([0-9A-Fa-f]{8,9}):([0-9A-Fa-f]{8}):'
        r'([^:\s/]+):([^:\s/]*):([^:\s/]+):', upid)
    if (not match or match[1] != node or match[5] != WORKER_TYPE
            or match[6] != vmid or match[7] != userid
            or any(int(match[i], 16) == 0 for i in (2, 3, 4))):
        raise ValueError('Native task identity mismatch')


def validate_scope(row: dict[str, Any], task_id: str, node: str) -> None:
    """Validate identity and the independent envelope before ACL evaluation."""
    if (row.get('schema') != SCHEMA or row.get('task_id') != task_id
            or row.get('node') != node or row.get('action') not in ACTIONS
            or not isinstance(row.get('userid'), str) or not row['userid']
            or len(row['userid']) > 256 or type(row.get('created_at')) is not int
            or row['created_at'] <= 0):
        raise ValueError('Task result identity mismatch')
    vmid = row.get('vmid')
    if row['action'].startswith('vm.'):
        if (not isinstance(vmid, str) or not re.fullmatch(r'[1-9][0-9]{2,8}', vmid)):
            raise ValueError('Invalid task VM identity')
    elif vmid != '':
        raise ValueError('Unexpected task VM identity')
    validate_upid(row.get('upid'), node, row['userid'], vmid)
    base = {'schema', 'task_id', 'node', 'action', 'userid', 'vmid', 'created_at', 'state', 'upid'}
    state = row.get('state')
    if state == 'pending' and set(row) == base:
        return
    if state == 'complete' and set(row) == base | {'result'} and isinstance(row['result'], dict):
        return
    if state == 'failed' and set(row) == base | {'error'} and row['error'] == 'Task failed':
        return
    raise ValueError('Invalid task result envelope')


def _inventory_record(fd: int, name: str, node: str, remaining: int) -> tuple[str, int]:
    """Classify one entry; never expose its name or retained content."""
    if not re.fullmatch(r'[a-f0-9]{64}\.json', name):
        return 'unrecognized', 0
    limit = min(MAX_BYTES + 1, remaining)
    if limit <= 0:
        return 'budget-exhausted', 0
    try:
        raw = _read_record_bytes(fd, name[:-5], limit)
    except OSError:
        # A failed read may have consumed the entire requested allowance.
        return 'unavailable', limit
    except ValueError:
        # A stability failure can occur after the full read.
        return 'malformed', limit
    if len(raw) == limit and limit <= MAX_BYTES:
        return 'budget-exhausted', len(raw)
    try:
        row = _decode_record(raw)
        validate_scope(row, name[:-5], node)
    except (ValueError, TypeError, RecursionError):
        return 'malformed', len(raw)
    return row['state'], len(raw)


def _scan_inventory(fd: int, node: str, report: dict[str, Any]) -> None:
    """Count at most MAX_RECORDS entries under a cooperative scan budget."""
    deadline = time.monotonic() + INVENTORY_SECONDS
    with os.scandir(fd) as entries:
        for entry in entries:
            if report['entries_observed'] >= MAX_RECORDS:
                report['scan_complete'] = False
                report['reason'] = 'entry-limit'
                return
            if time.monotonic() >= deadline:
                report['scan_complete'] = False
                report['reason'] = 'deadline'
                return
            report['entries_observed'] += 1
            state, consumed = _inventory_record(
                fd, entry.name, node, MAX_INVENTORY_BYTES - report['read_bytes'])
            report['read_bytes'] += consumed
            report['counts'][state] += 1
            if state == 'budget-exhausted' or time.monotonic() >= deadline:
                report['scan_complete'] = False
                report['reason'] = 'byte-budget' if state == 'budget-exhausted' else 'deadline'
                return


def retention_inventory(node: str) -> dict[str, Any]:
    """Observe only the current independent namespace; never authorize deletion."""
    report = {
        'schema': 'pve-toolkit/timesync-retention-observation/1',
        'namespace': 'present', 'scan_complete': True, 'reason': None,
        'entries_observed': 0, 'read_bytes': 0, 'entry_limit': MAX_RECORDS,
        'counts': dict.fromkeys(('pending', 'complete', 'failed', 'malformed',
                                'unavailable', 'unrecognized', 'budget-exhausted'), 0),
        'retention_allowed': False, 'replay_allowed': False,
    }
    try:
        with state_directory() as fd:
            try:
                _scan_inventory(fd, node, report)
            except OSError:
                report.update(scan_complete=False, reason='scan-unavailable')
    except FileNotFoundError:
        report.update(namespace='absent', scan_complete=False, reason='namespace-absent')
    except (OSError, ValueError):
        report.update(namespace='unavailable', scan_complete=False, reason='namespace-unavailable')
    report['observation_complete'] = report['scan_complete'] and not any(
        report['counts'][state] for state in ('malformed', 'unavailable',
                                             'unrecognized', 'budget-exhausted'))
    report['quota_reached'] = (True if report['entries_observed'] >= MAX_RECORDS
                               else False if report['scan_complete'] else None)
    return report


def _publish_name(fd: int, temporary: str, name: str, create_only: bool) -> None:
    """Publish an initial name without replacement, or a terminal transition."""
    _directory_identity(fd)
    if not create_only:
        os.replace(temporary, name, src_dir_fd=fd, dst_dir_fd=fd)
        return
    try:
        os.link(temporary, name, src_dir_fd=fd, dst_dir_fd=fd,
                follow_symlinks=False)
    except FileExistsError as exc:
        raise ValueError('Task result namespace busy') from exc


def write_record(fd: int, task_id: str, row: dict[str, Any],
                 *, create_only: bool = False) -> tuple[bytes, tuple[int, ...]]:
    """Publish a synced record; never replace an existing reservation."""
    encoded = json.dumps(row, allow_nan=False).encode('utf-8')
    if len(encoded) > MAX_BYTES:
        raise ValueError('Task result exceeds limit')
    temporary = '.result-' + uuid.uuid4().hex
    raw_fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd)
    try:
        with os.fdopen(raw_fd, 'wb') as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        _publish_name(fd, temporary, task_name(task_id), create_only)
        try:
            if create_only:
                os.unlink(temporary, dir_fd=fd)
            os.fsync(fd)
            snapshot = _record_snapshot(fd, task_id, MAX_BYTES + 1)
            if snapshot[0] != encoded:
                raise ValueError('Published task result changed')
            return snapshot
        except (OSError, ValueError) as exc:
            # The new record may be visible. Never roll back or retry dispatch.
            raise ResultDurabilityUncertain(
                'Task result published; durability unknown; do not replay') from exc
    finally:
        try:
            os.unlink(temporary, dir_fd=fd)
        except FileNotFoundError:
            pass


def _check_capacity(fd: int, record: dict[str, Any]) -> None:
    """Budget one maximum-sized result per pending or prospective task."""
    count = 0
    charged = MAX_BYTES
    deadline = time.monotonic() + INVENTORY_SECONDS
    with os.scandir(fd) as entries:
        for entry in entries:
            count += 1
            if (entry.name == task_name(record['task_id']) or count >= MAX_RECORDS
                    or time.monotonic() >= deadline):
                raise ValueError('Task result namespace busy or full')
            if not re.fullmatch(r'[a-f0-9]{64}\.json', entry.name):
                raise ValueError('Unrecognized task result entry; review required')
            task_id = entry.name[:-5]
            raw = _read_record_bytes(fd, task_id, MAX_BYTES + 1)
            existing = _decode_record(raw)
            validate_scope(existing, task_id, record['node'])
            charged += MAX_BYTES if existing['state'] == 'pending' else len(raw)
            if charged > MAX_RETAINED_BYTES or time.monotonic() >= deadline:
                raise ValueError('Task result capacity unavailable')
    if charged > MAX_RETAINED_BYTES or time.monotonic() >= deadline:
        raise ValueError('Task result capacity unavailable')


def reserve(record: dict[str, Any]) -> tuple[bytes, tuple[int, ...]]:
    """Reserve an unused, bounded result slot before dispatch."""
    task_id = record['task_id']
    validate_scope(record, task_id, record['node'])
    with state_directory(create=True) as fd:
        _check_capacity(fd, record)
        return write_record(fd, task_id, record, create_only=True)


def finish(record: dict[str, Any], outcome: dict[str, Any],
           reservation: tuple[bytes, tuple[int, ...]]) -> None:
    """Complete only the exact pending record created by this worker."""
    task_id = record['task_id']
    row = {**record, **outcome}
    validate_scope(row, task_id, record['node'])
    with state_directory() as fd:
        if _record_snapshot(fd, task_id, MAX_BYTES + 1) != reservation:
            raise ValueError('Task result reservation changed')
        write_record(fd, task_id, row)


def _read_authorized(app: ApiApplication, task_id: str, user: AuthUser
                     ) -> tuple[dict[str, Any], tuple[bytes, tuple[int, ...]]]:
    """Read the envelope and enforce current node, owner and VM permissions."""
    try:
        with state_directory() as fd:
            snapshot = _record_snapshot(fd, task_id, MAX_BYTES + 1)
            row = _decode_record(snapshot[0])
        validate_scope(row, task_id, app.node)
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        raise ApiError(404, 'Task result unavailable') from exc
    if user.userid != 'root@pam' and row['userid'] != user.userid:
        raise ApiError(403, 'Task result belongs to another user')
    write = row['action'] not in {'host.inspect', 'vm.inspect', 'node.inspect',
                                  'vm.configure', 'vm.disable'}
    if not authorize(user, app.node, write):
        raise ApiError(403, 'Task result privileges were revoked')
    if row['vmid'] and not authorize_vm(user, int(row['vmid']), row['action'] != 'vm.inspect'):
        raise ApiError(403, 'VM privileges were revoked')
    return row, snapshot



def _native_owner_matches(data: dict[str, Any], owner: str) -> bool:
    """Require an exact owner; native task status may split API token IDs."""
    user, token = data.get('user'), data.get('tokenid')
    if 'tokenid' not in data:
        return isinstance(user, str) and user == owner
    username, separator, subid = owner.partition('!')
    return bool(separator and subid and isinstance(user, str)
                and isinstance(token, str) and user == username and token == subid)


def native_status(row: dict[str, Any]) -> str:
    """Observe exact native task and corroborate its reported owner."""
    upid = row['upid']
    _, node, pid, pstart, starttime, kind, resource, owner, _ = upid.split(':')
    expected = {'upid': upid, 'node': node, 'pid': int(pid, 16),
                'pstart': int(pstart, 16), 'starttime': int(starttime, 16),
                'type': kind, 'id': resource}
    try:
        raw = capture_observation(['/usr/bin/pvesh', 'get',
                                  f'/nodes/{node}/tasks/{upid}/status',
                                  '--output-format', 'json'])
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_pairs,
                          parse_constant=_reject_constant, parse_float=_finite_float)
        if not isinstance(data, dict) or any(
                type(data.get(key)) is not type(value) or data[key] != value
                for key, value in expected.items()):
            return 'unavailable'
        if not _native_owner_matches(data, owner):
            return 'unavailable'
        if data.get('status') == 'running':
            return 'running'
        if data.get('status') == 'stopped':
            exitstatus = data.get('exitstatus')
            if isinstance(exitstatus, str) and exitstatus.strip():
                return 'stopped-ok' if exitstatus == 'OK' else 'stopped-other'
    except (OSError, ValueError, TypeError, RecursionError, CommandError,
            subprocess.SubprocessError):
        pass
    return 'unavailable'


def reconcile_result(row: dict[str, Any]) -> dict[str, Any]:
    """Compare a validated retained envelope with native task evidence only."""
    observed = native_status(row)
    return {'schema': 'pve-toolkit/timesync-reconciliation/1',
            'retained_state': row['state'], 'native_state': observed,
            'result_available': row['state'] == 'complete' and observed == 'stopped-ok',
            'retention_allowed': False, 'replay_allowed': False}


def get_result(app: ApiApplication, task_id: str, user: AuthUser, upid: str) -> dict[str, Any]:
    """Return a current authorized result, never an inherited or pending record."""
    row, snapshot = _read_authorized(app, task_id, user)
    if row['upid'] != upid:
        raise ApiError(404, 'Native task identity mismatch')
    if row['state'] != 'complete':
        raise ApiError(409, 'Task result not complete')
    if not reconcile_result(row)['result_available']:
        raise ApiError(409, 'Native task success not confirmed; do not replay')
    row, current = _read_authorized(app, task_id, user)
    if current != snapshot:
        raise ApiError(409, 'Task result changed during reconciliation')
    result = row['result']
    if row['action'] == 'node.inspect':
        data = result.get('data')
        if not isinstance(data, list) or any(
                not isinstance(vm, dict) or type(vm.get('vmid')) is not int
                or vm['vmid'] < 100 for vm in data):
            raise ApiError(409, 'Invalid task inventory')
        result = {**result, 'data': [vm for vm in data
                  if authorize_vm(user, vm['vmid'], False)]}
    return result


def execute(action: str, vmid: str, payload: dict[str, Any], userid: str,
            task_id: str, upid: str) -> dict[str, Any]:
    """Reserve a result slot, recheck ACL through dispatch, and record outcome."""
    if action not in ACTIONS or not isinstance(payload, dict):
        raise ValueError('Unsupported task request')
    app = ApiApplication()
    record = {'schema': SCHEMA, 'task_id': task_id, 'node': app.node,
              'userid': userid, 'vmid': vmid, 'action': action, 'upid': upid,
              'created_at': int(time.time()), 'state': 'pending'}
    reservation = reserve(record)
    try:
        status, result = app.dispatch_task(action, vmid, payload, AuthUser(userid))
        if status != 200:
            raise RuntimeError('Unexpected task response')
    except Exception:
        # A failed task does not imply that no side effects occurred.
        finish(record, {'state': 'failed', 'error': 'Task failed'}, reservation)
        raise
    # A failed publication may leave pending or visible terminal evidence.
    # Do not automatically retry the operation or claim it was rolled back.
    finish(record, {'state': 'complete', 'result': result}, reservation)
    return result


def main() -> None:
    """Run an originating-user task through the native PVE worker entry point."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--retention-observation', action='store_true',
                        help='Read-only root-local result namespace inventory (no deletion)')
    if sys.argv[1:] == ['--retention-observation']:
        if os.geteuid() != 0:
            parser.exit(1, 'root observation required\n')
        report = retention_inventory(ApiApplication().node)
        print(json.dumps(report, allow_nan=False))
        parser.exit(0 if report['observation_complete'] else 2)
    parser.add_argument('--action', required=True, choices=sorted(ACTIONS))
    parser.add_argument('--vmid', default='')
    parser.add_argument('--payload', default='{}')
    parser.add_argument('--userid', required=True)
    parser.add_argument('--task-id', required=True)
    parser.add_argument('--upid', required=True)
    args = parser.parse_args()
    if args.retention_observation:
        parser.error('--retention-observation must be used alone')
    if os.geteuid() != 0:
        parser.exit(1, 'root worker required\n')
    try:
        execute(args.action, args.vmid, json.loads(args.payload), args.userid, args.task_id, args.upid)
        print('Time Sync task completed; refresh the view for authorized results')
    except Exception as exc:
        parser.exit(1, str(exc) + '\n')


if __name__ == '__main__':
    main()
