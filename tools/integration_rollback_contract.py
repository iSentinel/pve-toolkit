"""Offline Core rollback evidence model. No host I/O or mutation authority."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

SCHEMA = 'pve-toolkit/integration-rollback/1'
MAX_MANIFEST = 16384
ANCHORS = {
    '/usr/share/pve-manager/index.html.tpl': (8 << 20, '0.bak'),
    '/usr/share/perl5/PVE/API2/Nodes.pm': (8 << 20, '1.bak'),
    '/usr/share/perl5/PVE/API2/Qemu.pm': (32 << 20, '2.bak'),
    # Older releases patched these two files; they stay in the snapshot
    # so that an upgrade can remove the old blocks and still roll back.
    '/usr/share/perl5/PVE/API2/Storage/Scan.pm': (8 << 20, '3.bak'),
    '/usr/share/perl5/PVE/APIServer/AnyEvent.pm': (16 << 20, '4.bak'),
    # Backup guard for VMs with Virtual NVMe disks.
    '/usr/share/perl5/PVE/VZDump/QemuServer.pm': (8 << 20, '5.bak'),
}
ROW_FIELDS = {'path', 'copy', 'original_sha256', 'candidate_sha256'}
OBS_FIELDS = {'data', 'dev', 'ino', 'directory_dev', 'directory_ino',
              'mode', 'uid', 'gid', 'mtime_ns', 'ctime_ns'}


def digest(data: bytes) -> str:
    """Hash supplied bytes, not an asserted pathname."""
    return hashlib.sha256(data).hexdigest()


def _hex(value: Any) -> bool:
    """Accept only lowercase canonical SHA-256."""
    return type(value) is str and re.fullmatch('[0-9a-f]{64}', value) is not None


def _unique(pairs: list[tuple[str, Any]]) -> dict:
    """Reject duplicate fields at any nesting level."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate manifest field')
        result[key] = value
    return result


def _canonical(record: dict) -> bytes:
    """Return deterministic ASCII manifest encoding."""
    return json.dumps(record, sort_keys=True, separators=(',', ':'),
                      ensure_ascii=True, allow_nan=False).encode('ascii')


def decode_manifest(raw: bytes, expected_sha256: str) -> dict:
    """Validate an independently supplied digest and exact anchor manifest."""
    if (type(raw) is not bytes or not 0 < len(raw) <= MAX_MANIFEST
            or not _hex(expected_sha256) or digest(raw) != expected_sha256):
        raise ValueError('manifest identity mismatch')
    try:
        record = json.loads(raw.decode('ascii'), object_pairs_hook=_unique)
    except (UnicodeError, RecursionError) as exc:
        raise ValueError('invalid manifest encoding') from exc
    if (type(record) is not dict or set(record) != {'schema', 'files'}
            or record['schema'] != SCHEMA or type(record['files']) is not list
            or len(record['files']) != len(ANCHORS)):
        raise ValueError('invalid manifest schema')
    for row, (path, (_, copy)) in zip(record['files'], ANCHORS.items()):
        if (type(row) is not dict or set(row) != ROW_FIELDS
                or row['path'] != path or row['copy'] != copy
                or not _hex(row['original_sha256'])
                or not _hex(row['candidate_sha256'])):
            raise ValueError('invalid anchor identity')
    if _canonical(record) != raw:
        raise ValueError('noncanonical manifest')
    return record


def _check_bytes(data: Any, limit: int, expected: str) -> None:
    """Verify bounded supplied content against the pinned digest."""
    if (type(data) is not bytes or not 0 < len(data) <= limit
            or digest(data) != expected):
        raise ValueError('anchor evidence mismatch')


def _observation(value: Any, limit: int) -> bool:
    """Validate a regular-file identity claim, without authenticating it."""
    if type(value) is not dict or set(value) != OBS_FIELDS:
        return False
    if type(value['data']) is not bytes or not 0 < len(value['data']) <= limit:
        return False
    if any(type(value[k]) is not int or not 0 <= value[k] < 2**64
           for k in OBS_FIELDS - {'data'}):
        return False
    return (value['ino'] > 0 and value['directory_ino'] > 0
            and value['mode'] & 0o170000 == 0o100000
            and value['mode'] <= 0o177777)


def _classify(before: Any, after: Any, limit: int, original: bytes,
              candidate: bytes) -> str:
    """Return held states only; missing evidence is never a match."""
    if not _observation(before, limit) or not _observation(after, limit):
        return 'unknown-held'
    if before != after:
        return 'changed-held'
    if after['data'] == original:
        return 'original-match-held'
    if after['data'] == candidate:
        return 'candidate-match-held'
    return 'foreign-held'


def review(raw: bytes, expected_sha256: str, backups: dict, candidates: dict,
           initial: dict, final: dict) -> dict:
    """Compare supplied evidence only; never return replacement bytes or authority."""
    manifest = decode_manifest(raw, expected_sha256)
    for mapping, keys in ((backups, {v[1] for v in ANCHORS.values()}),
                          (candidates, set(ANCHORS)), (initial, set(ANCHORS)),
                          (final, set(ANCHORS))):
        if type(mapping) is not dict or set(mapping) != keys:
            raise ValueError('incomplete or foreign evidence scope')
    states = {}
    for row in manifest['files']:
        path = row['path']
        limit, copy = ANCHORS[path]
        original, candidate = backups[copy], candidates[path]
        _check_bytes(original, limit, row['original_sha256'])
        _check_bytes(candidate, limit, row['candidate_sha256'])
        states[path] = _classify(initial[path], final[path], limit,
                                 original, candidate)
    return {'schema': SCHEMA, 'anchors': states,
            'all_matches_observed': all(s in ('original-match-held',
                                            'candidate-match-held')
                                        for s in states.values()),
            'source_authenticated': False, 'freshness_verified': False,
            'writer_exclusion_verified': False, 'rollback_allowed': False,
            'apply_allowed': False, 'cleanup_allowed': False}
