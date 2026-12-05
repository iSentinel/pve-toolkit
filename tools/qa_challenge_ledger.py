"""Exercise a local consume-once challenge record; grant no native authority."""
from __future__ import annotations

import os
import stat

from qa_disposable_contract import SHA, TOKEN, canonical, decode, digest
from qa_disposable_contract import pattern, uint

SCHEMA = 'pve-toolkit/qa-challenge-issue/1'
RECEIPT = 'pve-toolkit/qa-challenge-consumption/1'
MAX_WINDOW_NS = 300_000_000_000
EXTERNAL = {'challenge', 'plan_sha256', 'policy_sha256', 'manifest_sha256'}
FLAGS = os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


def _held(state: str) -> dict:
    """Return only a fixed local diagnostic, never a permission."""
    return dict(schema=RECEIPT, state=state, native_replay_verified=False,
                trust_verified=False, durability_verified=False,
                execution_allowed=False, replay_allowed=False,
                cleanup_allowed=False, release_allowed=False)


def _receipt(raw: bytes, issue_sha256: str, external: dict,
             boot_id: str, now_ns: int) -> tuple[str, bytes]:
    """Review exact supplied issuance, scope and same-boot time claims."""
    if (type(external) is not dict or set(external) != EXTERNAL
            or not all(pattern(v, SHA) for v in external.values())
            or not pattern(issue_sha256, SHA) or not pattern(boot_id, TOKEN)
            or not uint(now_ns)):
        raise ValueError('invalid pins')
    row = decode(raw)
    shared = {k: external[k] for k in EXTERNAL - {'manifest_sha256'}}
    expected = dict(schema=SCHEMA, boot_id=boot_id, **shared)
    if (digest(raw) != issue_sha256
            or set(row) != set(expected) | {'issued_ns', 'expires_ns'}
            or any(row[k] != v for k, v in expected.items())
            or not all(uint(row[k]) for k in ('issued_ns', 'expires_ns'))
            or not 0 < row['expires_ns'] - row['issued_ns'] <= MAX_WINDOW_NS
            or not row['issued_ns'] <= now_ns < row['expires_ns']):
        raise ValueError('invalid issuance')
    payload = canonical(dict(schema=RECEIPT, issue_sha256=issue_sha256,
                             **external, boot_id=boot_id))
    return external['challenge'] + '.json', payload


def _identity(info: os.stat_result) -> tuple:
    """Track identity and metadata during bounded descriptor readback."""
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid,
            info.st_nlink, info.st_size, info.st_ctime_ns, info.st_mtime_ns)


def _readback(directory: int, name: str, payload: bytes) -> bool:
    """Reject links, special files, unstable metadata and differing bytes."""
    named = os.stat(name, dir_fd=directory, follow_symlinks=False)
    if (not stat.S_ISREG(named.st_mode) or named.st_nlink != 1
            or named.st_uid != os.geteuid()
            or stat.S_IMODE(named.st_mode) != 0o600
            or named.st_size != len(payload)):
        return False
    fd = os.open(name, os.O_RDONLY | FLAGS, dir_fd=directory)
    try:
        before = os.fstat(fd)
        if _identity(before) != _identity(named):
            return False
        with os.fdopen(os.dup(fd), 'rb') as stream:
            content = stream.read(len(payload) + 1)
        after = os.fstat(fd)
        final = os.stat(name, dir_fd=directory, follow_symlinks=False)
        return (_identity(before) == _identity(after) == _identity(final)
                and content == payload)
    finally:
        os.close(fd)


def _reserve(directory: int, name: str, payload: bytes) -> str:
    """Reserve one name; never unlink, overwrite or retry an uncertain claim."""
    try:
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | FLAGS,
                     0o600, dir_fd=directory)
    except FileExistsError:
        return ('already-consumed-held' if _readback(directory, name, payload)
                else 'existing-conflict-held')
    try:
        with os.fdopen(os.dup(fd), 'wb') as stream:
            stream.write(payload)
            stream.flush()
        os.fsync(fd)
        os.fsync(directory)
        if _identity(os.fstat(fd)) != _identity(os.stat(
                name, dir_fd=directory, follow_symlinks=False)):
            return 'unknown-held'
        return ('consumed-readback-held' if _readback(directory, name, payload)
                else 'unknown-held')
    finally:
        os.close(fd)


def consume_local(directory: int, raw: bytes, *, issue_sha256: str,
                  external: dict, boot_id: str, now_ns: int) -> dict:
    """Exercise a disposable private store using caller-supplied time pins."""
    try:
        name, payload = _receipt(raw, issue_sha256, external, boot_id, now_ns)
    except (ValueError, TypeError, KeyError, OverflowError):
        return _held('invalid-issuance-held')
    try:
        info = os.fstat(directory)
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o700):
            return _held('invalid-store-held')
        return _held(_reserve(directory, name, payload))
    except OSError:
        return _held('unknown-held')


def review_and_consume_local(directory: int, issue_raw: bytes, *,
                             issue_sha256: str, now_ns: int,
                             provenance_raw: bytes,
                             provenance_args: dict) -> dict:
    """Compose actual signed supplied claims with local reservation, held."""
    import qa_native_provenance as provenance

    try:
        result = provenance.review(provenance_raw, **provenance_args)
        if result['state'] != 'signed-supplied-claims-match-held':
            return _held('provenance-mismatch-held')
        row = decode(provenance_raw)
        external = {k: row[k] for k in EXTERNAL - {'manifest_sha256'}}
        external['manifest_sha256'] = digest(provenance_raw)
        return consume_local(directory, issue_raw, issue_sha256=issue_sha256,
                             external=external, boot_id=row['identity']['boot_id'],
                             now_ns=now_ns)
    except (TypeError, ValueError, KeyError, OverflowError):
        return _held('provenance-mismatch-held')
