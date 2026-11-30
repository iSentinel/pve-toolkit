#!/usr/bin/env python3
"""Preview a synthetic UI insertion and exact rollback; never touch host files."""
import argparse
import difflib
import hashlib
import json

FIXTURE = (b'<html>\n<head>\n'
           b'    <script src="/pve2/js/pvemanagerlib.js"></script>\n'
           b'</head>\n</html>\n')
ANCHOR = b'    <script src="/pve2/js/pvemanagerlib.js"></script>\n'
INSERTION = (b'<!-- PVE-TOOLKIT BEGIN -->\n'
             b'    <script src="/pve2/js/pve-toolkit.js?ver=0.1.0"></script>\n'
             b'<!-- PVE-TOOLKIT END -->\n')


def digest(data: bytes) -> str:
    """Calculate the SHA-256 identity of exact bytes."""
    return hashlib.sha256(data).hexdigest()


def propose(original: bytes) -> bytes:
    """Accept only the compiled-in synthetic fixture, never upstream files."""
    if type(original) is not bytes or original != FIXTURE:
        raise ValueError('unrecognized synthetic fixture')
    if original.count(ANCHOR) != 1 or b'PVE-TOOLKIT' in original:
        raise ValueError('ambiguous or already modified fixture')
    return original.replace(ANCHOR, ANCHOR + INSERTION, 1)


def rollback(original: bytes, current: bytes) -> bytes:
    """Return original bytes only when current exactly matches our proposal."""
    expected = propose(original)
    if type(current) is not bytes or current != expected:
        raise ValueError('fixture drift: rollback refused')
    return original


def report(original: bytes = FIXTURE) -> dict:
    """Return deterministic diff and fingerprints, not an apply authorization."""
    proposed = propose(original)
    difference = ''.join(difflib.unified_diff(
        original.decode('ascii').splitlines(keepends=True),
        proposed.decode('ascii').splitlines(keepends=True),
        fromfile='synthetic/before', tofile='synthetic/after'))
    return {'scope': 'synthetic_fixture_only', 'before_sha256': digest(original),
            'after_sha256': digest(proposed), 'diff': difference,
            'rollback_roundtrip': rollback(original, proposed) == original,
            'upstream_verified': False, 'apply_allowed': False}


def main() -> int:
    """Render a deterministic demonstration without filesystem operations."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    print(json.dumps(report(), indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
