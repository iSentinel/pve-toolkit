#!/usr/bin/python3
"""Inspect pinned fragment bytes; historical workspace mutation is held."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import tarfile
from typing import Any
import zlib

PLATFORMS = ('pve9',)
MAX_COMPRESSED = 4 * 1024 * 1024
MAX_DECODED = 8 * 1024 * 1024
MAX_MEMBER = 256 * 1024
MAX_FILES = 128
PREFIX = 'pve-toolkit-0.1.0-pve9-evidence-fragment'
KIND = 'pve-toolkit-live-rc-evidence-fragment'
HELD = 'Historical evidence workspace acquisition and mutation held'


def sha256_bytes(payload: bytes) -> str:
    """Hash supplied bytes."""
    return hashlib.sha256(payload).hexdigest()


def _unique(pairs: list[tuple[str, Any]]) -> dict:
    """Reject duplicate JSON keys at any depth."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON field')
        result[key] = value
    return result


def _json(raw: bytes) -> dict:
    """Require bounded, finite JSON objects, not arbitrary payload text."""
    def reject_constant(value: str) -> None:
        raise ValueError('Nonfinite JSON constant')

    try:
        value = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique,
                           parse_constant=reject_constant)
        json.dumps(value, allow_nan=False)
    except (UnicodeError, RecursionError, OverflowError) as exc:
        raise ValueError('Invalid JSON object') from exc
    if type(value) is not dict:
        raise ValueError('Invalid JSON object')
    return value


def _gunzip(raw: bytes) -> bytes:
    """Bound inflation; reject multiple streams, trailing bytes and truncation."""
    if raw[:4] != b'\x1f\x8b\x08\x00':
        raise ValueError('Unsupported gzip header')
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        decoded = decoder.decompress(raw, MAX_DECODED + 1)
    except zlib.error as exc:
        raise ValueError('Invalid gzip stream') from exc
    if (len(decoded) > MAX_DECODED or not decoder.eof or
            decoder.unused_data or decoder.unconsumed_tail):
        raise ValueError('Invalid or excessive gzip stream')
    return decoded


def _relative(value: str) -> bool:
    """Accept only unambiguous ASCII JSON paths within a fragment."""
    return (type(value) is str and len(value) <= 128 and
            re.fullmatch(r'[A-Za-z0-9_-][A-Za-z0-9_.-]*(/[A-Za-z0-9_-]'
                         r'[A-Za-z0-9_.-]*)*\.json', value) is not None)


def _header(name: str, size: int) -> bytes:
    """Reproduce the restricted historical regular USTAR header."""
    info = tarfile.TarInfo(name)
    info.size = size
    info.mode = 0o644
    info.uname = info.gname = 'root'
    return info.tobuf(format=tarfile.USTAR_FORMAT)


def _member(raw: bytes, offset: int) -> tuple[str, bytes, int]:
    """Read one exact regular header without processing tar extensions."""
    header = raw[offset:offset + 512]
    if len(header) != 512 or not re.fullmatch(b'[0-7]{11}\x00', header[124:136]):
        raise ValueError('Invalid fragment header')
    try:
        info = tarfile.TarInfo.frombuf(header, 'ascii', 'strict')
        name = info.name
        size = info.size
        if (not 0 < size <= MAX_MEMBER or len(name) > 240 or
                header != _header(name, size)):
            raise ValueError('Noncanonical fragment header')
    except (tarfile.HeaderError, UnicodeError) as exc:
        raise ValueError('Invalid fragment header') from exc
    start = offset + 512
    end = start + size
    following = start + ((size + 511) // 512) * 512
    if following > len(raw) or any(raw[end:following]):
        raise ValueError('Invalid fragment padding')
    return name, raw[start:end], following


def _members(raw: bytes) -> dict[str, bytes]:
    """Require unique members and exact end padding, with no extensions."""
    result = {}
    offset = 0
    while raw[offset:offset + 512] != bytes(512):
        if len(result) >= MAX_FILES + 1:
            raise ValueError('Fragment member limit')
        name, payload, offset = _member(raw, offset)
        if name in result:
            raise ValueError('Duplicate fragment member')
        result[name] = payload
    end = ((offset + 1024 + 10239) // 10240) * 10240
    if len(raw) != end or any(raw[offset:]):
        raise ValueError('Invalid fragment end padding')
    return result


def _manifest(files: dict[str, bytes]) -> int:
    """Require exact PVE9 manifest scope and every listed payload digest."""
    name = f'{PREFIX}/FRAGMENT.json'
    if next(iter(files), None) != name:
        raise ValueError('Missing first manifest')
    manifest = _json(files[name])
    if (set(manifest) != {'schema', 'kind', 'suite_version', 'platform', 'files'}
            or type(manifest['schema']) is not int or manifest['schema'] != 1
            or manifest['kind'] != KIND or manifest['suite_version'] != '0.1.0'
            or manifest['platform'] != 'pve9' or type(manifest['files']) is not list
            or not 1 <= len(manifest['files']) <= MAX_FILES):
        raise ValueError('Invalid fragment manifest')
    expected = [name]
    for row in manifest['files']:
        if (type(row) is not dict or set(row) != {'path', 'sha256'} or
                not _relative(row['path'])):
            raise ValueError('Invalid fragment path')
        member = f'{PREFIX}/evidence/{row["path"]}'
        if member in expected or member not in files:
            raise ValueError('Duplicate or missing fragment payload')
        payload = files[member]
        if row['sha256'] != sha256_bytes(payload):
            raise ValueError('Fragment digest mismatch')
        _json(payload)
        expected.append(member)
    if list(files) != expected or expected[1:] != sorted(expected[1:]):
        raise ValueError('Unexpected fragment member or order')
    return len(expected) - 1


def review_fragment(raw: bytes, expected_sha256: str) -> dict:
    """Review supplied bytes only; never authenticate, extract or import."""
    if (type(raw) is not bytes or not 0 < len(raw) <= MAX_COMPRESSED or
            type(expected_sha256) is not str or
            re.fullmatch('[0-9a-f]{64}', expected_sha256) is None or
            sha256_bytes(raw) != expected_sha256):
        raise ValueError('Fragment identity mismatch')
    count = _manifest(_members(_gunzip(raw)))
    return {'state': 'integrity-match-held', 'payload_count': count,
            'integrity_verified': True, 'source_authenticated': False,
            'candidate_verified': False, 'freshness_verified': False,
            'import_allowed': False, 'publication_allowed': False}


def export_fragment(root: Path, platform: str, output: Path) -> dict:
    """Refuse historical workspace export before acquisition or writes."""
    raise PermissionError(HELD)


def read_fragment(archive: Path) -> tuple[dict, dict[str, bytes]]:
    """Refuse unpinned path acquisition; use review_fragment for supplied bytes."""
    raise PermissionError(HELD)


def import_fragment(root: Path, archive: Path) -> dict:
    """Refuse historical merge before any destination or source acquisition."""
    raise PermissionError(HELD)


def parser() -> argparse.ArgumentParser:
    """Preserve CLI argument shape for the held operations."""
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest='command', required=True)
    export = commands.add_parser('export')
    export.add_argument('--root', type=Path, required=True)
    export.add_argument('--platform', choices=PLATFORMS, required=True)
    export.add_argument('--output', type=Path, required=True)
    import_cmd = commands.add_parser('import')
    import_cmd.add_argument('--root', type=Path, required=True)
    import_cmd.add_argument('--archive', type=Path, required=True)
    return root


def main() -> int:
    """Refuse legacy CLI operations without resolving untrusted paths."""
    parser().parse_args()
    print(json.dumps({'ok': False, 'error': HELD}))
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
