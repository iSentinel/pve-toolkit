"""Privacy checks for built DEB packages.

The packages are read in memory with ``dpkg-deb``. Nothing is unpacked to
disk and no package script is ever run. Every file inside the package is
searched with the privacy rules, and the package must ship its Debian
``copyright`` file.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import io
from pathlib import Path
import subprocess
import tarfile
import tempfile
from typing import Any, Iterator

if __package__:
    from .package_contract import describe
    from .privacy_rules import AuditError, Finding, Policy, read_bounded_gzip
    from .private_build_check import build, run
    from .private_payload_audit import member_name
else:
    from package_contract import describe
    from privacy_rules import AuditError, Finding, Policy, read_bounded_gzip
    from private_build_check import build, run
    from private_payload_audit import member_name

# dpkg-deb options that print the control part and the file part as tar data.
PARTS = (('control', '--ctrl-tarfile'), ('data', '--fsys-tarfile'))


def deb_part(deb: Path, option: str) -> bytes:
    """Return one tar part of a DEB file, or raise ``AuditError``."""
    try:
        return run(['/usr/bin/dpkg-deb', option, str(deb)])
    except (OSError, subprocess.SubprocessError) as error:
        raise AuditError(f'{deb.name}: package cannot be read') from error


def deb_members(deb: Path, limits: dict[str, int]) -> Iterator[tuple[str, bytes]]:
    """Yield ``(name, bytes)`` for every regular file inside a DEB.

    Names start with ``control/`` or ``data/``. Unsafe names, too many files
    and files that are too large stop the audit with ``AuditError``.
    """
    count = total = 0
    for part, option in PARTS:
        try:
            archive = tarfile.open(fileobj=io.BytesIO(deb_part(deb, option)))
        except tarfile.TarError as error:
            raise AuditError(f'{deb.name}: {part} part cannot be read') from error
        with archive:
            for member in archive:
                count += 1
                total += max(member.size, 0)
                if (count > limits['max_archive_members']
                        or total > limits['max_archive_bytes']
                        or member.size > limits['max_file_bytes']):
                    raise AuditError(f'{deb.name}: package exceeds audit limits')
                try:
                    name = member_name(member)
                except ValueError as error:
                    raise AuditError(f'{deb.name}: unsafe file name') from error
                if member.isfile():
                    yield f'{part}/{name}', archive.extractfile(member).read()


def package_name(members: dict[str, bytes]) -> str:
    """Read the ``Package:`` field from the control file."""
    for line in members.get('control/control', b'').splitlines():
        if line.startswith(b'Package:'):
            return line.split(b':', 1)[1].strip().decode('ascii', 'replace')
    raise AuditError('package has no Package field')


def scan_member(policy: Policy, where: str, name: str, data: bytes) -> list[Finding]:
    """Search one file from a package, unpacking ``.gz`` files first."""
    findings = policy.scan_text(name.encode(), 'name', where)
    if name.endswith('.gz'):
        data = read_bounded_gzip(data, policy.limits['max_file_bytes'])
    return findings + policy.scan_text(data, 'content', where)


def scan_deb(deb: Path, policy: Policy) -> tuple[dict[str, Any], list[Finding]]:
    """Check one DEB file and return its record and the findings.

    The record holds the file name, SHA-256 and the number of files checked.
    A missing ``usr/share/doc/<package>/copyright`` file is a finding.
    """
    members = dict(deb_members(deb, policy.limits))
    name = package_name(members)
    findings = []
    for member, data in members.items():
        findings += scan_member(policy, f'{deb.name}:{member}', member, data)
    if f'data/usr/share/doc/{name}/copyright' not in members:
        findings.append(Finding('license-missing', 'block', deb.name))
    record = {'name': deb.name, 'package': name, 'files': len(members),
              'sha256': hashlib.sha256(deb.read_bytes()).hexdigest()}
    return record, [item for item in findings if not policy.allowed(item)]


@contextmanager
def built_debs(root: Path) -> Iterator[list[Path]]:
    """Build all project packages into a temporary folder and yield the files.

    The existing private build helper is used, so the result matches the
    normal private build. The folder is removed afterwards.
    """
    rows = describe(root)['packages']
    with tempfile.TemporaryDirectory() as tmp:
        debs = []
        for row in rows:
            workdir = Path(tmp) / row['source']
            workdir.mkdir()
            try:
                build(root / row['scope'] / row['source'], workdir)
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                raise AuditError(f"{row['source']}: build failed") from error
            debs.append((workdir / 'private.deb').rename(
                Path(tmp) / f"{row['source']}.deb"))
        yield debs
