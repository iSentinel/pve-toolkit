"""Small configuration snapshot/rollback layer for privileged mutations."""

from .writer_lock import mutating

import json
import ctypes
import hashlib
import os
import stat
import time
from contextlib import nullcontext
import shutil
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .system import atomic_write

BACKUP_DIR = Path('/var/lib/pve-toolkit-sriov/backups')
CONFIG_DIR = Path('/etc/pve-toolkit-sriov')
MODULES_FILE = Path('/etc/modules')
BOOT_FILES = [
    Path('/etc/default/grub'),
    Path('/etc/kernel/cmdline'),
    Path('/etc/modules'),
]


@mutating
def create_snapshot(reason: str, actor: str = '') -> dict:
    """Publish a bounded, verified configuration snapshot before mutation."""
    if not isinstance(reason, str) or not isinstance(actor, str):
        raise ValueError('Invalid snapshot metadata.')
    backup_id = _stamp() + '-' + uuid.uuid4().hex[:8]
    meta = {'id': backup_id, 'created_at': _now(), 'reason': reason,
            'actor': actor, 'files': []}
    _metadata_bytes(meta)
    parent = _prepare_backup_store()
    try:
        entries = _entries(parent, ScanBudget(MAX_BACKUP_ENTRIES,
                                              MAX_BACKUP_BYTES))
        if len(entries) >= MAX_BACKUP_ENTRIES:
            raise ValueError('Backup inventory capacity reached.')
        root = Path(tempfile.mkdtemp(prefix='snapshot-pending-', dir=BACKUP_DIR))
        os.fsync(parent)
        _populate_snapshot(root, meta)
        target = _safe_root(backup_id)
        if os.path.lexists(target):
            raise ValueError('Snapshot identifier already exists.')
        os.rename(root.name, target.name, src_dir_fd=parent, dst_dir_fd=parent)
        os.fsync(parent)
        return meta
    finally:
        os.close(parent)


MAX_BACKUP_ENTRIES = 200
MAX_TREE_ENTRIES = 4096
MAX_TREE_DEPTH = 32
MAX_BACKUP_BYTES = 32 * 1024 * 1024
MAX_METADATA_BYTES = 64 * 1024
SCAN_SECONDS = 2.0


class ScanBudget:
    """Shared cooperative deadline and aggregate observation budget."""

    def __init__(self, entries: int, size: int):
        self.entries = entries
        self.remaining = size
        self.deadline = time.monotonic() + SCAN_SECONDS

    def check(self) -> None:
        """Reject overdue observations, including after a read."""
        if time.monotonic() >= self.deadline:
            raise ValueError('Backup observation deadline exceeded.')

    def entry(self) -> None:
        """Count every directory entry, not only regular files."""
        self.check()
        if self.entries <= 0:
            raise ValueError('Backup observation entry limit exceeded.')
        self.entries -= 1

    def charge(self, size: int) -> None:
        """Account for bytes actually read across all files."""
        self.check()
        if size > self.remaining:
            raise ValueError('Backup observation byte limit exceeded.')
        self.remaining -= size


def _identity(info: os.stat_result) -> tuple:
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid,
            info.st_gid, info.st_nlink, info.st_size, info.st_mtime_ns,
            info.st_ctime_ns)


def _verify_entry(fd: int, before: os.stat_result, name, parent) -> None:
    """Reject changes to the opened inode or replacement of its name."""
    if (_identity(os.fstat(fd)) != _identity(before)
            or _identity(os.stat(name, dir_fd=parent, follow_symlinks=False))
            != _identity(before)):
        raise ValueError('Backup observation changed during reading.')


def _check_owner(info: os.stat_result) -> None:
    if info.st_uid != os.geteuid() or info.st_mode & 0o022:
        raise ValueError('Unsafe backup observation ownership or permissions.')


def _open_directory(name, parent=None) -> int:
    """Open a directory without following its final component."""
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                 | os.O_CLOEXEC, dir_fd=parent)
    try:
        _check_owner(os.fstat(fd))
        return fd
    except BaseException:
        os.close(fd)
        raise


def _read_observed(name, parent, budget: ScanBudget, *, metadata=False, sink=None):
    """Stream a regular file and verify its identity after reading."""
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                 | os.O_CLOEXEC, dir_fd=parent)
    try:
        before = os.fstat(fd)
        _check_owner(before)
        limit = min(budget.remaining, MAX_METADATA_BYTES if metadata
                    else MAX_BACKUP_BYTES)
        if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                or before.st_size > limit):
            raise ValueError('Unsafe or oversized backup observation file.')
        digest = hashlib.sha256()
        data = bytearray()
        count = 0
        while True:
            budget.check()
            chunk = os.read(fd, min(65536, limit - count + 1))
            if not chunk:
                break
            count += len(chunk)
            budget.charge(len(chunk))
            if count > limit:
                raise ValueError('Backup observation file limit exceeded.')
            digest.update(chunk)
            if metadata:
                data.extend(chunk)
            if sink is not None:
                _write_all(sink, chunk)
        _verify_entry(fd, before, name, parent)
        budget.check()
        if count != before.st_size:
            raise ValueError('Backup observation changed during reading.')
        return (bytes(data) if metadata else digest.hexdigest(),
                stat.S_IMODE(before.st_mode))
    finally:
        os.close(fd)


def _write_all(fd: int, data: bytes) -> None:
    """Handle partial writes to a private staging file."""
    remaining = memoryview(data)
    while remaining:
        count = os.write(fd, remaining)
        if count <= 0:
            raise OSError('Snapshot write made no progress.')
        remaining = remaining[count:]


def _copy_observed(name, parent, target: Path, budget: ScanBudget) -> tuple:
    """Copy the exact bytes verified by the bounded source descriptor."""
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                 | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        digest, mode = _read_observed(name, parent, budget, sink=fd)
        os.fchmod(fd, mode)
        os.fsync(fd)
        budget.check()
        return digest, mode
    finally:
        os.close(fd)


def _copy_tree(name, parent, target: Path, budget: ScanBudget, depth=0) -> None:
    """Copy a bounded tree without following links or special entries."""
    if depth > MAX_TREE_DEPTH:
        raise ValueError('Snapshot copy depth exceeded.')
    fd = _open_directory(name, parent)
    try:
        before = os.fstat(fd)
        target.mkdir(mode=0o700)
        for entry in _entries(fd, budget):
            info = os.stat(entry, dir_fd=fd, follow_symlinks=False)
            child = target / entry
            if stat.S_ISDIR(info.st_mode):
                _copy_tree(entry, fd, child, budget, depth + 1)
            elif stat.S_ISREG(info.st_mode):
                _copy_observed(entry, fd, child, budget)
            else:
                raise ValueError('Non-regular entry in snapshot source.')
        _verify_entry(fd, before, name, parent)
        target.chmod(stat.S_IMODE(before.st_mode))
        _sync_directory(target)
        budget.check()
    finally:
        os.close(fd)


def _sync_directory(path: Path) -> None:
    """Synchronize a verified directory without following a final link."""
    fd = _open_directory(path)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _prepare_backup_store() -> int:
    """Create the backup directory below the existing private state root."""
    parent = _open_directory(BACKUP_DIR.parent)
    try:
        try:
            os.mkdir(BACKUP_DIR.name, mode=0o700, dir_fd=parent)
        except FileExistsError:
            pass
        os.fsync(parent)
        return _open_directory(BACKUP_DIR.name, parent)
    finally:
        os.close(parent)


def _metadata_bytes(meta: dict) -> bytes:
    """Limit the serialized metadata before publication."""
    data = (json.dumps(meta, indent=2, allow_nan=False) + '\n').encode()
    if len(data) > MAX_METADATA_BYTES:
        raise ValueError('Snapshot metadata exceeds size limit.')
    return data


def _write_snapshot_metadata(root: Path, meta: dict) -> None:
    """Write the manifest to the private staging directory durably."""
    data = _metadata_bytes(meta)
    fd = os.open(root / 'metadata.json', os.O_WRONLY | os.O_CREAT
                 | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        _write_all(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    _sync_directory(root)


def _copy_snapshot_sources(root: Path, budget: ScanBudget) -> list:
    """Copy only fixed boot targets and the configuration tree."""
    copied = []
    if os.path.lexists(CONFIG_DIR):
        budget.entry()
        _copy_tree(CONFIG_DIR, None, root / 'etc-pve-toolkit-sriov', budget)
    for source in BOOT_FILES:
        budget.entry()
        if not os.path.lexists(source):
            continue
        target = root / 'boot-files' / source.relative_to('/')
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        _copy_observed(source, None, target, budget)
        parent = target.parent
        while parent != root:
            _sync_directory(parent)
            parent = parent.parent
        copied.append(str(source))
    return copied


def _staged_targets(root: Path, budget: ScanBudget) -> list:
    """Observe staged content in the same shape as the live inputs."""
    rows = []
    for source in BOOT_FILES:
        budget.entry()
        target = root / 'boot-files' / source.relative_to('/')
        try:
            digest, mode = _read_observed(target, None, budget)
        except FileNotFoundError:
            digest, mode = None, None
        rows.append((str(source), digest, mode))
    config = _fingerprint(root / 'etc-pve-toolkit-sriov', budget, optional=True)
    rows.append(('config', config))
    return rows


def _populate_snapshot(root: Path, meta: dict) -> None:
    """Validate staged bytes against a fresh bounded source observation."""
    meta['files'] = _copy_snapshot_sources(
        root, ScanBudget(MAX_TREE_ENTRIES, MAX_BACKUP_BYTES))
    budget = ScanBudget(MAX_TREE_ENTRIES, MAX_BACKUP_BYTES)
    staged = _staged_targets(root, budget)
    current = _current_targets(BOOT_FILES, True, budget)
    if staged != current:
        raise ValueError('Snapshot source changed during preparation.')
    rows = _fingerprint(root, ScanBudget(MAX_TREE_ENTRIES, MAX_BACKUP_BYTES))
    meta['content_sha256'] = _digest(rows)
    _write_snapshot_metadata(root, meta)


def _entries(fd: int, budget: ScanBudget) -> list[str]:
    """Bound the directory enumeration before sorting."""
    names = []
    with os.scandir(fd) as entries:
        for entry in entries:
            budget.entry()
            names.append(entry.name)
    budget.check()
    return sorted(names)


def _strict_pairs(pairs: list) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate backup metadata field.')
        result[key] = value
    return result


def _invalid_constant(value: str) -> None:
    raise ValueError('Invalid backup metadata constant.')


def _read_meta(fd: int, backup_id: str, budget: ScanBudget) -> dict:
    data, _ = _read_observed('metadata.json', fd, budget, metadata=True)
    try:
        meta = json.loads(data, object_pairs_hook=_strict_pairs,
                          parse_constant=_invalid_constant)
    except (UnicodeError, RecursionError) as exc:
        raise ValueError('Invalid backup metadata.') from exc
    budget.check()
    if (not isinstance(meta, dict) or meta.get('id') != backup_id
            or not all(isinstance(meta.get(k), str)
                       for k in ('created_at', 'reason', 'actor'))
            or not isinstance(meta.get('files'), list)
            or any(not isinstance(p, str) or p not in map(str, BOOT_FILES)
                   for p in meta['files'])):
        raise ValueError('Invalid backup metadata.')
    result = {key: meta[key] for key in ('id', 'created_at', 'reason', 'actor', 'files')}
    if 'content_sha256' in meta:
        digest = meta['content_sha256']
        if (not isinstance(digest, str) or len(digest) != 64
                or any(ch not in '0123456789abcdef' for ch in digest)):
            raise ValueError('Invalid snapshot content manifest.')
        result['content_sha256'] = digest
    return result


def list_snapshots(limit: int = 50) -> list[dict]:
    """Bound a complete inventory before returning the newest snapshots."""
    if type(limit) is not int or not 0 <= limit <= MAX_BACKUP_ENTRIES:
        raise ValueError('Invalid backup list limit.')
    budget = ScanBudget(MAX_BACKUP_ENTRIES, MAX_BACKUP_BYTES)
    try:
        fd = _open_directory(BACKUP_DIR)
    except FileNotFoundError:
        return []
    rows = []
    try:
        before = os.fstat(fd)
        for name in reversed(_entries(fd, budget)):
            if name == 'restore-intent.json' or name.startswith(
                    ('manual-recovery-', 'sriov-restore-', 'snapshot-pending-')):
                continue
            _safe_root(name)
            child = _open_directory(name, fd)
            try:
                observed = os.fstat(child)
                rows.append(_read_meta(child, name, budget))
                _verify_entry(child, observed, name, fd)
            finally:
                os.close(child)
        _verify_entry(fd, before, BACKUP_DIR, None)
        budget.check()
        return rows[:limit]
    finally:
        os.close(fd)


def _boot_observation(target: Path, parent=None) -> tuple:
    """Observe exact boot bytes and mode, or an absent target."""
    try:
        return _read_observed(target, parent, ScanBudget(
            MAX_TREE_ENTRIES, MAX_BACKUP_BYTES))
    except FileNotFoundError:
        return None, None


def _copy_boot_file(source: Path, target: Path, expected: tuple, *,
                    expected_current=None, on_replace=None) -> None:
    """Verify copied bytes before atomically replacing a boot target."""
    parent = _open_directory(target.parent)
    temporary = None
    try:
        fd, name = tempfile.mkstemp(prefix='.sriov-restore-', dir=target.parent)
        temporary = Path(name)
        try:
            observed = _read_observed(source, None, ScanBudget(
                MAX_TREE_ENTRIES, MAX_BACKUP_BYTES), sink=fd)
            if observed != expected:
                raise ValueError('Prepared boot source changed before replacement.')
            os.fchmod(fd, observed[1])
            os.fsync(fd)
        finally:
            os.close(fd)
        if (expected_current is not None
                and _boot_observation(target.name, parent) != expected_current):
            raise ValueError('Boot target differs from reviewed state.')
        os.replace(temporary.name, target.name, src_dir_fd=parent,
                   dst_dir_fd=parent)
        if on_replace is not None:
            on_replace()
        os.fsync(parent)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        os.close(parent)


def _tree_rows(fd: int, budget: ScanBudget, prefix='', depth=0) -> list:
    """Enumerate bounded tree content and directory modes, without links."""
    if depth > MAX_TREE_DEPTH:
        raise ValueError('Backup observation depth exceeded.')
    rows = []
    for name in _entries(fd, budget):
        relative = prefix + name
        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if stat.S_ISDIR(info.st_mode):
            child = _open_directory(name, fd)
            try:
                observed = os.fstat(child)
                rows.append((relative + '/', None, stat.S_IMODE(observed.st_mode)))
                rows.extend(_tree_rows(child, budget, relative + '/', depth + 1))
                _verify_entry(child, observed, name, fd)
            finally:
                os.close(child)
        elif stat.S_ISREG(info.st_mode):
            digest, mode = _read_observed(name, fd, budget)
            rows.append((relative, digest, mode))
        else:
            raise ValueError('Non-regular entry in backup observation.')
    budget.check()
    return rows


def _fingerprint(name, budget: ScanBudget, parent=None, *, optional=False):
    """Read a tree through directory descriptors with a shared budget."""
    try:
        fd = _open_directory(name, parent)
    except FileNotFoundError:
        if optional:
            return None
        raise
    try:
        before = os.fstat(fd)
        rows = _tree_rows(fd, budget)
        _verify_entry(fd, before, name, parent)
        return [('.', None, stat.S_IMODE(before.st_mode))] + sorted(rows)
    finally:
        os.close(fd)


def _snapshot_scope(snapshot: list) -> tuple[list, bool]:
    targets = []
    config_restore = False
    for name, digest, _ in snapshot:
        if name == 'etc-pve-toolkit-sriov/':
            config_restore = True
        if name.startswith('boot-files/') and digest is not None:
            target = Path('/') / name[len('boot-files/'):]
            if target not in BOOT_FILES:
                raise ValueError('Unsafe restore target.')
            targets.append(target)
    return targets, config_restore


def _current_targets(targets: list, config_restore: bool,
                     budget: ScanBudget) -> list:
    current = []
    for target in targets:
        budget.entry()
        try:
            digest, mode = _read_observed(target, None, budget)
        except FileNotFoundError:
            digest, mode = None, None
        current.append((str(target), digest, mode))
    if config_restore:
        current.append(('config', _fingerprint(CONFIG_DIR, budget, optional=True)))
    return current


def _digest(values: list) -> str:
    return hashlib.sha256(json.dumps(values, separators=(',', ':')).encode()).hexdigest()


def restore_plan(backup_id: str) -> dict:
    """Hash a bounded snapshot and current targets without exposing contents."""
    root = _safe_root(backup_id)
    budget = ScanBudget(MAX_TREE_ENTRIES, MAX_BACKUP_BYTES)
    parent = _open_directory(BACKUP_DIR)
    try:
        before = os.fstat(parent)
        child = _open_directory(root.name, parent)
        try:
            observed = os.fstat(child)
            meta = _read_meta(child, backup_id, budget)
            snapshot = [('.', None, stat.S_IMODE(observed.st_mode))]
            snapshot.extend(sorted(_tree_rows(child, budget)))
            _verify_entry(child, observed, root.name, parent)
        finally:
            os.close(child)
        _verify_entry(parent, before, BACKUP_DIR, None)
    finally:
        os.close(parent)
    if 'content_sha256' in meta:
        content = [row for row in snapshot if row[0] != 'metadata.json']
        if _digest(content) != meta['content_sha256']:
            raise ValueError('Snapshot content manifest mismatch.')
    boot_targets, config_restore = _snapshot_scope(snapshot)
    if sorted(meta['files']) != sorted(map(str, boot_targets)):
        raise ValueError('Backup metadata does not match observed boot files.')
    current = _current_targets(boot_targets, config_restore, budget)
    budget.check()
    return {'backup_id': backup_id, 'snapshot_sha256': _digest(snapshot),
            'current_sha256': _digest(current), 'files': [str(p) for p in boot_targets],
            'config_restore': config_restore, 'reboot_required': bool(boot_targets)}


def _copy_undo_targets(undo: Path, targets: list[Path], config: bool,
                       budget: ScanBudget) -> None:
    """Preserve current targets in bounded private recovery storage."""
    for index, target in enumerate(targets):
        budget.entry()
        if os.path.lexists(target):
            _copy_observed(target, None, undo / str(index), budget)
    if config and os.path.lexists(CONFIG_DIR):
        budget.entry()
        _copy_tree(CONFIG_DIR, None, undo / 'config', budget)
    _sync_directory(undo)


def _observe_undo(undo: Path, targets: list[Path], config: bool,
                  budget: ScanBudget) -> list:
    """Fingerprint the actual retained originals in plan order."""
    rows = []
    for index, target in enumerate(targets):
        budget.entry()
        try:
            digest, mode = _read_observed(undo / str(index), None, budget)
        except FileNotFoundError:
            digest, mode = None, None
        rows.append((str(target), digest, mode))
    if config:
        rows.append(('config', _fingerprint(undo / 'config', budget,
                                           optional=True)))
    return rows


def _prepare_restore(backup_id: str, confirmed: dict, undo: Path) -> tuple:
    """Stage the reviewed source and undo bytes before publishing intent."""
    source = undo / 'source'
    targets = [Path(name) for name in confirmed['files']]
    config = confirmed['config_restore']
    budget = ScanBudget(MAX_TREE_ENTRIES, MAX_BACKUP_BYTES)
    _copy_tree(_safe_root(backup_id), None, source, budget)
    _copy_undo_targets(undo, targets, config, budget)
    budget = ScanBudget(MAX_TREE_ENTRIES, MAX_BACKUP_BYTES)
    rows = _fingerprint(source, budget)
    current = _observe_undo(undo, targets, config, budget)
    if (_digest(rows) != confirmed['snapshot_sha256']
            or _digest(current) != confirmed['current_sha256']):
        raise ValueError('Prepared restore bytes differ from reviewed plan.')
    expected = {name: (digest, mode) for name, digest, mode in rows}
    boot_files = [(source / 'boot-files' / target.relative_to('/'), target,
                   expected['boot-files/' + str(target.relative_to('/'))])
                  for target in targets]
    originals = [(undo / str(index), target, tuple(current[index][1:]))
                 for index, target in enumerate(targets)]
    config_rows = current[-1][1] if config else None
    manifest = _recovery_manifest(backup_id, undo, confirmed, originals,
                                  config_rows)
    if config:
        prefix = 'etc-pve-toolkit-sriov/'
        config_source = [('.' if name == prefix else name[len(prefix):], digest, mode)
                         for name, digest, mode in rows if name.startswith(prefix)]
        manifest['config_source_sha256'] = _digest(config_source)
    atomic_write(undo / 'recovery-manifest.json',
                 _metadata_bytes(manifest).decode(), 0o600)
    _sync_directory(BACKUP_DIR)
    return source / 'etc-pve-toolkit-sriov', boot_files, originals, manifest


def _config_digest(path: Path):
    """Observe an optional configuration tree with a bounded budget."""
    rows = _fingerprint(path, ScanBudget(MAX_TREE_ENTRIES, MAX_BACKUP_BYTES),
                        optional=True)
    return _digest(rows) if rows is not None else None


def _rename_checked(source: Path, target: Path, flags: int) -> None:
    """Use Linux atomic exchange or no-replace; never fall back to deletion."""
    rename = ctypes.CDLL(None, use_errno=True).renameat2
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                       ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    src = _open_directory(source.parent)
    try:
        dst = _open_directory(target.parent)
        try:
            if rename(src, os.fsencode(source.name), dst,
                      os.fsencode(target.name), flags):
                error = ctypes.get_errno()
                raise OSError(error, os.strerror(error))
        finally:
            os.close(dst)
    finally:
        os.close(src)


class ConfigReplacement:
    """Retain both trees and exchange only independently verified content."""

    def __init__(self, source: Path, undo: Path, manifest: dict):
        self.before = manifest['config_sha256']
        self.after = manifest['config_source_sha256']
        self.root = CONFIG_DIR.parent / ('.' + CONFIG_DIR.name + '-' + undo.name)
        self.candidate = self.root / 'candidate'
        self.applied = False
        self.root.mkdir(mode=0o700)
        _sync_directory(self.root.parent)
        _copy_tree(source, None, self.candidate,
                   ScanBudget(MAX_TREE_ENTRIES, MAX_BACKUP_BYTES))
        _sync_directory(self.root)
        self._verify(self.candidate, self.after)

    @staticmethod
    def _verify(path: Path, expected) -> None:
        """Reject changed or missing trees before a mutation."""
        if _config_digest(path) != expected:
            raise ValueError('Configuration differs from reviewed state.')

    def apply(self) -> None:
        """Publish prepared content without removing the original tree."""
        self._verify(self.candidate, self.after)
        self._verify(CONFIG_DIR, self.before)
        _rename_checked(self.candidate, CONFIG_DIR, 2 if self.before else 1)
        self.applied = True
        _sync_directory(self.root)
        _sync_directory(CONFIG_DIR.parent)
        self._verify(CONFIG_DIR, self.after)
        self._verify(self.candidate, self.before)

    def rollback(self) -> None:
        """Restore only if both trees still match the expected transaction."""
        if not self.applied:
            return
        self._verify(CONFIG_DIR, self.after)
        self._verify(self.candidate, self.before)
        if self.before is None:
            _rename_checked(CONFIG_DIR, self.candidate, 1)
        else:
            _rename_checked(self.candidate, CONFIG_DIR, 2)
        _sync_directory(self.root)
        _sync_directory(CONFIG_DIR.parent)
        self._verify(CONFIG_DIR, self.before)
        self._verify(self.candidate, self.after)


def _recovery_manifest(backup_id: str, undo: Path, confirmed: dict,
                       originals: list, config_rows) -> dict:
    """Bind retained originals and staged source to the reviewed plan."""
    return {'backup_id': backup_id, 'undo': str(undo), 'created_at': _now(),
            'source_sha256': confirmed['snapshot_sha256'],
            'current_sha256': confirmed['current_sha256'],
            'config_target': str(CONFIG_DIR),
            'config_existed': config_rows is not None,
            'config_sha256': _digest(config_rows) if config_rows is not None else None,
            'files': [{'saved': copy.name, 'target': str(target),
                       'existed': digest is not None, 'sha256': digest, 'mode': mode}
                      for copy, target, (digest, mode) in originals]}


def _rollback_boot(copy: Path, target: Path, expected: tuple,
                   installed: tuple) -> None:
    """Do not overwrite a third-party change during rollback."""
    if expected[0] is not None:
        _copy_boot_file(copy, target, expected, expected_current=installed)
        return
    parent = _open_directory(target.parent)
    try:
        if _boot_observation(target.name, parent) != installed:
            raise ValueError('Boot target differs from installed state.')
        os.unlink(target.name, dir_fd=parent)
        os.fsync(parent)
    finally:
        os.close(parent)



def _read_recovery_manifest(name: str, parent: int, budget: ScanBudget) -> dict:
    """Read a bounded manifest without following links or accepting duplicates."""
    raw, mode = _read_observed(name, parent, budget, metadata=True)
    data = json.loads(raw, object_pairs_hook=_strict_pairs,
                      parse_constant=_invalid_constant)
    if mode != 0o600 or not isinstance(data, dict):
        raise ValueError('Invalid private recovery manifest.')
    return data


def _valid_digest(value) -> bool:
    """Check the exact lowercase SHA-256 representation."""
    return (isinstance(value, str) and len(value) == 64
            and all(ch in '0123456789abcdef' for ch in value))


def _manifest_scope(manifest: dict) -> tuple:
    """Constrain every retained path to the locally generated layout."""
    base = {'backup_id', 'undo', 'created_at', 'source_sha256',
            'current_sha256', 'config_target', 'config_existed',
            'config_sha256', 'files'}
    config = 'config_source_sha256' in manifest
    if config:
        base |= {'config_source_sha256', 'config_staging'}
    if (set(manifest) != base or manifest['config_target'] != str(CONFIG_DIR)
            or not isinstance(manifest['created_at'], str)
            or type(manifest['config_existed']) is not bool
            or not all(_valid_digest(manifest[k]) for k in
                       ('source_sha256', 'current_sha256'))):
        raise ValueError('Invalid recovery manifest scope.')
    _safe_root(manifest['backup_id'])
    undo = Path(manifest['undo'])
    suffix = undo.name.removeprefix('sriov-restore-')
    if (str(undo) != manifest['undo'] or undo.parent != BACKUP_DIR
            or not undo.name.startswith('sriov-restore-') or not suffix
            or len(suffix) > 128 or not all(c.isascii() and
                (c.isalnum() or c in '_-') for c in suffix)):
        raise ValueError('Invalid recovery undo location.')
    if config:
        staging = CONFIG_DIR.parent / ('.' + CONFIG_DIR.name + '-' + undo.name)
        if (manifest['config_staging'] != str(staging)
                or not _valid_digest(manifest['config_source_sha256'])):
            raise ValueError('Invalid recovery configuration staging.')
    elif manifest['config_existed']:
        raise ValueError('Unexpected recovery configuration scope.')
    before = manifest['config_sha256']
    if (_valid_digest(before) if manifest['config_existed'] else before is None) is not True:
        raise ValueError('Invalid recovery configuration fingerprint.')
    return undo, config


def _manifest_boot_targets(manifest: dict, source_rows: list) -> list:
    """Verify exact ordered boot targets and retained original descriptors."""
    targets, config = _snapshot_scope(source_rows)
    files = manifest['files']
    if (config != ('config_source_sha256' in manifest)
            or not isinstance(files, list) or len(files) != len(targets)
            or len(set(targets)) != len(targets)):
        raise ValueError('Invalid recovery file scope.')
    for index, (row, target) in enumerate(zip(files, targets)):
        if (not isinstance(row, dict) or set(row) !=
                {'saved', 'target', 'existed', 'sha256', 'mode'}
                or row['saved'] != str(index) or row['target'] != str(target)
                or type(row['existed']) is not bool):
            raise ValueError('Invalid recovery file descriptor.')
        digest, mode = row['sha256'], row['mode']
        if row['existed']:
            if not _valid_digest(digest) or type(mode) is not int or not 0 <= mode <= 0o7777:
                raise ValueError('Invalid recovery file fingerprint.')
        elif digest is not None or mode is not None:
            raise ValueError('Invalid absent recovery file.')
    return targets


def _recovery_originals(fd: int, targets: list, config: bool,
                        budget: ScanBudget) -> list:
    """Observe original bytes from the verified undo directory descriptor."""
    rows = []
    for index, target in enumerate(targets):
        budget.entry()
        try:
            digest, mode = _read_observed(str(index), fd, budget)
        except FileNotFoundError:
            digest, mode = None, None
        rows.append((str(target), digest, mode))
    if config:
        rows.append(('config', _fingerprint('config', budget, fd, optional=True)))
    return rows


def _recovery_evidence(fd: int, manifest: dict, config: bool,
                       budget: ScanBudget) -> tuple:
    """Verify retained source and originals against both manifest digests."""
    source = _fingerprint('source', budget, fd)
    if _digest(source) != manifest['source_sha256']:
        raise ValueError('Retained source mismatch.')
    targets = _manifest_boot_targets(manifest, source)
    originals = _recovery_originals(fd, targets, config, budget)
    if _digest(originals) != manifest['current_sha256']:
        raise ValueError('Retained originals mismatch.')
    expected = [(row['target'], row['sha256'], row['mode'])
                for row in manifest['files']]
    if originals[:len(targets)] != expected:
        raise ValueError('Original file descriptors mismatch.')
    indexed = {name: (digest, mode) for name, digest, mode in source}
    after = [(str(target), *indexed['boot-files/' + str(target.relative_to('/'))])
             for target in targets]
    if config:
        prefix = 'etc-pve-toolkit-sriov/'
        rows = [('.' if name == prefix else name[len(prefix):], digest, mode)
                for name, digest, mode in source if name.startswith(prefix)]
        old = originals[-1][1]
        if (_digest(rows) != manifest['config_source_sha256']
                or (_digest(old) if old is not None else None) != manifest['config_sha256']):
            raise ValueError('Configuration manifest mismatch.')
        after.append(('config', rows))
    return targets, originals, after


def _classify_recovery(current, before, after) -> str:
    """Classify content equality, not execution or boot success."""
    if current == before and current == after:
        return 'unchanged'
    if current == before:
        return 'before'
    if current == after:
        return 'after'
    return 'conflict'


def _observe_recovery_targets(undo: Path, manifest: dict, config: bool,
                              evidence: tuple, budget: ScanBudget) -> dict:
    """Compare live files and the displaced candidate without modifying them."""
    targets, before, after = evidence
    live = _current_targets(targets, config, budget)
    states = [_classify_recovery(a, b, c) for a, b, c in
              zip(live[:len(targets)], before, after)]
    if config:
        staging = CONFIG_DIR.parent / ('.' + CONFIG_DIR.name + '-' + undo.name)
        fd = _open_directory(staging)
        try:
            observed = os.fstat(fd)
            candidate = _fingerprint('candidate', budget, fd, optional=True)
            _verify_entry(fd, observed, staging, None)
        finally:
            os.close(fd)
        states.append(_classify_recovery(
            (live[-1][1], candidate), (before[-1][1], after[-1][1]),
            (after[-1][1], before[-1][1])))
    counts = {key: states.count(key) for key in
              ('before', 'after', 'unchanged', 'conflict')}
    state = ('conflict' if counts['conflict'] else 'mixed' if
             counts['before'] and counts['after'] else 'before' if
             counts['before'] else 'after' if counts['after'] else 'unchanged')
    return {'state': state, 'targets': counts, 'evidence_verified': True}


def _reconcile_manifest(parent: int, manifest: dict, budget: ScanBudget) -> dict:
    """Verify matching intent and undo manifest, then compare retained content."""
    undo, config = _manifest_scope(manifest)
    fd = _open_directory(undo.name, parent)
    try:
        observed = os.fstat(fd)
        if _read_recovery_manifest('recovery-manifest.json', fd, budget) != manifest:
            raise ValueError('Recovery manifest differs from intent.')
        evidence = _recovery_evidence(fd, manifest, config, budget)
        result = _observe_recovery_targets(undo, manifest, config, evidence, budget)
        _verify_entry(fd, observed, undo.name, parent)
        if _read_recovery_manifest('restore-intent.json', parent, budget) != manifest:
            raise ValueError('Recovery intent changed during observation.')
        budget.check()
        return result
    finally:
        os.close(fd)


def _transaction_record(manifest: dict) -> dict:
    """Bind lifecycle records to the exact private recovery manifest."""
    return {'schema': 'pve-toolkit/sriov-restore-transaction/1',
            'manifest_sha256': hashlib.sha256(json.dumps(
                manifest, sort_keys=True, separators=(',', ':'),
                allow_nan=False).encode()).hexdigest()}


def _publish_transaction(undo: Path, name: str, record: dict) -> None:
    """Publish an immutable private lifecycle record before advancing."""
    parent = _open_directory(undo)
    try:
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                     | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=parent)
        try:
            _write_all(fd, _metadata_bytes(record))
            os.fsync(fd)
        finally:
            os.close(fd)
        os.fsync(parent)
    finally:
        os.close(parent)


def _optional_record(name: str, parent: int, budget: ScanBudget):
    """Distinguish missing records from unsafe or invalid ones."""
    try:
        return _read_recovery_manifest(name, parent, budget)
    except FileNotFoundError:
        return None


def _transaction_state(name: str, parent: int, budget: ScanBudget) -> str:
    """Validate lifecycle evidence without interpreting legacy staging as done."""
    fd = _open_directory(name, parent)
    try:
        before = os.fstat(fd)
        start = _optional_record('transaction-start.json', fd, budget)
        done = _optional_record('transaction-completion.json', fd, budget)
        clean = _optional_record('transaction-cleanup.json', fd, budget)
        if start is None:
            if done is not None or clean is not None:
                raise ValueError('Transaction start missing.')
            return 'legacy-or-prepared'
        manifest = _read_recovery_manifest('recovery-manifest.json', fd, budget)
        undo, _ = _manifest_scope(manifest)
        if undo.name != name or start != _transaction_record(manifest):
            raise ValueError('Transaction manifest binding mismatch.')
        if done is None:
            if clean is not None:
                raise ValueError('Completion record missing.')
            return 'pending'
        outcome = done.get('outcome')
        if outcome not in ('restored', 'rolled-back') or done != dict(
                start, outcome=outcome):
            raise ValueError('Invalid transaction outcome.')
        if clean is None:
            return 'cleanup-unconfirmed'
        if clean != dict(done, intent_clear_confirmed=True):
            raise ValueError('Invalid transaction cleanup evidence.')
        return outcome
    finally:
        try:
            _verify_entry(fd, before, name, parent)
        finally:
            os.close(fd)


def transaction_completion_observation() -> dict:
    """Observe all retained transaction records within a shared metadata budget."""
    counts = dict.fromkeys(('legacy-or-prepared', 'pending',
                            'cleanup-unconfirmed', 'restored', 'rolled-back'), 0)
    result = {'state': 'unknown', 'counts': counts, 'release_allowed': False}
    budget = ScanBudget(MAX_BACKUP_ENTRIES, MAX_BACKUP_BYTES)
    try:
        parent = _open_directory(BACKUP_DIR)
    except FileNotFoundError:
        return dict(result, state='clear')
    except (OSError, ValueError):
        return result
    try:
        observed = os.fstat(parent)
        for name in _entries(parent, budget):
            if name.startswith('sriov-restore-'):
                counts[_transaction_state(name, parent, budget)] += 1
        _verify_entry(parent, observed, BACKUP_DIR, None)
        budget.check()
        return dict(result, state='held' if counts['pending'] or
                    counts['cleanup-unconfirmed'] else 'clear')
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return result
    finally:
        os.close(parent)


def _complete_restore(manifest: dict, outcome: str) -> None:
    """Verify final bytes, persist outcome, clear intent, then record cleanup."""
    expected = {'restored': 'after', 'rolled-back': 'before'}[outcome]
    undo, _ = _manifest_scope(manifest)
    budget = ScanBudget(MAX_TREE_ENTRIES, MAX_BACKUP_BYTES)
    parent = _open_directory(BACKUP_DIR)
    try:
        report = _reconcile_manifest(parent, manifest, budget)
        if report['state'] not in (expected, 'unchanged'):
            raise RuntimeError('Restore outcome evidence differs; intent retained.')
        fd = _open_directory(undo.name, parent)
        try:
            start = _read_recovery_manifest('transaction-start.json', fd, budget)
        finally:
            os.close(fd)
        if start != _transaction_record(manifest):
            raise ValueError('Transaction start binding mismatch.')
    finally:
        os.close(parent)
    done = dict(start, outcome=outcome)
    _publish_transaction(undo, 'transaction-completion.json', done)
    _clear_restore_intent(manifest)
    _publish_transaction(undo, 'transaction-cleanup.json',
                         dict(done, intent_clear_confirmed=True))


def recovery_manifest_observation() -> dict:
    """Report bounded read-only reconciliation; never authorize release."""
    result = {'schema': 'pve-toolkit/sriov-recovery-observation/1',
              'state': 'unknown', 'evidence_verified': False,
              'release_allowed': False, 'replay_allowed': False,
              'cleanup_allowed': False,
              'transaction_completion': transaction_completion_observation()}
    budget = ScanBudget(MAX_TREE_ENTRIES, MAX_BACKUP_BYTES)
    try:
        parent = _open_directory(BACKUP_DIR)
    except FileNotFoundError:
        return dict(result, state='no-intent-observed')
    except (OSError, ValueError):
        return result
    try:
        observed = os.fstat(parent)
        try:
            manifest = _read_recovery_manifest('restore-intent.json', parent, budget)
        except FileNotFoundError:
            return dict(result, state='no-intent-observed')
        report = _reconcile_manifest(parent, manifest, budget)
        _verify_entry(parent, observed, BACKUP_DIR, None)
        budget.check()
        return dict(result, **report)
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return result
    finally:
        os.close(parent)


def _clear_restore_intent(manifest: dict) -> None:
    """Retain undo and attempt to restore the barrier if clear is uncertain."""
    intent = BACKUP_DIR / 'restore-intent.json'
    try:
        intent.unlink()
        _sync_directory(BACKUP_DIR)
    except OSError as exc:
        try:
            atomic_write(intent, _metadata_bytes(manifest).decode(), 0o600)
        except Exception as retain_exc:
            raise RuntimeError('Restore intent clear and retention uncertain.') from retain_exc
        raise RuntimeError('Restore intent clear uncertain; retained for review.') from exc


@mutating
def restore_snapshot(backup_id: str, *, confirmed: dict, execution_guard=None) -> dict:
    """Preflight, restore and refresh; restore original state on any failure."""
    if not confirmed or restore_plan(backup_id) != confirmed:
        raise ValueError('Backup or current targets changed; review a new plan.')
    from .boot_config import _detect_bootloader, _refresh_command
    from .reboot_state import (mark_reboot_required, mark_manual_recovery,
                               marker_presence)
    from .system import run
    targets = [Path(name) for name in confirmed['files']]
    if any(target not in BOOT_FILES for target in targets):
        raise ValueError('Unsafe reviewed boot target.')
    refresh = []
    if targets:
        loader, *_ = _detect_bootloader()
        refresh = _refresh_command(loader)
        if not refresh or not shutil.which(refresh[0]):
            raise ValueError('Supported bootloader refresh command is unavailable; no files were changed.')
    modules_changed = MODULES_FILE in targets
    if modules_changed and not shutil.which('update-initramfs'):
        raise ValueError('update-initramfs is required to restore /etc/modules; no files were changed.')
    restored = [str(target) for target in targets]
    if (marker_presence(BACKUP_DIR / 'restore-intent.json') != 'absent'
            or transaction_completion_observation()['state'] != 'clear'):
        raise ValueError('Interrupted restore requires recovery acknowledgement first.')
    guard = execution_guard or (lambda: None)
    guard()
    parent = _open_directory(BACKUP_DIR)
    try:
        if len(_entries(parent, ScanBudget(MAX_BACKUP_ENTRIES,
                                          MAX_BACKUP_BYTES))) >= MAX_BACKUP_ENTRIES - 1:
            raise ValueError('Backup inventory capacity reached.')
    finally:
        os.close(parent)
    with nullcontext(tempfile.mkdtemp(prefix='sriov-restore-', dir=BACKUP_DIR)) as temporary:
        undo = Path(temporary)
        saved, boot_files, originals, manifest = _prepare_restore(
            backup_id, confirmed, undo)
        replacement = None
        if confirmed['config_restore']:
            replacement = ConfigReplacement(saved, undo, manifest)
            manifest['config_staging'] = str(replacement.root)
            atomic_write(undo / 'recovery-manifest.json',
                         _metadata_bytes(manifest).decode(), 0o600)
        if restore_plan(backup_id) != confirmed:
            raise ValueError('Backup or current targets changed during restore preparation.')
        _publish_transaction(undo, 'transaction-start.json',
                             _transaction_record(manifest))
        atomic_write(BACKUP_DIR / 'restore-intent.json',
                     _metadata_bytes(manifest).decode(), 0o600)
        def refresh_boot():
            if modules_changed:
                guard()
                run(['update-initramfs', '-u', '-k', 'all'], timeout=300)
            if refresh:
                guard()
                run(refresh, timeout=120)
        applied_boot = []
        try:
            guard()
            if replacement is not None:
                replacement.apply()
            for (source, target, expected), (copy, _, previous) in zip(
                    boot_files, originals, strict=True):
                guard()
                record = (copy, target, previous, expected)
                _copy_boot_file(source, target, expected,
                                expected_current=previous,
                                on_replace=lambda: applied_boot.append(record))
            guard()
            refresh_boot()
            if boot_files:
                mark_reboot_required('SR-IOV boot snapshot restored; reboot to activate it.', 'snapshot-restore')
        except Exception as exc:
            file_errors = []
            for copy, target, expected, installed in reversed(applied_boot):
                try:
                    _rollback_boot(copy, target, expected, installed)
                except Exception as rollback_exc:
                    file_errors.append("file not restored: " + str(target) + ": " + str(rollback_exc))
            if replacement is not None:
                try:
                    replacement.rollback()
                except Exception as rollback_exc:
                    file_errors.append("configuration not restored: " + str(CONFIG_DIR) + ": " + str(rollback_exc))
            errors = list(file_errors)
            if not file_errors:
                # Refresh each derived boot artifact independently after all source files are restored.
                commands = ([['update-initramfs', '-u', '-k', 'all']] if modules_changed else []) + ([refresh] if refresh else [])
                for command in commands:
                    try:
                        run(command, timeout=300 if command[0] == 'update-initramfs' else 120)
                    except Exception as rollback_exc:
                        errors.append("rollback refresh failed: " + command[0] + ": " + str(rollback_exc))
            else:
                errors.append("rollback refresh not performed: source files were not fully restored")
            detail = '; ' + '; '.join(errors) if errors else '; previous files restored'
            if errors:
                # Existing verified undo is already durable; never duplicate it.
                detail += '; original files retained at ' + str(undo)
                try:
                    mark_manual_recovery('SR-IOV restore failed: ' + str(exc) + detail)
                except Exception as marker_exc:
                    detail += '; manual recovery marker write failed: ' + str(marker_exc)
            if not errors:
                _complete_restore(manifest, 'rolled-back')
            raise RuntimeError('SR-IOV restore failed: ' + str(exc) + detail) from exc
    _complete_restore(manifest, 'restored')
    return {'backup_id': backup_id, 'restored': restored, 'reboot_required': bool(boot_files)}


def _safe_root(backup_id: str) -> Path:
    allowed = '0123456789T-Zabcdefghijklmnopqrstuvwxyz'
    if not isinstance(backup_id, str) or not backup_id or len(backup_id) > 128 or backup_id.startswith(('manual-recovery-', 'sriov-restore-', 'snapshot-pending-')) or any(ch not in allowed for ch in backup_id):
        raise ValueError('Invalid backup id.')
    return BACKUP_DIR / backup_id


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()
