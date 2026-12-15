"""Offline package provenance checks; never authorize native integration."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
from pathlib import Path
import re
import subprocess
import tempfile
from typing import Any

SCHEMA = 'pve-toolkit/integration-package-provenance/1'
MAX_RELEASE = 1 << 20
MAX_INDEX = 32 << 20
MAX_DEB = 64 << 20
MAX_KEYRING = 1 << 20
MAX_SIGNATURE = 64 << 10
OWNERS = {
    '/usr/share/pve-manager/index.html.tpl': 'pve-manager',
    '/usr/share/perl5/PVE/API2/Nodes.pm': 'pve-manager',
    '/usr/share/perl5/PVE/API2/Storage/Scan.pm': 'libpve-storage-perl',
    '/usr/share/perl5/PVE/APIServer/AnyEvent.pm': 'libpve-http-server-perl',
    '/usr/share/perl5/PVE/API2/Qemu.pm': 'qemu-server',
    '/usr/share/perl5/PVE/VZDump/QemuServer.pm': 'qemu-server',
}


def digest(data: bytes) -> str:
    """Hash supplied evidence bytes."""
    return hashlib.sha256(data).hexdigest()


def bounded(data: Any, limit: int) -> None:
    """Reject missing, oversized or non-byte evidence."""
    if type(data) is not bytes or not 0 < len(data) <= limit:
        raise ValueError('invalid evidence size')


def paragraphs(raw: bytes) -> list[dict[str, str]]:
    """Parse strict UTF-8 Deb822, rejecting duplicate case-insensitive fields."""
    bounded(raw, MAX_INDEX)
    text = raw.decode('utf-8')
    if '\r' in text or '\x00' in text:
        raise ValueError('invalid metadata encoding')
    rows, row, key = [], {}, None
    for line in text.split('\n'):
        if len(line) > 65536:
            raise ValueError('metadata line too long')
        if not line:
            if row:
                rows.append(row)
            row, key = {}, None
        elif line.startswith((' ', '\t')):
            if key is None or len(row[key]) + len(line) > 262144:
                raise ValueError('orphan continuation')
            row[key] += '\n' + line.strip()
        else:
            name, sep, value = line.partition(':')
            key = name.lower()
            if (not sep or not re.fullmatch(r'[A-Za-z0-9-]+', name)
                    or key in row):
                raise ValueError('invalid or duplicate metadata field')
            row[key] = value.strip()
    if row:
        rows.append(row)
    return rows


def _date(value: str) -> datetime:
    """Parse a timezone-aware Release timestamp."""
    try:
        result = parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError('invalid release timestamp') from exc
    if result.tzinfo is None:
        raise ValueError('missing release timezone')
    return result.astimezone(timezone.utc)


def verify_signature(release: bytes, signature: bytes, keyring: bytes, *,
                     keyring_pin: str, signer: str, now: datetime) -> None:
    """Verify detached Release signature with only an externally pinned keyring."""
    bounded(release, MAX_RELEASE)
    bounded(signature, MAX_SIGNATURE)
    bounded(keyring, MAX_KEYRING)
    if (digest(keyring) != keyring_pin or type(signer) is not str
            or not re.fullmatch(r'[A-F0-9]{40}|[A-F0-9]{64}', signer)):
        raise ValueError('invalid trust pins')
    with tempfile.TemporaryDirectory(prefix='pve-provenance-') as tmp:
        root = Path(tmp)
        for name, data in [('Release', release), ('Release.gpg', signature),
                           ('trusted.gpg', keyring)]:
            (root / name).write_bytes(data)
        result = subprocess.run(
            ['/usr/bin/gpgv', '--homedir', tmp, '--keyring',
             str(root / 'trusted.gpg'), '--status-fd', '1',
             '--weak-digest', 'SHA1', str(root / 'Release.gpg'),
             str(root / 'Release')], capture_output=True, timeout=10,
            env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'}, check=False)
    statuses = [line.split() for line in result.stdout.splitlines()
                if line.startswith(b'[GNUPG:] ')]
    valid = [row for row in statuses if row[1:2] == [b'VALIDSIG']]
    bad = {b'BADSIG', b'ERRSIG', b'EXPSIG', b'EXPKEYSIG', b'REVKEYSIG',
           b'KEYEXPIRED', b'SIGEXPIRED', b'NO_PUBKEY', b'FAILURE', b'ERROR'}
    if (result.returncode or len(valid) != 1 or len(valid[0]) < 12
            or valid[0][2] != signer.encode('ascii')
            or not valid[0][4].isdigit()
            or int(valid[0][4]) > now.timestamp()
            or valid[0][9] not in (b'8', b'9', b'10', b'11')
            or any(row[1] in bad for row in statuses if len(row) > 1)):
        raise ValueError('release signature not accepted')


def release_index(release: bytes, index: bytes, *, origin: str, label: str,
                  suite: str, codename: str, component: str, architecture: str,
                  now: datetime) -> None:
    """Bind an uncompressed index to signed metadata and a trusted time claim."""
    bounded(release, MAX_RELEASE)
    bounded(index, MAX_INDEX)
    rows = paragraphs(release)
    if len(rows) != 1 or now.tzinfo is None:
        raise ValueError('invalid release scope or time')
    row = rows[0]
    expected = {'origin': origin, 'label': label, 'suite': suite,
                'codename': codename}
    if (any(not v or row.get(k) != v for k, v in expected.items())
            or not re.fullmatch(r'[a-z0-9-]+', component)
            or not re.fullmatch(r'[a-z0-9-]+', architecture)
            or component not in row.get('components', '').split()
            or architecture not in row.get('architectures', '').split()):
        raise ValueError('release repository scope mismatch')
    date = _date(row.get('date', ''))
    expiry = _date(row.get('valid-until', ''))
    if not date <= now < expiry or now - date > timedelta(days=7):
        raise ValueError('release outside accepted time window')
    path = f'{component}/binary-{architecture}/Packages'
    hashes = {}
    for line in row.get('sha256', '').splitlines():
        if not line.strip():
            continue
        fields = line.split()
        if (len(fields) != 3 or not re.fullmatch('[a-f0-9]{64}', fields[0])
                or not re.fullmatch('[0-9]{1,12}', fields[1])
                or fields[2] in hashes):
            raise ValueError('invalid or duplicate release checksum')
        hashes[fields[2]] = (fields[0], int(fields[1]))
    if hashes.get(path) != (digest(index), len(index)):
        raise ValueError('index identity mismatch')


def package_index(index: bytes, deb: bytes, *, anchor: str, version: str,
                  architecture: str) -> dict[str, str]:
    """Select exactly one indexed package and verify the actual DEB bytes."""
    bounded(deb, MAX_DEB)
    bounded(index, MAX_INDEX)
    if anchor not in OWNERS or not version or not architecture:
        raise ValueError('unknown package scope')
    matches = [row for row in paragraphs(index)
               if row.get('package') == OWNERS[anchor]
               and row.get('version') == version
               and row.get('architecture') == architecture]
    if len(matches) != 1:
        raise ValueError('missing or duplicate package identity')
    row = matches[0]
    if (row.get('sha256') != digest(deb)
            or row.get('size') != str(len(deb))):
        raise ValueError('DEB identity mismatch')
    filename = row.get('filename', '')
    if (not re.fullmatch(r'pool/[A-Za-z0-9_+./~-]+\.deb', filename)
            or any(p in ('', '.', '..') for p in filename.split('/'))):
        raise ValueError('invalid indexed package path')
    return {'package': OWNERS[anchor], 'version': version,
            'architecture': architecture, 'deb_sha256': digest(deb)}


def review(release: bytes, signature: bytes, keyring: bytes, index: bytes,
           deb: bytes, *, trust: dict, anchor: str, version: str,
           package_architecture: str, now: datetime) -> dict:
    """Verify the signed index and package chain; member verification is separate."""
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise ValueError('timezone-aware observation time required')
    verify_signature(release, signature, keyring,
                     keyring_pin=trust['keyring_sha256'],
                     signer=trust['signer'], now=now)
    release_index(release, index, origin=trust['origin'], label=trust['label'],
                  suite=trust['suite'], codename=trust['codename'],
                  component=trust['component'], architecture=trust['architecture'],
                  now=now)
    if package_architecture not in ('all', trust['architecture']):
        raise ValueError('package architecture outside index scope')
    package = package_index(index, deb, anchor=anchor, version=version,
                            architecture=package_architecture)
    return {'schema': SCHEMA, 'package': package, 'anchor': anchor,
            'signed_index_chain_verified': True, 'member_verified': False,
            'trust_pins_independently_verified': False,
            'trusted_clock_verified': False, 'live_source_authenticated': False,
            'apply_allowed': False, 'rollback_allowed': False,
            'publication_allowed': False}
