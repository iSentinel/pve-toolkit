"""Verify a portable, held builder input without installing or running a DEB."""
from __future__ import annotations

import datetime as dt
import email.utils
import gzip
import hashlib
import io
import subprocess
import tarfile
import tempfile
from pathlib import Path

MEMBERS = {'InRelease': 1048576, 'Packages.gz': 2097152,
           'assistant.deb': 4194304, 'release-key.gpg': 65536}
INDEX = 'pve-no-subscription/binary-amd64/Packages.gz'
PACKAGE = 'proxmox-auto-install-assistant'


def _require(condition: bool, reason: str) -> None:
    if not condition:
        raise ValueError(reason)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _unpack(raw: bytes) -> dict[str, bytes]:
    _require(type(raw) is bytes and 0 < len(raw) <= 8 * 1024**2, 'archive size')
    result = {}
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:') as archive:
        for member in archive:
            name = member.name
            _require(name in MEMBERS and name not in result and member.isfile(),
                     'archive member')
            _require(0 < member.size <= MEMBERS[name], 'member size')
            result[name] = archive.extractfile(member).read()
            _require(len(result[name]) == member.size, 'short member')
    _require(result.keys() == MEMBERS.keys(), 'missing member')
    return result


def _fields(raw: str) -> dict[str, str]:
    result = {}
    current = None
    for line in raw.splitlines():
        if line.startswith((' ', '\t')):
            _require(current is not None, 'unexpected continuation')
            result[current] += '\n' + line
        elif line:
            current, sep, value = line.partition(':')
            _require(bool(sep and current and current not in result), 'field')
            result[current] = value.lstrip()
    return result


def _signed_release(inputs: dict[str, bytes], pins: dict, root: Path) -> bytes:
    for name, data in inputs.items():
        (root / name).write_bytes(data)
    cmd = ['gpgv', '--homedir', str(root), '--keyring',
           str(root / 'release-key.gpg'), '--status-fd', '1', '--output',
           str(root / 'Release'), str(root / 'InRelease')]
    run = subprocess.run(cmd, capture_output=True, timeout=15, check=True)
    status = [line.split() for line in run.stdout.decode('ascii').splitlines()]
    valid = [row for row in status if row[:2] == ['[GNUPG:]', 'VALIDSIG']]
    _require(len(valid) == 1 and pins['fingerprint'] in
             (valid[0][2], valid[0][-1]), 'signing key mismatch')
    bad = {'BADSIG', 'ERRSIG', 'EXPSIG', 'EXPKEYSIG', 'REVKEYSIG', 'NO_PUBKEY'}
    _require(not any(len(row) > 1 and row[1] in bad for row in status),
             'invalid signature status')
    data = (root / 'Release').read_bytes()
    _require(_sha(data) == pins['release_sha256'], 'release digest')
    return data


def _index(release: bytes, compressed: bytes, now: dt.datetime) -> bytes:
    fields = _fields(release.decode('utf-8'))
    _require(fields['Origin'] == 'Proxmox' and fields['Codename'] == 'trixie',
             'repository identity')
    date = email.utils.parsedate_to_datetime(fields['Date'])
    _require(dt.timedelta(hours=-1) <= now - date <= dt.timedelta(days=14),
             'release freshness')
    if 'Valid-Until' in fields:
        _require(now <= email.utils.parsedate_to_datetime(fields['Valid-Until']),
                 'expired release')
    rows = [line.split() for line in fields['SHA256'].splitlines() if line.strip()]
    matches = [row for row in rows if len(row) == 3 and row[2] == INDEX]
    _require(len(matches) == 1 and matches[0][:2] ==
             [_sha(compressed), str(len(compressed))], 'signed index mismatch')
    with gzip.GzipFile(fileobj=io.BytesIO(compressed)) as stream:
        data = stream.read(64 * 1024**2 + 1)
    _require(len(data) <= 64 * 1024**2, 'expanded index size')
    return data


def _package(index: bytes, pins: dict, root: Path, data: bytes) -> None:
    wanted = pins['package']
    records = [_fields(block) for block in index.decode('utf-8').split('\n\n')
               if block.startswith('Package: ' + PACKAGE + '\n')]
    matches = [r for r in records if r.get('Version') == wanted['Version']
               and r.get('Architecture') == 'amd64']
    _require(len(matches) == 1 and all(matches[0].get(k) == v
                                      for k, v in wanted.items()), 'package record')
    _require(wanted['Package'] == PACKAGE and wanted['SHA256'] == _sha(data)
             and wanted['Size'] == str(len(data)), 'DEB digest/size')
    for field in ('Package', 'Version', 'Architecture'):
        value = subprocess.check_output(
            ['dpkg-deb', '-f', str(root / 'assistant.deb'), field],
            timeout=10, text=True).strip()
        _require(value == wanted[field], 'DEB identity')


def review_input(raw: bytes, pins: dict, now: dt.datetime) -> dict:
    """Reverify exact signed inputs and return held evidence, never authority."""
    result = dict(status='INPUT_REJECTED_HELD', builder_qualified=False,
                  execution_allowed=False, image_creation_allowed=False,
                  installation_allowed=False, publication_allowed=False)
    try:
        _require(now.tzinfo is not None, 'timezone required')
        _require(_sha(raw) == pins['archive_sha256'], 'archive digest')
        inputs = _unpack(raw)
        _require(_sha(inputs['InRelease']) == pins['inrelease_sha256'] and
                 _sha(inputs['Packages.gz']) == pins['index_sha256'], 'input pins')
        with tempfile.TemporaryDirectory(prefix='pvetk-builder-review-') as tmp:
            root = Path(tmp)
            release = _signed_release(inputs, pins, root)
            index = _index(release, inputs['Packages.gz'], now)
            _package(index, pins, root, inputs['assistant.deb'])
        result['status'] = 'AUTHENTICATED_INPUT_HELD'
    except (OSError, ValueError, TypeError, KeyError, EOFError, tarfile.TarError,
            subprocess.SubprocessError, OverflowError):
        pass
    return result
