"""Offline retained support evidence; never enumerate, open or remove files."""
from __future__ import annotations

import re
from typing import Any

from support_archive_contract import MAX_COMPRESSED, digest, review

SCHEMA = 'pve-toolkit/support-retention/1'
FIELDS = {'data', 'dev', 'ino', 'directory_dev', 'directory_ino',
          'uid', 'gid', 'mode', 'nlink', 'mtime_ns', 'ctime_ns'}


def _hex(value: Any, length: int) -> bool:
    """Validate canonical hexadecimal identity."""
    return (type(value) is str and len(value) == length
            and re.fullmatch('[0-9a-f]+', value) is not None)


def _observation(value: Any) -> bool:
    """Validate supplied regular private file metadata, not its authenticity."""
    if type(value) is not dict or set(value) != FIELDS:
        return False
    if (type(value['data']) is not bytes
            or not 0 < len(value['data']) <= MAX_COMPRESSED):
        return False
    if not all(type(value[k]) is int and 0 <= value[k] < 2**64
               for k in FIELDS - {'data'}):
        return False
    return (value['ino'] > 0 and value['directory_ino'] > 0
            and value['uid'] == 0 and value['gid'] == 0
            and value['mode'] == 0o100600 and value['nlink'] == 1)


def _classify(before: Any, after: Any, expected: str) -> str:
    """Require two consistent supplied observations and exact archive bytes."""
    if not _observation(before) or not _observation(after):
        return 'unknown-held'
    if before != after:
        return 'changed-held'
    if digest(after['data']) != expected:
        return 'foreign-held'
    try:
        review(after['data'], expected)
    except ValueError:
        return 'invalid-held'
    return 'match-held'


def review_retained(generation: str, expected_generation: str, name: str,
                    expected_sha256: str, initial: Any, final: Any) -> dict:
    """Match externally pinned generation, filename and archive evidence only."""
    if (not _hex(generation, 32) or not _hex(expected_generation, 32)
            or not _hex(expected_sha256, 64)):
        raise ValueError('invalid pinned identity')
    expected_name = f'summary-{expected_generation}-{expected_sha256}.tar.gz'
    if (generation != expected_generation or type(name) is not str
            or name != expected_name):
        state = 'foreign-held'
    else:
        state = _classify(initial, final, expected_sha256)
    return {'schema': SCHEMA, 'state': state,
            'observations_match': state == 'match-held',
            'ownership_authenticated': False, 'freshness_verified': False,
            'writer_exclusion_verified': False, 'retention_allowed': False,
            'cleanup_allowed': False, 'download_allowed': False}
