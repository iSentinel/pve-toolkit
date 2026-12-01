"""Bounded offline DEB member review, without extracting files to disk."""
from __future__ import annotations

from datetime import datetime
import io
import lzma
import re
import tarfile
import zlib

from tools import integration_package_provenance as provenance

MAX_TAR = 128 << 20
MAX_CONTROL = 1 << 20
MAX_MEMBER = 32 << 20
MAX_ENTRIES = 50000


def ar_members(raw: bytes) -> dict[str, bytes]:
    """Accept the restricted Debian ar layout with unique regular members."""
    provenance.bounded(raw, provenance.MAX_DEB)
    if not raw.startswith(b'!<arch>\n'):
        raise ValueError('invalid DEB archive')
    offset, members = 8, {}
    while offset < len(raw):
        header = raw[offset:offset + 60]
        if len(header) != 60 or header[58:] != b'`\n':
            raise ValueError('invalid ar header')
        name = header[:16].decode('ascii').strip().removesuffix('/')
        length = header[48:58].strip()
        if (name in members or not re.fullmatch(
                r'debian-binary|(?:control|data)\.tar(?:\.gz|\.xz)?', name)
                or not re.fullmatch(rb'[0-9]{1,10}', length)):
            raise ValueError('unsupported or duplicate DEB member')
        size = int(length)
        start, end = offset + 60, offset + 60 + size
        if size == 0 or end > len(raw) or (size % 2 and raw[end:end+1] != b'\n'):
            raise ValueError('invalid ar member size')
        members[name] = raw[start:end]
        offset = end + size % 2
    names = list(members)
    if (len(names) != 3 or names[0] != 'debian-binary'
            or members[names[0]] != b'2.0\n'
            or not names[1].startswith('control.tar')
            or not names[2].startswith('data.tar')):
        raise ValueError('unsupported DEB layout')
    return members


def unpack(name: str, data: bytes, limit: int) -> bytes:
    """Decode one supported stream, rejecting trailing data and oversized output."""
    if name.endswith('.xz'):
        decoder = lzma.LZMADecompressor(format=lzma.FORMAT_XZ,
                                       memlimit=MAX_TAR)
        result = decoder.decompress(data, max_length=limit + 1)
    elif name.endswith('.gz'):
        decoder = zlib.decompressobj(wbits=31)
        result = decoder.decompress(data, limit + 1)
    else:
        provenance.bounded(data, limit)
        return data
    if len(result) > limit or not decoder.eof or decoder.unused_data:
        raise ValueError('invalid or oversized archive stream')
    return result


def _path(name: str) -> str:
    """Canonicalize the standard tar ./ prefix without accepting traversal."""
    if name in ('.', './'):
        return '.'
    value = name.removeprefix('./').removesuffix('/')
    if (not value or any(part in ('', '.', '..') for part in value.split('/'))
            or '\x00' in value or '\\' in value):
        raise ValueError('invalid archive path')
    return value


def _read_member(raw: bytes, target: str, limit: int) -> bytes:
    """Require a unique regular member and no non-directory ancestors."""
    seen, selected = {}, None
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:') as archive:
        for member in archive:
            if len(seen) >= MAX_ENTRIES:
                raise ValueError('archive entry budget exhausted')
            name = _path(member.name)
            if name in seen:
                raise ValueError('duplicate archive path')
            seen[name] = member.isdir()
            if name != target:
                continue
            if (member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE)
                    or member.issparse() or not 0 < member.size <= limit):
                raise ValueError('invalid requested archive member')
            stream = archive.extractfile(member)
            if stream is None:
                raise ValueError('missing member bytes')
            selected = stream.read(limit + 1)
            if len(selected) != member.size:
                raise ValueError('truncated member')
        tail = raw[archive.offset:]
        if len(tail) < 1024 or any(tail):
            raise ValueError('noncanonical archive termination')
    parts = target.split('/')
    if any(seen.get('/'.join(parts[:i]), True) is False
           for i in range(1, len(parts))) or seen.get('.', True) is False:
        raise ValueError('non-directory archive ancestor')
    if selected is None:
        raise ValueError('requested archive member missing')
    return selected


def review_member(deb: bytes, *, anchor: str, package: dict,
                  expected_sha256: str) -> dict:
    """Bind a pinned member digest and control identity to the exact DEB bytes."""
    provenance.bounded(deb, provenance.MAX_DEB)
    if (anchor not in provenance.OWNERS or package.get('package') !=
            provenance.OWNERS[anchor] or package.get('deb_sha256') !=
            provenance.digest(deb)):
        raise ValueError('package evidence mismatch')
    members = ar_members(deb)
    _, control, data = members
    metadata = _read_member(unpack(control, members[control], MAX_CONTROL),
                            'control', MAX_CONTROL)
    rows = provenance.paragraphs(metadata)
    if len(rows) != 1 or any(rows[0].get(k) != package.get(k)
                             for k in ('package', 'version', 'architecture')):
        raise ValueError('DEB control identity mismatch')
    content = _read_member(unpack(data, members[data], MAX_TAR),
                           anchor.lstrip('/'), MAX_MEMBER)
    if provenance.digest(content) != expected_sha256:
        raise ValueError('anchor member digest mismatch')
    return {'member_verified': True, 'member_sha256': expected_sha256,
            'anchor': anchor, 'apply_allowed': False, 'rollback_allowed': False,
            'publication_allowed': False}


def review_chain(release: bytes, signature: bytes, keyring: bytes, index: bytes,
                 deb: bytes, *, trust: dict, anchor: str, version: str,
                 package_architecture: str, now: datetime, expected_sha256: str) -> dict:
    """Verify both stages in one call against the same supplied DEB bytes."""
    report = provenance.review(release, signature, keyring, index, deb,
                               trust=trust, anchor=anchor, version=version,
                               package_architecture=package_architecture, now=now)
    report.update(review_member(deb, anchor=anchor, package=report['package'],
                                expected_sha256=expected_sha256))
    return report
