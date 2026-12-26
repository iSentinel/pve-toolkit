"""Reserve, start and observe one iperf3 or RDMA listener."""
from __future__ import annotations

from contextlib import contextmanager
import ipaddress
import os
from pathlib import Path
import re
import socket
import subprocess
import time
import uuid
from typing import Any, Iterator

import perf_inventory
import perf_network
import perf_process
import perf_sockets
import perf_state

LISTENER_SCHEMA = 'pve-toolkit/performance-listener/1'
MAX_LISTENER_SCAN_BYTES = 16 * 1024 * 1024
MAX_LISTENER_SCAN_SECONDS = 2.0
SERVER_LIFETIME = 180


def _tcp_endpoint(bind: str, port: int) -> tuple[str, int]:
    """Accept a specific IPv4 address and unprivileged TCP port only."""
    if not isinstance(bind, str):
        raise ValueError('Invalid listener address')
    address = ipaddress.IPv4Address(bind)
    if address.is_unspecified or address.is_multicast or type(port) is not int:
        raise ValueError('Invalid listener endpoint')
    return str(address), perf_network.validate_port(port)


def _listener_boot_id() -> str:
    """Read and validate the current Linux boot incarnation."""
    boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    if not re.fullmatch(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}', boot):
        raise ValueError('Invalid listener boot identity')
    return boot


def _listener_clock_ns() -> int:
    """Use boot-relative time, including time spent suspended."""
    return time.clock_gettime_ns(time.CLOCK_BOOTTIME)


def _require_listener_lease(state: dict[str, Any]) -> None:
    """Reject legacy, expired and foreign-boot leases without replay."""
    lease = state.get('lease')
    if not isinstance(lease, dict) or set(lease) != {'boot_id', 'start_ns', 'end_ns'}:
        raise ValueError('Listener lease requires reconciliation')
    start, end = lease['start_ns'], lease['end_ns']
    now = _listener_clock_ns()
    if (lease['boot_id'] != _listener_boot_id()
            or type(start) is not int or type(end) is not int
            or start < 0 or end - start != SERVER_LIFETIME * 10**9
            or not start <= now < end):
        raise ValueError('Invalid or expired listener lease')


def _require_listener_port_available(port: int) -> None:
    """Under the reservation lock, refuse retained port claims across owners."""
    fd = perf_state.open_state_directory()
    remaining = MAX_LISTENER_SCAN_BYTES
    deadline = time.monotonic() + MAX_LISTENER_SCAN_SECONDS
    try:
        with os.scandir(fd) as entries:
            for count, entry in enumerate(entries, start=1):
                if time.monotonic() >= deadline:
                    raise ValueError('Listener state scan deadline exceeded')
                if count >= perf_state.MAX_STATE_ENTRIES:
                    raise ValueError('Listener state capacity requires review')
                if not entry.name.endswith('.json'):
                    continue
                raw = perf_state._read_state_bytes(entry.name[:-5], remaining)
                remaining -= len(raw)
                record = perf_state._decode_state_record(raw)
                if time.monotonic() >= deadline:
                    raise ValueError('Listener state scan deadline exceeded')
                if not isinstance(record, dict):
                    raise ValueError('Listener state requires reconciliation')
                if record.get('schema') == perf_state.JOB_SCHEMA:
                    if record.get('kind') not in perf_state.BACKGROUND_KINDS:
                        raise ValueError('Performance state requires reconciliation')
                    continue
                if (record.get('schema') != LISTENER_SCHEMA
                        or record.get('job') != entry.name[:-5]
                        or record.get('kind') != 'tcp-listener'):
                    raise ValueError('Listener state requires reconciliation')
                _, retained_port = _tcp_endpoint(record.get('bind'), record.get('port'))
                if retained_port == port:
                    raise ValueError('Listener port reservation requires reconciliation')
    finally:
        os.close(fd)


def reserve_tcp_listener(bind: str, port: int, owner: str,
                         guard: dict[str, Any]) -> dict[str, Any]:
    """Persist a prototype reservation; no listener admission or spawn."""
    perf_state.validate_owner(owner)
    perf_state.require_fresh_namespace()
    bind, port = _tcp_endpoint(bind, port)
    if (not isinstance(guard, dict) or set(guard) != {'ifname', 'fingerprint', 'bind'}
            or guard.get('bind') != bind):
        raise ValueError('Listener endpoint observation required')
    perf_network.ensure_local_address(bind)
    perf_inventory.validate_endpoint_guard(guard)
    now, job = int(time.time()), uuid.uuid4().hex
    start = _listener_clock_ns()
    lease = {'boot_id': _listener_boot_id(), 'start_ns': start,
             'end_ns': start + SERVER_LIFETIME * 10**9}
    state = {'schema': LISTENER_SCHEMA, 'job': job, 'owner': owner,
             'node': socket.gethostname().split('.')[0], 'kind': 'tcp-listener',
             'status': 'reserved', 'created': now, 'expires': now + SERVER_LIFETIME,
             'bind': bind, 'port': port, 'endpoint_guard': dict(guard), 'lease': lease}
    with perf_state.state_lock(create=True) as directory:
        perf_state.require_state_capacity()
        _require_listener_port_available(port)
        perf_sockets._require_external_tcp_port_clear(port)
        _require_listener_lease(state)
        if os.path.lexists(perf_state.state_file(job)):
            raise ValueError('Duplicate listener reservation ID')
        perf_state.write_state(job, state, directory=directory, create_only=True)
    return state


def _load_listener_record(job: str, owner: str) -> dict[str, Any]:
    """Validate retained identity and endpoint without admitting execution."""
    return _validate_listener_record(perf_state._read_state_record(job), job, owner)


def _validate_listener_record(state: Any, job: str, owner: str) -> dict[str, Any]:
    """Validate the same bytes used for a guarded transition."""
    perf_state.validate_owner(owner)
    if (not isinstance(state, dict) or state.get('schema') != LISTENER_SCHEMA
            or state.get('job') != job or state.get('owner') != owner
            or state.get('node') != socket.gethostname().split('.')[0]
            or state.get('kind') != 'tcp-listener'
            or state.get('status') not in ('reserved', 'claimed', 'associated')
            or type(state.get('created')) is not int
            or type(state.get('expires')) is not int
            or state['expires'] - state['created'] != SERVER_LIFETIME):
        raise ValueError('Invalid or expired listener reservation')
    _tcp_endpoint(state.get('bind'), state.get('port'))
    guard = state.get('endpoint_guard')
    if (not isinstance(guard, dict) or set(guard) != {'ifname', 'fingerprint', 'bind'}
            or guard.get('bind') != state['bind']):
        raise ValueError('Invalid listener endpoint observation')
    return state


def load_listener_reservation(job: str, owner: str) -> dict[str, Any]:
    """Require both a valid retained record and a current lease for admission."""
    state = _load_listener_record(job, owner)
    _require_listener_lease(state)
    return state


def _observe_retained_lease(state: dict[str, Any]) -> str:
    """Classify a lease for diagnosis without granting execution authority."""
    lease = state.get('lease')
    if not isinstance(lease, dict) or set(lease) != {'boot_id', 'start_ns', 'end_ns'}:
        return 'invalid'
    start, end, boot = lease['start_ns'], lease['end_ns'], lease['boot_id']
    if (type(start) is not int or type(end) is not int or start < 0
            or end - start != SERVER_LIFETIME * 10**9
            or not isinstance(boot, str)
            or not re.fullmatch(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}', boot)):
        return 'invalid'
    try:
        if boot != _listener_boot_id():
            return 'foreign-boot'
        now = _listener_clock_ns()
    except (OSError, ValueError):
        return 'unavailable'
    if now < start:
        return 'invalid'
    return 'expired' if now >= end else 'current'


def _observe_retained_process(state: dict[str, Any], role: str) -> str:
    """Compare saved incarnation to a proc snapshot; never signal a PID."""
    pid_key, identity_key = f'{role}_pid', f'{role}_identity'
    expected = (state['status'] != 'reserved' if role == 'worker'
                else state['status'] == 'associated')
    if not expected:
        return 'invalid' if pid_key in state or identity_key in state else 'not-recorded'
    pid, identity = state.get(pid_key), state.get(identity_key)
    if (type(pid) is not int or pid <= 1 or pid > 2**31 - 1
            or not isinstance(identity, dict)
            or set(identity) != {'boot_id', 'start_ticks'}
            or not isinstance(identity['boot_id'], str)
            or not re.fullmatch(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}',
                                identity['boot_id'])
            or not isinstance(identity['start_ticks'], str)
            or not re.fullmatch(r'[0-9]{1,20}', identity['start_ticks'])):
        return 'invalid'
    try:
        observed = perf_process.process_identity(pid)
    except FileNotFoundError:
        return 'not-observed'
    except (OSError, ValueError, IndexError):
        return 'unavailable'
    return 'identity-observed' if observed == identity else 'identity-mismatch'


def observe_listener_reconciliation(job: str, owner: str) -> dict[str, Any]:
    """Read-only private diagnostics; snapshots never prove safe release."""
    fd = perf_state.open_state_directory()
    try:
        snapshot = perf_state._state_snapshot(fd, job)
        state = _validate_listener_record(perf_state._decode_state_record(snapshot[0]), job, owner)
        report = _project_listener_reconciliation(state)
        if perf_state._state_snapshot(fd, job) != snapshot:
            raise ValueError('Listener state changed during reconciliation')
        return report
    finally:
        os.close(fd)


def _project_listener_reconciliation(state: dict[str, Any]) -> dict[str, Any]:
    """Project process and port evidence from a single retained record."""
    report = {'schema': 'pve-toolkit/listener-reconciliation/1',
              'job': state['job'], 'node': state['node'], 'persisted_status': state['status'],
              'lease': _observe_retained_lease(state),
              'worker': _observe_retained_process(state, 'worker'),
              'child': _observe_retained_process(state, 'child'),
              'port': 'unavailable', 'observation_only': True,
              'cleanup_verified': False, 'release_allowed': False,
              'measurement_allowed': False}
    try:
        listeners = perf_sockets._observed_tcp_port_listeners(state['port'])
    except (OSError, ValueError, UnicodeError):
        pass
    else:
        report['port'] = 'listener-observed' if listeners else 'no-listener-observed'
    return report


def _claim_listener(job: str, owner: str
                    ) -> tuple[dict[str, Any], tuple[bytes, tuple[int, ...]]]:
    """Persist an exclusive claim and return its synced identity."""
    perf_state.require_fresh_namespace()
    with perf_state.state_lock() as directory:
        original = perf_state._state_snapshot(directory, job)
        state = _validate_listener_record(perf_state._decode_state_record(original[0]), job, owner)
        _require_listener_lease(state)
        if state['status'] != 'reserved':
            raise ValueError('Listener reservation already claimed; do not replay')
        perf_inventory.validate_endpoint_guard(state['endpoint_guard'])
        perf_sockets._require_external_tcp_port_clear(state['port'])
        _require_listener_lease(state)
        state.update(status='claimed', worker_pid=os.getpid(),
                     worker_identity=perf_process.process_identity(os.getpid()),
                     claimed=int(time.time()))
        claimed = perf_state.write_state(job, state, directory=directory, expected=original)
    return state, claimed


def claim_listener_reservation(job: str, owner: str) -> dict[str, Any]:
    """Persist an exclusive worker claim before any child creation."""
    return _claim_listener(job, owner)[0]


def _require_listener_worker(state: dict[str, Any]) -> None:
    """Only the exact claiming process may associate or observe its child."""
    if (state.get('worker_pid') != os.getpid()
            or state.get('worker_identity') != perf_process.process_identity(os.getpid())):
        raise ValueError('Listener worker identity changed; reconciliation required')


def _associate_listener_child(job: str, owner: str,
                              proc: subprocess.Popen[bytes], *,
                             expected: tuple[bytes, tuple[int, ...]] | None = None
                             ) -> tuple[dict[str, Any], tuple[bytes, tuple[int, ...]]]:
    """Associate a single owned child and return the exact published snapshot."""
    perf_state.require_fresh_namespace()
    with perf_state.state_lock() as directory:
        original = perf_state._state_snapshot(directory, job)
        if expected is not None and original != expected:
            raise ValueError('Listener claim changed; reconciliation required')
        state = _validate_listener_record(perf_state._decode_state_record(original[0]), job, owner)
        _require_listener_lease(state)
        if state['status'] != 'claimed':
            raise ValueError('Listener child association is not available')
        _require_listener_worker(state)
        identity = perf_process.process_identity(proc.pid)
        if not _listener_child_current(proc, identity):
            raise ValueError('Listener child identity unavailable')
        _require_listener_lease(state)
        _require_listener_worker(state)
        state.update(status='associated', child_pid=proc.pid, child_identity=identity)
        associated = perf_state.write_state(job, state, directory=directory, expected=original)
    return state, associated


def associate_listener_child(job: str, owner: str,
                             proc: subprocess.Popen[bytes], *,
                             expected: tuple[bytes, tuple[int, ...]] | None = None
                             ) -> dict[str, Any]:
    """Associate a single owned child after a persisted claim; never spawn."""
    return _associate_listener_child(job, owner, proc, expected=expected)[0]


@contextmanager
def _owned_listener_association(job: str, owner: str, command: list[str]
                                ) -> Iterator[tuple[subprocess.Popen[bytes],
                                                    dict[str, Any], int,
                                                    tuple[bytes, tuple[int, ...]]]]:
    """Own a private fixture child; no public listener admission or replay.

    The caller may observe the borrowed handle but must not poll, wait, reap
    or signal it. The claim is retained even after successful cleanup.
    """
    _, claimed = _claim_listener(job, owner)
    proc = subprocess.Popen(command, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True)
    try:
        state, associated = _associate_listener_child(job, owner, proc, expected=claimed)
        fd = perf_state.open_state_directory()
        try:
            if perf_state._state_snapshot(fd, job) != associated:
                raise ValueError('Listener association changed before supervision')
            yield proc, state, fd, associated
        finally:
            os.close(fd)
    finally:
        # Only the locally created, unreaped handle can authorize cleanup.
        # Never release a reservation based on leader reaping alone.
        perf_process._terminate_process_group(proc)


@contextmanager
def owned_listener_child(job: str, owner: str,
                         command: list[str]) -> Iterator[subprocess.Popen[bytes]]:
    """Borrow a locally owned child handle without reaping or signalling it."""
    with _owned_listener_association(job, owner, command) as association:
        yield association[0]


def _wait_listener_lease(proc: subprocess.Popen[bytes], state: dict[str, Any],
                         directory: int, expected: tuple[bytes, tuple[int, ...]]) -> str:
    """Observe the exact associated claim before and after each leader check."""
    while True:
        try:
            _require_listener_lease(state)
        except (OSError, ValueError):
            return 'lease-unavailable-or-expired'
        try:
            if perf_state._state_snapshot(directory, state['job']) != expected:
                return 'association-unavailable-or-changed'
            _require_listener_worker(state)
            exited = perf_process._leader_exited(proc)
            if perf_state._state_snapshot(directory, state['job']) != expected:
                return 'association-unavailable-or-changed'
            _require_listener_worker(state)
        except (OSError, ValueError, IndexError):
            return 'association-unavailable-or-changed'
        if exited:
            return 'leader-exited'
        time.sleep(0.05)


def supervise_owned_listener(job: str, owner: str,
                             command: list[str]) -> dict[str, Any]:
    """Private supervisor; no callback, readiness publication or API admission."""
    with _owned_listener_association(job, owner, command) as association:
        proc, state, directory, expected = association
        outcome = _wait_listener_lease(proc, state, directory, expected)
    # A failed group cleanup raises instead of reporting a successful return.
    return {'schema': LISTENER_SCHEMA, 'job': job, 'node': state['node'],
            'outcome': outcome, 'leader_exit_code': proc.returncode,
            'measurement_allowed': False, 'reservation_released': False}


def _listener_child_current(proc: subprocess.Popen[bytes],
                            identity: dict[str, str]) -> bool:
    """Require an unreaped child session leader in our network namespace."""
    return (not perf_process._leader_exited(proc) and perf_process.process_identity(proc.pid) == identity
            and os.getsid(proc.pid) == proc.pid and os.getpgid(proc.pid) == proc.pid
            and os.readlink(f'/proc/{proc.pid}/ns/net') == os.readlink('/proc/self/ns/net'))


def observe_tcp_listener(job: str, owner: str, proc: subprocess.Popen[bytes],
                         identity: dict[str, str]) -> dict[str, Any]:
    """Observe an exact child-owned TCP socket, never authorize measurement."""
    fd = perf_state.open_state_directory()
    try:
        snapshot = perf_state._state_snapshot(fd, job)
        state = _validate_listener_record(perf_state._decode_state_record(snapshot[0]), job, owner)
        _require_listener_lease(state)
        report = _observe_tcp_socket(state, proc, identity)
        try:
            stable = perf_state._state_snapshot(fd, job) == snapshot
        except (OSError, ValueError):
            stable = False
        if not stable:
            report.update(socket_observed=False, observation='unavailable')
        return report
    finally:
        os.close(fd)


def _observe_tcp_socket(state: dict[str, Any], proc: subprocess.Popen[bytes],
                        identity: dict[str, str]) -> dict[str, Any]:
    """Project socket and process evidence against a single retained state."""
    report = {'schema': LISTENER_SCHEMA, 'job': state['job'], 'node': state['node'],
              'socket_observed': False, 'measurement_allowed': False}
    try:
        _require_listener_worker(state)
        if (state['status'] != 'associated' or state.get('child_pid') != proc.pid
                or state.get('child_identity') != identity
                or not _listener_child_current(proc, identity)):
            raise ValueError('Listener child association unavailable')
        with open(f'/proc/{proc.pid}/net/tcp', 'rb') as handle:
            table = handle.read(perf_sockets.MAX_SOCKET_TABLE_BYTES + 1)
        matches = perf_sockets._tcp_listen_inodes(table, state['bind'], state['port'])
        owned = perf_sockets._owned_socket_inodes(proc.pid)
        report['socket_observed'] = (len(matches) == 1 and matches <= owned
                                     and perf_sockets._observed_tcp_port_listeners(state['port']) == matches
                                     and _listener_child_current(proc, identity)
                                     and matches <= perf_sockets._owned_socket_inodes(proc.pid))
        _require_listener_lease(state)
    except (OSError, ValueError, UnicodeError, perf_process.ProcessCleanupUncertain):
        report['socket_observed'] = False
        report['observation'] = 'unavailable'
    else:
        report['observation'] = 'observed' if report['socket_observed'] else 'not-confirmed'
    return report
