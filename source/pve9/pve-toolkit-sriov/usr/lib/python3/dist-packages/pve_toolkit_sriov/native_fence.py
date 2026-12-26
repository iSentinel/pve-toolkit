"""Use native local QEMU config flock paths; never edit VM config or lock fields."""
import os
import stat
import time
from contextlib import contextmanager
from pathlib import Path
from .writer_lock import _open_lock, _acquire

class FenceError(RuntimeError):
    """Native lock identity/availability cannot be proved."""


LOCK_DIR = Path("/var/lock/qemu-server")
# Proxmox VE creates these files itself with mode 0644. Reading by others is
# normal; only a file that others may write is refused.
NATIVE_REFUSED_MODE = 0o022


@contextmanager
def native_vm_fence(vmids, *, timeout=5):
    if not isinstance(vmids, list) or any(type(v) is not int or v < 1 or v > 999999999 for v in vmids) or len(set(vmids)) != len(vmids):
        raise FenceError("Native VM fence scope is invalid")
    handles = []
    deadline = time.monotonic() + timeout
    try:
        for vmid in sorted(vmids):
            fd = _open_lock(LOCK_DIR / f"lock-{vmid}.conf",
                            refused_mode=NATIVE_REFUSED_MODE)
            handles.append((LOCK_DIR / f"lock-{vmid}.conf", fd, os.fstat(fd)))
            _acquire(fd, deadline)
        yield Fence(handles)
    finally:
        for _, fd, _ in reversed(handles):
            os.close(fd)


class Fence:
    def __init__(self, handles):
        self.handles = handles

    def check(self):
        for path, fd, original in self.handles:
            try:
                named = path.lstat()
                current = os.fstat(fd)
            except OSError as exc:
                raise FenceError("Native VM config lock unavailable; restore stopped") from exc
            if not stat.S_ISREG(named.st_mode) or named.st_nlink != 1 or (named.st_dev, named.st_ino) != (original.st_dev, original.st_ino) or (current.st_dev, current.st_ino) != (named.st_dev, named.st_ino):
                raise FenceError("Native VM config lock changed; restore stopped")
