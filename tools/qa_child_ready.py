"""Exercise a fixed local child readiness barrier; never admit native QA."""
from __future__ import annotations

import os
import selectors
import subprocess
import sys
import time
from pathlib import Path

from qa_native_identity import _file_identity, _inode, _read
from qa_runtime_dependencies import MAX_BYTES, MAX_MAPS, _hash_file, mapped_files
from qa_synthetic_runner import _identity, _reap, _remaining

# Readiness is emitted only after these fixed imports finish. No user code.
CHILD = "import os, sys, time\nos.write(1, b'R')\n" \
        "if os.read(0, 1) != b'G': sys.exit(99)\nos.write(1, b'D')\n"
BUDGET = 5.0


def _byte(proc: subprocess.Popen, expected: bytes, deadline: float) -> None:
    """Require one exact protocol byte, not EOF, extra bytes or a late reply."""
    with selectors.DefaultSelector() as selector:
        selector.register(proc.stdout, selectors.EVENT_READ)
        if not selector.select(_remaining(deadline)):
            raise TimeoutError('barrier deadline')
        if os.read(proc.stdout.fileno(), 2) != expected:
            raise ValueError('barrier protocol')
    _remaining(deadline)



def _eof(proc: subprocess.Popen, deadline: float) -> None:
    """Require EOF within budget even if an unexpected writer holds the pipe."""
    fd = proc.stdout.fileno()
    os.set_blocking(fd, False)
    with selectors.DefaultSelector() as selector:
        selector.register(fd, selectors.EVENT_READ)
        if not selector.select(_remaining(deadline)):
            raise TimeoutError('EOF deadline')
        if os.read(fd, 1):
            raise ValueError('extra output')
    _remaining(deadline)

def _scope(root: Path) -> tuple:
    """Compare visible root and namespace identity before resolving map paths."""
    return tuple(_inode(os.stat(root / name)) for name in
                 ('root', 'ns/mnt', 'ns/cgroup'))


def _sample(proc: subprocess.Popen, deadline: float) -> tuple:
    """Corroborate a live child executable and bounded mapped-file claims."""
    root = Path(f'/proc/{proc.pid}')
    identity = _identity(proc)
    scope = _scope(root)
    if scope != _scope(Path('/proc/self')):
        raise ValueError('child scope differs')
    exe = _file_identity(os.stat(root / 'exe'))
    if exe != _file_identity(os.stat('/proc/self/exe')):
        raise ValueError('child executable differs')
    maps = mapped_files(_read(root / 'maps', MAX_MAPS))
    if exe[:2] not in maps.values():
        raise ValueError('executable not mapped')
    remaining, rows = MAX_BYTES, []
    for name, mapped in sorted(maps.items()):
        _remaining(deadline)
        file_id, size, pin = _hash_file(name, mapped, remaining)
        remaining -= size
        rows.append((name, file_id, pin))
    if (identity != _identity(proc) or scope != _scope(root)
            or scope != _scope(Path('/proc/self'))
            or exe != _file_identity(os.stat(root / 'exe'))
            or maps != mapped_files(_read(root / 'maps', MAX_MAPS))):
        raise ValueError('child observation drift')
    _remaining(deadline)
    return identity, scope, exe, tuple(rows)


def _gate(proc: subprocess.Popen, deadline: float) -> int:
    """Release the fixed child only after ready and two matching observations."""
    _byte(proc, b'R', deadline)
    first = _sample(proc, deadline)
    if first != _sample(proc, deadline) or proc.poll() is not None:
        raise ValueError('child observation mismatch')
    _remaining(deadline)
    if os.write(proc.stdin.fileno(), b'G') != 1:
        raise OSError('short release')
    proc.stdin.close()
    return len(first[-1])


def exercise() -> dict:
    """Run one immutable non-forking fixture and redact all raw observations."""
    deadline = time.monotonic() + BUDGET
    proc = None
    state, count, reaped = 'unavailable-held', 0, False
    try:
        proc = subprocess.Popen(
            [sys.executable, '-I', '-S', '-B', '-c', CHILD],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, close_fds=True, env={'LC_ALL': 'C'})
        count = _gate(proc, deadline)
        _byte(proc, b'D', deadline)
        if proc.wait(timeout=_remaining(deadline)) != 0:
            raise ValueError('unexpected exit')
        _eof(proc, deadline)
        state = 'local-ready-match-held'
    except (TimeoutError, subprocess.TimeoutExpired):
        state = 'deadline-held'
    except (OSError, ValueError, OverflowError):
        pass
    finally:
        if proc is not None:
            reaped = _reap(proc)
    if proc is not None and not reaped:
        state = 'cleanup-uncertain-held'
    return dict(state=state, observed_mapped_files=count if state ==
                'local-ready-match-held' else 0, direct_child_reaped=reaped,
                provenance_verified=False, dependency_closure_verified=False,
                native_verified=False, execution_allowed=False,
                release_allowed=False, publication_allowed=False)
