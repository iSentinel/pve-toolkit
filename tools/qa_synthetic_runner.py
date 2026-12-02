#!/usr/bin/env python3
"""Exercise fixed local runner fixtures; never dispatch native QA commands."""
import argparse
import hashlib
import json
import os
import re
import selectors
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MAX_STREAM = 4 * 1024 * 1024
CHUNK = 65536
CASES = ('normal', 'nonzero', 'dual-limit', 'stdout-overflow',
         'stderr-overflow', 'timeout', 'closed-pipes-timeout', 'cancel')
# Only constant scripts, no shell, user command, paths or input data.
FIXTURES = {
    'normal': "sys.stdout.buffer.write(b'fixture-out'); "
              "sys.stderr.buffer.write(b'fixture-err')",
    'nonzero': "sys.stderr.buffer.write(b'fixture-error'); sys.exit(7)",
    'dual-limit': "for _ in range(64):\n"
                  " sys.stdout.buffer.write(b'o'*65536); sys.stdout.flush()\n"
                  " sys.stderr.buffer.write(b'e'*65536); sys.stderr.flush()",
    'stdout-overflow': "sys.stdout.buffer.write(b'o'*(4194304+1)); "
                        "sys.stdout.flush(); time.sleep(10)",
    'stderr-overflow': "sys.stderr.buffer.write(b'e'*(4194304+1)); "
                        "sys.stderr.flush(); time.sleep(10)",
    'timeout': "sys.stdout.buffer.write(b'ready'); sys.stdout.flush(); time.sleep(10)",
    'closed-pipes-timeout': "sys.stdout.buffer.write(b'ready'); sys.stdout.flush(); "
                            'os.close(1); os.close(2); time.sleep(10)',
    'cancel': "sys.stdout.buffer.write(b'ready'); sys.stdout.flush(); "
              'time.sleep(10)',
}
EXPECTED = {'normal': 'complete', 'dual-limit': 'complete',
            'nonzero': 'nonzero', 'stdout-overflow': 'stdout-overflow',
            'stderr-overflow': 'stderr-overflow', 'timeout': 'timeout',
            'closed-pipes-timeout': 'exit-timeout', 'cancel': 'cancelled'}


@dataclass
class Stream:
    """Hash a bounded stream incrementally without retaining raw bytes."""

    size: int = 0
    hasher: Any = field(default_factory=hashlib.sha256)

    def append(self, raw: bytes) -> bool:
        """Accept an entire chunk only within the independent stream limit."""
        if len(raw) > MAX_STREAM - self.size:
            return False
        self.hasher.update(raw)
        self.size += len(raw)
        return True


def _read_proc(path: Path) -> bytes:
    """Read only the small proc records needed by the direct-child gate."""
    with path.open('rb') as stream:
        raw = stream.read(4097)
    if not raw or len(raw) > 4096:
        raise ValueError('invalid proc record size')
    return raw


def _stat_identity(raw: bytes, pid: int) -> tuple[int, int]:
    """Parse parent PID and field 22 even when comm contains parentheses."""
    prefix, sep, rest = raw.rpartition(b') ')
    fields = rest.split()
    if (not sep or not prefix.startswith(f'{pid} ('.encode('ascii'))
            or len(fields) < 20 or fields[0] not in
            (b'R', b'S', b'D', b'T', b't', b'I', b'W', b'P')
            or not fields[1].isdigit() or not fields[19].isdigit()):
        raise ValueError('invalid process identity')
    parent, ticks = int(fields[1]), int(fields[19])
    if ticks <= 0:
        raise ValueError('invalid process incarnation')
    return parent, ticks


def _identity(proc: subprocess.Popen) -> tuple:
    """Observe a live, direct child and the current worker incarnation."""
    worker = os.getpid()
    boot = _read_proc(Path('/proc/sys/kernel/random/boot_id')).strip()
    if not re.fullmatch(rb'[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}', boot):
        raise ValueError('invalid boot identity')
    _, worker_ticks = _stat_identity(_read_proc(Path('/proc/self/stat')), worker)
    parent, child_ticks = _stat_identity(
        _read_proc(Path(f'/proc/{proc.pid}/stat')), proc.pid)
    if parent != worker or child_ticks < worker_ticks or proc.poll() is not None:
        raise ValueError('not the live direct child')
    return boot, worker, worker_ticks, proc.pid, child_ticks


def _release_fixture(proc: subprocess.Popen, deadline: float) -> None:
    """Release fixed code only after two equal process observations."""
    first = _identity(proc)
    if first != _identity(proc):
        raise ValueError('changed process incarnation')
    _remaining(deadline)
    proc.stdin.write(b'G')
    proc.stdin.close()


def _remaining(deadline: float) -> float:
    """Refuse a late result, including after EOF on both pipes."""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    return remaining


def _drain(proc: subprocess.Popen, streams: dict[str, Stream],
           deadline: float, cancel: bool) -> str:
    """Multiplex both pipes without starving either or buffering raw output."""
    with selectors.DefaultSelector() as selector:
        for name in streams:
            pipe = getattr(proc, name)
            os.set_blocking(pipe.fileno(), False)
            selector.register(pipe, selectors.EVENT_READ, name)
        while selector.get_map():
            events = selector.select(_remaining(deadline))
            for key, _ in events:
                _remaining(deadline)
                stream = streams[key.data]
                try:
                    raw = os.read(key.fd, min(CHUNK, MAX_STREAM - stream.size + 1))
                except BlockingIOError:
                    continue
                if not raw:
                    selector.unregister(key.fileobj)
                elif not stream.append(raw):
                    return key.data + '-overflow'
                elif cancel:
                    return 'cancelled'
    try:
        code = proc.wait(timeout=_remaining(deadline))
        _remaining(deadline)
    except (TimeoutError, subprocess.TimeoutExpired):
        return 'exit-timeout'
    return 'complete' if code == 0 else 'nonzero'


def _reap(proc: subprocess.Popen) -> bool:
    """Reap only this fixed direct child; never signal another scope."""
    try:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=2)
        return True
    except (OSError, subprocess.TimeoutExpired):
        return False
    finally:
        for name in ('stdin', 'stdout', 'stderr'):
            pipe = getattr(proc, name)
            if pipe is not None:
                try:
                    pipe.close()
                except OSError:
                    pass



def _expected_streams(case: str) -> tuple[bytes, bytes]:
    """Define independent expected bytes for complete or accepted prefixes."""
    if case == 'normal':
        return b'fixture-out', b'fixture-err'
    if case == 'nonzero':
        return b'', b'fixture-error'
    if case == 'dual-limit':
        return b'o' * MAX_STREAM, b'e' * MAX_STREAM
    if case == 'stdout-overflow':
        return b'o' * MAX_STREAM, b''
    if case == 'stderr-overflow':
        return b'', b'e' * MAX_STREAM
    return b'ready', b''


def _fixture_pass(case: str, state: str, streams: dict[str, Stream],
                  code: int | None) -> bool:
    """Require exact expected byte digests and exit, not only a state label."""
    expected_code = 7 if case == 'nonzero' else (
        0 if case in ('normal', 'dual-limit') else -9)
    if state != EXPECTED[case] or code != expected_code:
        return False
    return all(streams[name].size == len(raw) and
               streams[name].hasher.digest() == hashlib.sha256(raw).digest()
               for name, raw in zip(('stdout', 'stderr'), _expected_streams(case)))


def _report(case: str, state: str, streams: dict[str, Stream],
            reaped: bool, code: int | None, identity_match: bool) -> dict:
    """Expose complete stream digests only after EOF and direct-child reap."""
    complete = identity_match and reaped and state in ('complete', 'nonzero')
    expected = identity_match and reaped and _fixture_pass(
        case, state, streams, code)
    result = dict(case=case, state=state, direct_child_reaped=reaped,
                  direct_child_identity_match=identity_match,
                  exit_code=code if reaped else None, capture_complete=complete,
                  fixture_pass=expected,
                  containment_verified=False, native_verified=False,
                  execution_allowed=False, publication_allowed=False,
                  resource_release_allowed=False)
    for name, stream in streams.items():
        result[name + '_bytes'] = stream.size
        result[name + '_sha256'] = stream.hasher.hexdigest() if complete else None
    return result


def exercise(case: str) -> dict:
    """Run one built-in non-forking Python fixture, not a QA executable."""
    if type(case) is not str or case not in CASES:
        raise ValueError('unknown fixture')
    streams = {name: Stream() for name in ('stdout', 'stderr')}
    deadline = time.monotonic() + (0.5 if 'timeout' in case else 5)
    proc = None
    state, reaped, identity_match = 'unavailable', False, False
    try:
        proc = subprocess.Popen(
            [sys.executable, '-I', '-S', '-c',
             'import os, sys, time\n'
             "if sys.stdin.buffer.read(1) != b'G': sys.exit(99)\n" + FIXTURES[case]],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, close_fds=True, env={'LC_ALL': 'C'})
        _release_fixture(proc, deadline)
        identity_match = True
        state = _drain(proc, streams, deadline, case == 'cancel')
    except (TimeoutError, subprocess.TimeoutExpired):
        state = 'timeout'
    except (OSError, ValueError):
        state = 'unavailable'
    finally:
        if proc is not None:
            reaped = _reap(proc)
    return _report(case, state, streams, reaped,
                   proc.returncode if proc is not None else None, identity_match)


def main() -> int:
    """Run a fixed fixture or the complete bounded synthetic suite."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case', choices=(*CASES, 'all'))
    args = parser.parse_args()
    results = [exercise(case) for case in
               (CASES if args.case == 'all' else (args.case,))]
    passed = all(row['fixture_pass'] for row in results)
    print(json.dumps({'fixture_pass': passed, 'containment_verified': False,
                      'execution_allowed': False, 'results': results}, sort_keys=True))
    return 0 if passed else 2


if __name__ == '__main__':
    raise SystemExit(main())
