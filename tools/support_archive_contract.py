"""Offline summary archive codec; no collection, extraction or authority."""
from __future__ import annotations

import hashlib
import io
import json
import re
import tarfile
import zlib
from typing import Any

SCHEMA = 'pve-toolkit/support-summary/1'
MAX_COMPRESSED = 32768
MAX_DECODED = 32768
MAX_MEMBER = 4096
MEMBERS = ('inventory.json', 'services.json', 'checks.json')
NAMES = ('manifest.json', *MEMBERS)
INVENTORY = ('devices', 'controllers', 'targets', 'nodes')
SERVICES = ('core', 'storage', 'sriov', 'timesync', 'vnvme')
CHECKS = ('acl', 'containment', 'provenance', 'recovery')


def digest(data: bytes) -> str:
    """Hash exact supplied bytes."""
    return hashlib.sha256(data).hexdigest()


def _unique(pairs: list[tuple[str, Any]]) -> dict:
    """Reject duplicate JSON keys at every depth."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON field')
        result[key] = value
    return result


def _encode(value: dict) -> bytes:
    """Return bounded canonical ASCII JSON."""
    raw = json.dumps(value, sort_keys=True, separators=(',', ':'),
                     ensure_ascii=True, allow_nan=False).encode('ascii')
    if not 0 < len(raw) <= MAX_MEMBER:
        raise ValueError('member size limit')
    return raw


def _decode(raw: bytes) -> dict:
    """Accept only canonical JSON objects without duplicate fields."""
    if not 0 < len(raw) <= MAX_MEMBER:
        raise ValueError('member size limit')
    try:
        value = json.loads(raw.decode('ascii'), object_pairs_hook=_unique)
        if type(value) is not dict or _encode(value) != raw:
            raise ValueError('noncanonical JSON object')
    except (UnicodeError, RecursionError) as exc:
        raise ValueError('invalid member encoding') from exc
    return value


def _validate_summary(name: str, value: dict) -> None:
    """Validate explicit summary fields; reject arbitrary strings and nesting."""
    if type(value) is not dict:
        raise ValueError('invalid summary object')
    if name == 'inventory.json':
        keys = INVENTORY
        valid = all(type(v) is int and 0 <= v <= 1000000
                    for v in value.values())
    elif name == 'services.json':
        keys = SERVICES
        valid = all(type(v) is str and v in ('active', 'inactive', 'unknown')
                    for v in value.values())
    elif name == 'checks.json':
        keys = CHECKS
        valid = all(type(v) is str and v in ('held', 'unknown', 'adverse')
                    for v in value.values())
    else:
        raise ValueError('unknown summary member')
    if set(value) != set(keys) or not valid:
        raise ValueError('invalid summary fields')


def _manifest(files: dict[str, bytes]) -> dict:
    """Bind ordered summary scope and exact bytes."""
    return {'schema': SCHEMA, 'members': [
        {'name': name, 'size': len(files[name]), 'sha256': digest(files[name])}
        for name in MEMBERS]}


def _tar(files: dict[str, bytes]) -> bytes:
    """Construct the sole accepted USTAR layout with fixed metadata."""
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode='w', format=tarfile.USTAR_FORMAT) as arc:
        for name in NAMES:
            info = tarfile.TarInfo(name)
            info.size = len(files[name])
            info.mode = 0o600
            arc.addfile(info, io.BytesIO(files[name]))
    raw = stream.getvalue()
    if len(raw) > MAX_DECODED:
        raise ValueError('decoded size limit')
    return raw


def _gunzip(raw: bytes) -> bytes:
    """Bound decoding and reject concatenation, trailing bytes and truncation."""
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_COMPRESSED:
        raise ValueError('compressed size limit')
    # No filename, comment, extra field or timestamp in the gzip header.
    if raw[:10] != b'\x1f\x8b\x08\x00\x00\x00\x00\x00\x02\x03':
        raise ValueError('noncanonical gzip header')
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        decoded = decoder.decompress(raw, MAX_DECODED + 1)
    except zlib.error as exc:
        raise ValueError('invalid gzip stream') from exc
    if (len(decoded) > MAX_DECODED or not decoder.eof
            or decoder.unused_data or decoder.unconsumed_tail):
        raise ValueError('invalid or excessive gzip stream')
    return decoded


def _read_tar(raw: bytes) -> dict[str, bytes]:
    """Parse fixed regular USTAR headers without processing extensions."""
    files = {}
    offset = 0
    for name in NAMES:
        header = raw[offset:offset + 512]
        if len(header) != 512 or not re.fullmatch(b'[0-7]{11}\\x00', header[124:136]):
            raise ValueError('invalid archive header')
        size = int(header[124:135], 8)
        if not 0 < size <= MAX_MEMBER:
            raise ValueError('invalid archive member size')
        info = tarfile.TarInfo(name)
        info.size = size
        info.mode = 0o600
        if header != info.tobuf(format=tarfile.USTAR_FORMAT):
            raise ValueError('noncanonical archive header')
        start = offset + 512
        files[name] = raw[start:start + size]
        if len(files[name]) != size:
            raise ValueError('truncated archive member')
        offset = start + ((size + 511) // 512) * 512
    # Re-encoding checks all zero padding, end markers and trailing bytes.
    if _tar(files) != raw:
        raise ValueError('noncanonical tar layout')
    return files


def build(summaries: dict) -> bytes:
    """Encode supplied summary-only fixtures; never collect or publish."""
    if type(summaries) is not dict or set(summaries) != set(MEMBERS):
        raise ValueError('invalid summary scope')
    files = {}
    for name in MEMBERS:
        _validate_summary(name, summaries[name])
        files[name] = _encode(summaries[name])
    files['manifest.json'] = _encode(_manifest(files))
    compressor = zlib.compressobj(level=9, wbits=16 + zlib.MAX_WBITS)
    raw = compressor.compress(_tar(files)) + compressor.flush()
    if len(raw) > MAX_COMPRESSED:
        raise ValueError('compressed size limit')
    return raw


def review(raw: bytes, expected_sha256: str) -> dict:
    """Verify pinned bytes and schema; report integrity, never authorization."""
    if (type(raw) is not bytes or not 0 < len(raw) <= MAX_COMPRESSED
            or type(expected_sha256) is not str
            or re.fullmatch('[0-9a-f]{64}', expected_sha256) is None
            or digest(raw) != expected_sha256):
        raise ValueError('archive identity mismatch')
    files = _read_tar(_gunzip(raw))
    manifest = _decode(files['manifest.json'])
    if _encode(manifest) != _encode(_manifest(files)):
        raise ValueError('manifest content mismatch')
    for name in MEMBERS:
        _validate_summary(name, _decode(files[name]))
    return {'schema': SCHEMA, 'integrity_verified': True,
            'member_count': len(files), 'compressed_bytes': len(raw),
            'source_authenticated': False, 'freshness_verified': False,
            'collection_allowed': False, 'publication_allowed': False,
            'transfer_allowed': False, 'cleanup_allowed': False}
