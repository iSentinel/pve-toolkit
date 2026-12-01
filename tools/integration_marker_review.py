"""Offline byte-level UI insertion review; never edit a PVE anchor."""
from __future__ import annotations

import hashlib
import re

LIMIT = 8 << 20
BLOCK_LIMIT = 64 << 10
BEGIN = b'<!-- PVE-TOOLKIT BEGIN -->'
END = b'<!-- PVE-TOOLKIT END -->'
ANCHOR = re.compile(
    rb'^[ \t]{0,64}<script(?:[ \t]+type="text/javascript")?'
    rb'[ \t]+src="/pve2/js/pvemanagerlib\.js(?:\?[^"\r\n<>]{0,2048})?"'
    rb'[ \t]{0,64}></script>[ \t]{0,64}\n', re.M)


def _pinned(data: bytes, expected: str, limit: int) -> bool:
    """Check exact supplied byte evidence against an external digest claim."""
    return (type(data) is bytes and 0 < len(data) <= limit
            and type(expected) is str
            and hashlib.sha256(data).hexdigest() == expected)


def _valid_block(block: bytes) -> bool:
    """Require exactly two standalone ordered marker lines."""
    if b'\r' in block or b'\x00' in block or not block.endswith(b'\n'):
        return False
    lines = block.split(b'\n')
    return (len(lines) >= 4 and lines[0] == BEGIN and lines[-2] == END
            and block.count(BEGIN) == 1 and block.count(END) == 1)


def review_ui_insertion(original: bytes, candidate: bytes, block: bytes,
                        original_sha256: str, candidate_sha256: str,
                        block_sha256: str) -> dict:
    """Corroborate a single exact insertion, not ownership or write authority."""
    if not all((_pinned(original, original_sha256, LIMIT),
                _pinned(candidate, candidate_sha256, LIMIT),
                _pinned(block, block_sha256, BLOCK_LIMIT))):
        raise ValueError('byte evidence mismatch')
    if (b'\r' in original or b'\x00' in original
            or b'PVE-TOOLKIT' in original or not _valid_block(block)):
        raise ValueError('ambiguous marker evidence')
    if original.count(b'pvemanagerlib.js') != 1:
        raise ValueError('ambiguous UI bootstrap anchor')
    match = ANCHOR.search(original)
    if match is None:
        raise ValueError('unsupported UI bootstrap line')
    offset = match.end()
    expected = original[:offset] + block + original[offset:]
    if expected != candidate or candidate.count(BEGIN) != 1 or candidate.count(END) != 1:
        raise ValueError('candidate is not the reviewed insertion')
    return {'state': 'exact-insertion-held', 'anchor_count': 1,
            'source_authenticated': False, 'ownership_verified': False,
            'apply_allowed': False, 'rollback_allowed': False}
