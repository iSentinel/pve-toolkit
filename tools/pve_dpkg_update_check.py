#!/usr/bin/env python3
"""Update a real PVE installation in a throw-away container and check Core.

Run it as root inside a new Debian 13 container, never on a PVE node: it
installs PVE and Core there and then updates PVE package by package. dpkg
itself must put the Toolkit patches back after every update. After each step
the tool checks that:

* "pve-toolkit-pve-refresh --dry-run" finds every patch at its place and
  Perl accepts the patched files together with the real PVE modules;
* applying the patches once more changes no byte;
* no other file of the PVE packages differs from the shipped one.

At the end Core is removed and all PVE files must be the shipped ones again.
No service is started in the container.
"""
from __future__ import annotations

import argparse
from functools import cmp_to_key
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from loguru import logger

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pve_package_source import (  # noqa: E402
    COMPONENTS, KEYRING_SHA256, KEYRING_URL, REPOSITORY, SUITE,
    check_digest, compare_versions, fetch)
from integration_package_provenance import MAX_KEYRING  # noqa: E402

SCHEMA = 'pve-toolkit/pve-dpkg-update/1'
KEYRING = Path('/usr/share/keyrings/proxmox-archive-keyring.gpg')
SOURCES = Path('/etc/apt/sources.list.d/pve.sources')
POLICY = Path('/usr/sbin/policy-rc.d')
# Files that Docker and Podman create in every container.
CONTAINER_MARKS = (Path('/.dockerenv'), Path('/run/.containerenv'))
# The oldest versions that Core can be installed with.
MINIMUM = {'pve-manager': '9.3', 'qemu-server': '9.2'}
PATCHED = ('/usr/share/pve-manager/index.html.tpl',
           '/usr/share/perl5/PVE/API2/Nodes.pm',
           '/usr/share/perl5/PVE/API2/Qemu.pm',
           '/usr/share/perl5/PVE/VZDump/QemuServer.pm')
REFRESH = 'pve-toolkit-pve-refresh'
TIMEOUT = 900


def run(*command: str) -> subprocess.CompletedProcess:
    """Run one command without questions and return its result."""
    environment = {**os.environ, 'DEBIAN_FRONTEND': 'noninteractive',
                   'LC_ALL': 'C.UTF-8'}
    return subprocess.run(command, env=environment, capture_output=True,
                          text=True, timeout=TIMEOUT, check=False)


def required(*command: str) -> str:
    """Run a command that must succeed and return its output."""
    result = run(*command)
    if result.returncode:
        text = (result.stdout + result.stderr)[-3000:]
        raise RuntimeError(f"{' '.join(command)} failed:\n{text}")
    return result.stdout


def prepare_container() -> None:
    """Add the PVE repository and forbid the start of services."""
    keyring = fetch(KEYRING_URL, MAX_KEYRING)
    check_digest(keyring, KEYRING_SHA256, KEYRING_URL)
    KEYRING.write_bytes(keyring)
    SOURCES.write_text(
        f'Types: deb\nURIs: {REPOSITORY}\nSuites: {SUITE}\n'
        f"Components: {' '.join(COMPONENTS)}\nSigned-By: {KEYRING}\n")
    # Debian packages ask this script before they start a service.
    POLICY.write_text('#!/bin/sh\nexit 101\n')
    POLICY.chmod(0o755)
    required('apt-get', 'update')


def available(package: str) -> list[str]:
    """Return the suitable versions in the repository, oldest first."""
    rows = required('apt-cache', 'madison', package).splitlines()
    versions = {row.split('|')[1].strip() for row in rows}
    return sorted((version for version in versions
                   if compare_versions(version, MINIMUM[package]) >= 0),
                  key=cmp_to_key(compare_versions))


def apt_install(*packages: str) -> None:
    """Install packages; the output is shown only after a failure."""
    required('apt-get', 'install', '-y', '--no-install-recommends', *packages)


def can_install(*packages: str) -> bool:
    """Ask APT whether these versions fit together; install nothing."""
    return run('apt-get', 'install', '--simulate', '--no-install-recommends',
               *packages).returncode == 0


def oldest_start(versions: dict[str, list[str]]) -> dict[str, str]:
    """Return the oldest pair of package versions that APT can install."""
    for manager in versions['pve-manager']:
        for qemu in versions['qemu-server']:
            if can_install(f'pve-manager={manager}', f'qemu-server={qemu}'):
                return {'pve-manager': manager, 'qemu-server': qemu}
    raise RuntimeError('APT cannot install any suitable PVE version')


def checksums() -> dict[str, str]:
    """Return the checksum of every patched file."""
    return {path: hashlib.sha256(Path(path).read_bytes()).hexdigest()
            for path in PATCHED}


def changed_files() -> set[str]:
    """Return the PVE package files that differ from the shipped ones."""
    # dpkg returns 1 when it finds differences; its text is what matters.
    output = run('dpkg', '--verify', *MINIMUM).stdout
    return {line.split()[-1] for line in output.splitlines()}


def check_patched() -> list[str]:
    """Return the problems found while Core is installed."""
    problems = []
    result = run(REFRESH, '--dry-run')
    if result.returncode:
        problems.append(f'patches are missing: {result.stderr[-500:]}')
    before = checksums()
    if run(REFRESH, '--no-restart').returncode or checksums() != before:
        problems.append('applying the patches again changed the files')
    if changed_files() != set(PATCHED):
        problems.append(f'unexpected changes: {sorted(changed_files())}')
    return problems


def check_removed() -> list[str]:
    """Return the PVE files that removal did not restore."""
    return [f'not restored: {path}' for path in sorted(changed_files())]


class Report:
    """The results of all steps."""

    def __init__(self) -> None:
        self.rows: list[dict] = []

    def add(self, step: str, problems: list[str]) -> None:
        """Save and print the result of one step."""
        result = 'FAIL' if problems else 'PASS'
        self.rows.append({'step': step, 'result': result,
                          'problems': problems})
        logger.info('{} {}', result, step)
        for problem in problems:
            logger.error('  {}', problem)

    def skip(self, step: str) -> None:
        """Save an update that APT does not allow with these versions."""
        self.rows.append({'step': step, 'result': 'NOT_RUN',
                          'problems': ['the versions do not fit together']})
        logger.warning('NOT_RUN {}', step)


def update_packages(report: Report, versions: dict[str, list[str]],
                    installed: dict[str, str]) -> None:
    """Update PVE one version at a time and check Core after each update."""
    for package, start in installed.items():
        present = start
        for version in versions[package][versions[package].index(start) + 1:]:
            step = f'{package} {present} -> {version}'
            if not can_install(f'{package}={version}'):
                report.skip(step)
                continue
            apt_install(f'{package}={version}')
            present = version
            report.add(step, check_patched())


def check_updates(core: Path) -> list[dict]:
    """Run the whole check and return one row for every step."""
    report = Report()
    versions = {package: available(package) for package in MINIMUM}
    installed = oldest_start(versions)
    logger.info('Installing PVE: {}', installed)
    apt_install(*(f'{name}={value}' for name, value in installed.items()))
    apt_install(str(core.resolve()))
    report.add('install Core', check_patched())
    apt_install('--reinstall', str(core.resolve()))
    report.add('install Core again', check_patched())
    update_packages(report, versions, installed)
    # Works even while the repository has a single suitable version.
    apt_install('--reinstall', *MINIMUM)
    report.add('replace the PVE files with the same versions',
               check_patched())
    required('apt-get', 'remove', '-y', 'pve-toolkit-core')
    report.add('remove Core', check_removed())
    return report.rows


def main() -> int:
    """Return 0 when all steps pass, 1 on a failed step, 2 on an error."""
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='Exit codes: 0 no step failed, 1 a step failed, 2 error.')
    parser.add_argument('core', type=Path, help='DEB file of pve-toolkit-core')
    parser.add_argument('--output', type=Path, help='save the results as JSON')
    options = parser.parse_args()
    if not any(mark.exists() for mark in CONTAINER_MARKS):
        logger.error('Run this only in a throw-away container: it installs '
                     'and removes packages')
        return 2
    try:
        prepare_container()
        rows = check_updates(options.core)
        if options.output:
            options.output.write_text(
                json.dumps({'schema': SCHEMA, 'steps': rows}, indent=2) + '\n')
    except (OSError, RuntimeError, ValueError,
            subprocess.SubprocessError) as exc:
        logger.error('The check could not run: {}', exc)
        return 2
    return int(any(row['result'] == 'FAIL' for row in rows))


if __name__ == '__main__':
    raise SystemExit(main())
