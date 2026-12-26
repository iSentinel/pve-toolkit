"""Reentrant, bounded node lock for cooperating Suite writers and stage authority."""
import fcntl
import os
import stat
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from pathlib import Path

LOCK_PATH = Path("/run/lock/pve-toolkit-sriov-vm-vf.lock")
PUBLICATION_MARKER = Path("/var/lib/pve-toolkit-sriov/job-publication.pending")
RETAINED_MESSAGE = (
    "SR-IOV publication requires independent review. "
    "Run 'pve-toolkit-sriovctl recovery' as root on this node."
)
_MUTEX = threading.RLock()
_LOCAL = threading.local()
_GUARD = ContextVar("sriov_write_guard", default=None)


class ChangeRefused(RuntimeError):
    """Another change is running or an unfinished one needs a review."""


def _open_lock(path, *, refused_mode=0o077):
    """Open a private regular lock file; refuse any of the given mode bits."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.geteuid() or info.st_mode & refused_mode:
        os.close(fd)
        raise RuntimeError("Unsafe SR-IOV/native lock file")
    return fd


def _acquire(fd, deadline):
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError as exc:
            if time.monotonic() >= deadline:
                raise ChangeRefused("SR-IOV/native writer is busy; no mutation was started") from exc
            time.sleep(0.05)


@contextmanager
def mutation_lock(path=None, *, timeout=30, allow_retained=False):
    """One lock path per node, reentrant within a thread, never inherited by exec.

    Only the reviewed release of a retained marker sets ``allow_retained``.
    """
    path = Path(path or LOCK_PATH)
    deadline = time.monotonic() + timeout
    if not _MUTEX.acquire(timeout=max(0, timeout)):
        raise ChangeRefused("SR-IOV writer is busy; retry after the current task")
    fd = None
    try:
        held = getattr(_LOCAL, "held", {})
        key = (os.getpid(), str(path))
        if key in held:
            yield
            return
        fd = _open_lock(path)
        _acquire(fd, deadline)
        if path == LOCK_PATH and not allow_retained:
            require_clear_publication(PUBLICATION_MARKER)
        held[key] = True
        _LOCAL.held = held
        try:
            yield
        finally:
            held.pop(key, None)
    finally:
        if fd is not None:
            os.close(fd)
        _MUTEX.release()


def require_default_lock_held() -> None:
    """Require the current process and thread to own the default lock."""
    held = getattr(_LOCAL, "held", {})
    if (os.getpid(), str(LOCK_PATH)) not in held:
        raise RuntimeError("SR-IOV default writer lock is not held")


def require_clear_publication(path: Path) -> None:
    """Treat every retained publication marker as a fail-closed barrier."""
    try:
        path.lstat()
    except FileNotFoundError:
        return
    except OSError as exc:
        raise RuntimeError("SR-IOV publication marker unavailable") from exc
    raise ChangeRefused(RETAINED_MESSAGE)


def mutating(function):
    @wraps(function)
    def locked(*args, **kwargs):
        with mutation_lock():
            return function(*args, **kwargs)
    return locked


@contextmanager
def execution_scope(guard):
    token = _GUARD.set(guard)
    try:
        yield
    finally:
        _GUARD.reset(token)


def guard_write():
    guard = _GUARD.get()
    if guard is not None:
        guard()


def require_execution_scope() -> None:
    """Refuse a direct repair without a cooperating API authorization scope."""
    require_default_lock_held()
    if _GUARD.get() is None:
        raise RuntimeError("SR-IOV repair requires an admitted execution scope")
    guard_write()
