"""Minimal Proxmox command adapter used by the virtual NVMe engine.

This module intentionally exposes no storage mutation methods. The only storage
command allowed here is ``pvesm path`` because the plugin must resolve an
already existing PVE volume to the path QEMU needs.
"""

from __future__ import annotations

import datetime as dt
import fcntl
import json
import re
import os
import stat
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Callable

from .command_capture import CaptureError, CleanupUncertain, run


class VirtualNvmeError(RuntimeError):
    """Raised when a safe virtual NVMe operation cannot be completed."""


class MutationOutcomeUnknown(VirtualNvmeError):
    """A submitted VM configuration command has no qualified outcome."""

    def __init__(self, *, cleanup_unverified: bool = False):
        super().__init__("VM configuration outcome unknown; do not replay; "
                         "inspect native VM state and retained backup")
        self.cleanup_unverified = cleanup_unverified


Runner = Callable[[list[str]], str]
QEMU_CONFIG_ROOT = Path("/etc/pve/qemu-server")
QEMU_RUN_ROOT = Path("/run/qemu-server")
RECOVERY_ROOT = Path("/etc/pve/priv")
RECOVERY_MARKERS = RECOVERY_ROOT / "pve-toolkit/virtual-nvme-operations"
# The API worker names its own operation here (PVE::VirtualNVMe::Recovery).
OPERATION_ENV = "PVE_TOOLKIT_VNVME_OPERATION"
MAX_MARKER_BYTES = 65536


class ProxmoxClient:
    """Run the small, whitelisted command set needed by the plugin."""

    def __init__(self, runner: Runner | None = None, dry_run: bool = False):
        self.runner = runner or self._run
        self.dry_run = dry_run

    def qm_config(self, vmid: str) -> dict[str, str]:
        """Return ``qm config`` as a key/value mapping."""
        return _parse_config(self.runner(["qm", "config", str(vmid), "--current"]))

    def assert_no_pending(self, vmid: str) -> None:
        """Every engine write uses current args; refuse pending changes before writing."""
        output = self.runner(["qm", "pending", str(vmid)])
        for line in output.splitlines():
            # PVE GuestHelpers::format_pending uses cur/new/del prefixes.
            if line.lstrip().startswith(('new ', 'del ')):
                raise VirtualNvmeError(f"VM {vmid} has pending changes; apply or discard them before Virtual NVMe changes")

            if line.strip() and not line.lstrip().startswith('cur '):
                raise VirtualNvmeError('Unrecognized qm pending response; changes refused')

    def qm_status(self, vmid: str) -> str:
        """Return the VM state reported by ``qm status``."""
        output = self.runner(["qm", "status", str(vmid)])
        fields = output.split()
        return fields[-1] if fields else "unknown"

    def qm_config_fast(self, vmid: str) -> dict[str, str]:
        """Read current pmxcfs config directly, falling back to ``qm config``."""
        path = QEMU_CONFIG_ROOT / f"{vmid}.conf"
        try:
            return _parse_config(path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            return self.qm_config(vmid)

    def qm_status_fast(self, vmid: str) -> str:
        """Return display-only run state without spawning ``qm`` when possible."""
        if not (QEMU_CONFIG_ROOT / f"{vmid}.conf").exists():
            return self.qm_status(vmid)
        path = QEMU_RUN_ROOT / f"{vmid}.pid"
        try:
            pid = int(path.read_text().strip())
            os.kill(pid, 0)
            return "running"
        except FileNotFoundError:
            return "stopped"
        except (OSError, ValueError):
            return self.qm_status(vmid)

    def qm_exists(self, vmid: str) -> bool:
        """Return True when a QEMU VM exists."""
        try:
            self.qm_status(vmid)
            return True
        except VirtualNvmeError:
            return False

    def qm_args(self, vmid: str) -> str:
        """Return the VM's custom QEMU args string."""
        return self.qm_config(vmid).get("args", "")

    def pvesm_path(self, volid: str) -> str:
        """Resolve an existing PVE volume without changing storage state."""
        return self.runner(["pvesm", "path", volid]).strip()

    def pvesm_type(self, storage: str) -> str:
        """Return the configured Proxmox storage type without mutating it."""
        output = self.runner(["pvesm", "status", "--storage", storage])
        for line in output.splitlines()[1:]:
            fields = line.split()
            if fields and fields[0] == storage and len(fields) > 1:
                return fields[1]
        raise VirtualNvmeError(f"Storage {storage} was not found in pvesm status")

    def set_args_guarded(self, vmid: str, old_args: str, new_args: str) -> str:
        """Update args after a per-VM lock and concurrent-change check."""
        _validate_vmid(vmid)
        with _vm_lock(vmid):
            assert_recovery_clear(vmid)
            self.assert_no_pending(vmid)
            try:
                config = json.loads(self.runner(['pvesh', 'get', '/nodes/localhost/qemu/'+str(vmid)+'/config',
                                                 '--current', '1', '--output-format', 'json']))
            except (ValueError, TypeError) as exc:
                raise VirtualNvmeError('Invalid VM configuration response; changes refused') from exc
            digest = config.get('digest') if isinstance(config, dict) else None
            if not isinstance(digest, str) or not re.fullmatch(r'[a-fA-F0-9]{40}', digest):
                raise VirtualNvmeError('VM configuration digest is unavailable; changes refused')
            # Recheck after capturing digest: native writes after this point fail
            # qm set's digest comparison under PVE's own configuration lock.
            self.assert_no_pending(vmid)
            current = config.get('args', '')
            if current != old_args:
                raise VirtualNvmeError(
                    f"VM {vmid} args changed during processing; retry the operation"
                )
            assert_recovery_clear(vmid)
            backup = self._backup_config(vmid)
            if not self.dry_run:
                self._set_args(vmid, new_args, digest)
            return backup

    def _set_args(self, vmid: str, args: str, digest: str) -> None:
        """Set or remove the custom args option through ``qm set``."""
        assert_recovery_clear(vmid)
        if args:
            self.runner(["qm", "set", str(vmid), "--args", args, "--digest", digest])
        else:
            self.runner(["qm", "set", str(vmid), "--delete", "args", "--digest", digest])

    def _backup_config(self, vmid: str) -> str:
        """Write a pre-change VM configuration backup."""
        stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
        path = Path(f"/var/lib/pve-toolkit-vnvme/config-backups/virtual-nvme-vm-{vmid}-{stamp}-{uuid.uuid4().hex}.conf")
        if self.dry_run:
            return str(path)
        try:
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            os.chmod(path.parent, 0o700)
            data = self.runner(["qm", "config", str(vmid), "--current"])
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(data.rstrip() + "\n")
            return str(path)
        except OSError:
            return ""

    @staticmethod
    def _run(command: list[str]) -> str:
        """Execute one whitelisted command without shell interpretation."""
        mutation = command[:2] == ["qm", "set"]
        try:
            result = run(command, timeout=60)
        except (OSError, CaptureError) as exc:
            if mutation:
                raise MutationOutcomeUnknown(
                    cleanup_unverified=isinstance(exc, CleanupUncertain)
                ) from exc
            detail = "cleanup unverified" if isinstance(exc, CleanupUncertain) else str(exc)
            raise VirtualNvmeError(f"Read-only command unavailable: {detail}") from exc
        if result.returncode:
            if mutation:
                raise MutationOutcomeUnknown()
            raise VirtualNvmeError(f"Read-only command failed ({result.returncode})")
        return result.stdout.strip()


def _validate_vmid(vmid: str) -> None:
    """Reject unsafe VM identifiers before constructing any path."""
    if not isinstance(vmid, str) or not re.fullmatch(r"[1-9][0-9]{0,8}", vmid):
        raise VirtualNvmeError("Invalid VM ID; changes refused")


def _is_own_operation(marker: Path) -> bool:
    """Return True if the marker belongs to the worker that started this command."""
    own = os.environ.get(OPERATION_ENV)
    if not own:
        return False
    fd = os.open(marker, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        raw = stream.read(MAX_MARKER_BYTES + 1)
    try:
        record = json.loads(raw) if len(raw) <= MAX_MARKER_BYTES else None
    except ValueError:
        return False
    return isinstance(record, dict) and record.get("operation_id") == own


def assert_recovery_clear(vmid: str) -> None:
    """Observe the scoped marker without granting recovery release authority."""
    _validate_vmid(vmid)
    try:
        for path in (RECOVERY_ROOT.parent, RECOVERY_ROOT):
            if not stat.S_ISDIR(path.lstat().st_mode):
                raise VirtualNvmeError("Required cluster directory unavailable")
        for path in (RECOVERY_MARKERS.parent, RECOVERY_MARKERS):
            try:
                info = path.lstat()
            except FileNotFoundError:
                return
            if not stat.S_ISDIR(info.st_mode):
                raise VirtualNvmeError("Unsafe recovery marker directory")
        marker = RECOVERY_MARKERS / f"{vmid}.json"
        try:
            marker.lstat()
        except FileNotFoundError:
            return
        if _is_own_operation(marker):
            return
    except OSError as exc:
        raise VirtualNvmeError("Recovery marker state unavailable") from exc
    raise VirtualNvmeError("Virtual NVMe recovery marker retained; changes refused")


@contextmanager
def _vm_lock(vmid: str):
    """Serialize plugin mutations for one VM without a global lock."""
    _validate_vmid(vmid)
    lock_dir = Path("/run/lock")
    lock_dir.mkdir(parents=True, exist_ok=True)
    path = lock_dir / f"pve-virtual-nvme-{vmid}.lock"
    with path.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _parse_config(text: str) -> dict[str, str]:
    """Parse the stable colon-separated ``qm config`` output."""
    result: dict[str, str] = {}
    for line in text.splitlines():
        if line.lstrip().startswith("["):
            break
        if ": " not in line:
            continue
        key, value = line.split(": ", 1)
        result[key.strip()] = value.strip()
    return result
