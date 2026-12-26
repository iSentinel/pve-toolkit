#!/usr/bin/env python3
"""Download the PVE packages for pve_update_matrix.py and api_load_check.py.

The list of packages comes from the public Proxmox VE repository. It is
used only when its signature matches the Proxmox release key pinned below,
and every DEB must have the size and checksum from that list. The packages
are only saved to a folder; nothing is installed.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import cmp_to_key
import gzip
import hashlib
from pathlib import Path
import subprocess
import sys
from urllib.request import urlopen

from loguru import logger

sys.path.insert(0, str(Path(__file__).resolve().parent))
from integration_package_provenance import (  # noqa: E402
    MAX_DEB, MAX_INDEX, MAX_KEYRING, MAX_RELEASE, MAX_SIGNATURE,
    paragraphs, verify_signature)

REPOSITORY = 'https://download.proxmox.com/debian/pve'
KEYRING_URL = ('https://enterprise.proxmox.com/debian/'
               'proxmox-archive-keyring-trixie.gpg')
SUITE = 'trixie'
# pve-test gets new versions first, so a problem is seen before release.
COMPONENTS = ('pve-no-subscription', 'pve-test')
# Checksum of the key file and fingerprint of the key that signs trixie.
KEYRING_SHA256 = ('136673be77aba35dcce385b28737689ad64fd785a797e578'
                  '97589aed08db6e45')
SIGNER = '24B30F06ECC1836A4E5EFECBA7BCD1420BFE778E'
TIMEOUT = 60


@dataclass(frozen=True)
class Wanted:
    """Which versions of one package to download."""

    minimum: str
    below: str
    newest_only: bool = False


# Toolkit needs pve-manager 9.3 or newer. The 9.2 versions are here only
# because they show how the patched files change from one update to the next.
# The other packages hold files that only old Toolkit releases patched, or
# are the web server that api_load_check.py runs, so the newest is enough.
PACKAGES = {
    'pve-manager': Wanted('9.2', '10.0'),
    'qemu-server': Wanted('9.2', '10.0'),
    'libpve-storage-perl': Wanted('9.0', '10.0', newest_only=True),
    'libpve-http-server-perl': Wanted('6.0', '7.0', newest_only=True),
    'libpve-common-perl': Wanted('9.0', '10.0', newest_only=True),
}


# The web interface of PVE, for ui_layout_check.js. Only the newest version is
# checked, because that is the one a node gets with its next update.
UI_PACKAGES = {
    'pve-manager': Wanted('9.3', '10.0', newest_only=True),
    'proxmox-widget-toolkit': Wanted('5.0', '6.0', newest_only=True),
    'libjs-extjs': Wanted('7.0', '8.0', newest_only=True),
    'libjs-qrcodejs': Wanted('1.0', '3.0', newest_only=True),
    'pve-i18n': Wanted('3.0', '4.0', newest_only=True),
}

# The Perl modules that the native tests of the optional UPS package load:
# the permission checks, the REST handler and the files that Core patches.
UPS_PACKAGES = {
    'pve-manager': Wanted('9.3', '10.0', newest_only=True),
    'libpve-common-perl': Wanted('9.0', '10.0', newest_only=True),
    'libpve-access-control': Wanted('9.0', '10.0', newest_only=True),
}


def compare_versions(left: str, right: str) -> int:
    """Compare two Debian versions with dpkg; return -1, 0 or 1."""
    def holds(relation: str) -> bool:
        command = ['dpkg', '--compare-versions', left, relation, right]
        return subprocess.run(command, check=False).returncode == 0
    if holds('lt'):
        return -1
    return 1 if holds('gt') else 0


def fetch(url: str, limit: int) -> bytes:
    """Download one file and refuse it when it is larger than expected."""
    with urlopen(url, timeout=TIMEOUT) as answer:
        data = answer.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f'{url} is larger than {limit} bytes')
    return data


def release_checksum(release: bytes, name: str) -> str:
    """Return the SHA-256 that the Release file lists for one index."""
    for line in paragraphs(release)[0].get('sha256', '').splitlines():
        fields = line.split()
        if len(fields) == 3 and fields[2] == name:
            return fields[0]
    raise ValueError(f'{name} is not listed in the Release file')


def check_digest(data: bytes, expected: str, name: str) -> None:
    """Stop when downloaded bytes do not have the listed checksum."""
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f'checksum of {name} does not match')


def signed_indexes(repository: str) -> list[bytes]:
    """Return the package lists after checking the Proxmox signature."""
    base = f'{repository}/dists/{SUITE}'
    release = fetch(f'{base}/Release', MAX_RELEASE)
    verify_signature(
        release, fetch(f'{base}/Release.gpg', MAX_SIGNATURE),
        fetch(KEYRING_URL, MAX_KEYRING), keyring_pin=KEYRING_SHA256,
        signer=SIGNER, now=datetime.now(timezone.utc))
    indexes = []
    for component in COMPONENTS:
        name = f'{component}/binary-amd64/Packages.gz'
        packed = fetch(f'{base}/{name}', MAX_INDEX)
        check_digest(packed, release_checksum(release, name), name)
        indexes.append(gzip.decompress(packed))
    return indexes


def select(rows: list[dict[str, str]], name: str,
           wanted: Wanted) -> list[dict[str, str]]:
    """Return the wanted versions of one package, oldest first."""
    # Both components can list the same version; keep it once.
    versions = {row['version']: row for row in rows
                if row.get('package') == name}
    found = [row for version, row in versions.items()
             if compare_versions(version, wanted.minimum) >= 0
             and compare_versions(version, wanted.below) < 0]
    found.sort(key=cmp_to_key(
        lambda a, b: compare_versions(a['version'], b['version'])))
    if not found:
        raise ValueError(f'the repository has no suitable {name}')
    return found[-1:] if wanted.newest_only else found


def download(repository: str, folder: Path,
             packages: dict[str, Wanted]) -> list[Path]:
    """Save every wanted DEB; files already present are checked again."""
    rows = [row for index in signed_indexes(repository)
            for row in paragraphs(index)]
    folder.mkdir(parents=True, exist_ok=True)
    saved = []
    for name, wanted in packages.items():
        for row in select(rows, name, wanted):
            target = folder / Path(row['filename']).name
            if target.exists():
                data = target.read_bytes()
            else:
                data = fetch(f"{repository}/{row['filename']}", MAX_DEB)
            check_digest(data, row['sha256'], target.name)
            target.write_bytes(data)
            logger.info('{} {}', name, row['version'])
            saved.append(target)
    return saved


def main() -> int:
    """Download the packages; return 0 on success and 2 on an error."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path, help='where to save the DEBs')
    parser.add_argument('--repository', default=REPOSITORY,
                        help='address of the PVE repository (%(default)s)')
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument('--ui', action='store_true',
                        help='get the PVE web interface for '
                             'ui_layout_check.js instead')
    choice.add_argument('--ups', action='store_true',
                        help='get the PVE Perl modules for the native '
                             'tests of the UPS package instead')
    options = parser.parse_args()
    wanted = (UI_PACKAGES if options.ui
              else UPS_PACKAGES if options.ups else PACKAGES)
    try:
        saved = download(options.repository, options.folder, wanted)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        logger.error('Download failed: {}', exc)
        return 2
    logger.info('{} packages are ready in {}', len(saved), options.folder)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
