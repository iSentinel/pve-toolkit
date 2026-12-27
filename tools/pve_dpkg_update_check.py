#!/usr/bin/env python3
"""Update a real PVE installation in a throw-away container and check Core.

Run it as root inside a new Debian 13 container, never on a PVE node: it
installs PVE and Core there and then updates PVE package by package. dpkg
itself must put the Toolkit patches back after every update. After each step
the tool checks that:

* "pve-toolkit-pve-refresh --dry-run" finds every patch at its place and
  Perl accepts the patched files together with the real PVE modules;
* applying the patches once more changes no byte;
* no other file of the PVE packages differs from the shipped one;
* PVE accepts the storage types of pve-toolkit-storage (with --storage). A
  node that does not know a type drops its storages from the configuration.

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
# dpkg keeps the checksums of every installed package here.
DPKG_INFO = Path('/var/lib/dpkg/info')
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
STORAGE_PLUGINS = Path('/usr/share/perl5/PVE/Storage/Custom')
STORAGE_TYPES = {'pvetk-nvme-rdma', 'pvetk-iser'}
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
            pair = {'pve-manager': manager, 'qemu-server': qemu}
            if can_install(*pinned(pair)):
                return pair
    raise RuntimeError('APT cannot install any suitable PVE version')


def installed_versions() -> dict[str, str]:
    """Return the versions that dpkg reports as installed right now.

    APT may update one PVE package because another one needs it, so the
    requested version alone does not say what is on the disk.
    """
    output = required('dpkg-query', '--show',
                      '--showformat=${Package} ${Version}\\n', *MINIMUM)
    versions = dict(line.split() for line in output.splitlines())
    if set(versions) != set(MINIMUM):
        raise RuntimeError(f'unexpected dpkg-query output: {output}')
    return versions


def checksums() -> dict[str, str]:
    """Return the checksum of every patched file."""
    return {path: hashlib.sha256(Path(path).read_bytes()).hexdigest()
            for path in PATCHED}


def changed_files() -> set[str]:
    """Return the PVE package files that differ from the shipped ones.

    dpkg returns 0 with and without differences, and another code when it
    could not check. Without its checksum list a package always looks
    unchanged, so the lists must be there. A failed check must never look
    like "nothing has changed".
    """
    for package in MINIMUM:
        if not (DPKG_INFO / f'{package}.md5sums').is_file():
            raise RuntimeError(f'dpkg has no checksums of {package}')
    result = run('dpkg', '--verify', *MINIMUM)
    if result.returncode or result.stderr.strip():
        raise RuntimeError(f'dpkg --verify failed ({result.returncode}): '
                           f'{result.stderr.strip()}')
    return {line.split()[-1] for line in result.stdout.splitlines()}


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
    return problems + check_storage_types()


def check_storage_types() -> list[str]:
    """Return the Toolkit storage types that this PVE version refuses."""
    if not list(STORAGE_PLUGINS.glob('PVEToolkit*.pm')):
        return []
    result = run('perl', '-MPVE::Storage', '-e',
                 'print join(" ", PVE::Storage::Plugin->lookup_types()->@*)')
    refused = STORAGE_TYPES - set(result.stdout.split())
    return [f'storage type {name} is not accepted: {result.stderr[-500:]}'
            for name in sorted(refused)]


def check_removed() -> list[str]:
    """Return the PVE files that removal did not restore."""
    return [f'not restored: {path}' for path in sorted(changed_files())]


class Report:
    """The results of all steps."""

    def __init__(self) -> None:
        self.rows: list[dict] = []

    def add(self, step: str, problems: list[str],
            result: str | None = None) -> None:
        """Save and print one step with the versions installed after it."""
        result = result or ('FAIL' if problems else 'PASS')
        versions = installed_versions()
        self.rows.append({'step': step, 'result': result,
                          'versions': versions, 'problems': problems})
        logger.info('{} {} {}', result, step, versions)
        for problem in problems:
            logger.error('  {}', problem)


def update_packages(report: Report, versions: dict[str, list[str]]) -> None:
    """Update PVE one version at a time and check Core after each update."""
    for package in MINIMUM:
        for version in versions[package]:
            present = installed_versions()[package]
            # APT may already have installed this version for another package.
            if compare_versions(version, present) <= 0:
                continue
            step = f'{package} {present} -> {version}'
            if not can_install(f'{package}={version}'):
                report.add(step, ['the versions do not fit together'],
                           'NOT_RUN')
                continue
            apt_install(f'{package}={version}')
            report.add(step, wrong_versions({package: version})
                       + check_patched())


def wrong_versions(wanted: dict[str, str]) -> list[str]:
    """Return a problem for every package that has another version."""
    present = installed_versions()
    return [f'{name} is {present[name]}, expected {version}'
            for name, version in wanted.items() if present[name] != version]


def pinned(versions: dict[str, str]) -> list[str]:
    """Return "name=version" arguments, so APT picks no other version."""
    return [f'{name}={version}' for name, version in versions.items()]


def check_updates(core: Path, storage: Path | None = None) -> list[dict]:
    """Run the whole check and return one row for every step."""
    report = Report()
    versions = {package: available(package) for package in MINIMUM}
    start = oldest_start(versions)
    logger.info('Installing PVE: {}', start)
    apt_install(*pinned(start))
    apt_install(str(core.resolve()))
    report.add('install Core', wrong_versions(start) + check_patched())
    apt_install('--reinstall', str(core.resolve()))
    report.add('install Core again', wrong_versions(start) + check_patched())
    if storage:
        apt_install(str(storage.resolve()))
        report.add('install Storage', wrong_versions(start) + check_patched())
    update_packages(report, versions)
    # Works even while the repository has a single suitable version.
    present = installed_versions()
    apt_install('--reinstall', *pinned(present))
    report.add('replace the PVE files with the same versions',
               wrong_versions(present) + check_patched())
    required('apt-get', 'remove', '-y', 'pve-toolkit-core')
    report.add('remove Core', wrong_versions(present) + check_removed())
    return report.rows


def main() -> int:
    """Return 0 when all steps pass, 1 on a failed step, 2 on an error."""
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='Exit codes: 0 no step failed, 1 a step failed, 2 error.')
    parser.add_argument('core', type=Path, help='DEB file of pve-toolkit-core')
    parser.add_argument('--storage', type=Path,
                        help='DEB file of pve-toolkit-storage, checked too')
    parser.add_argument('--output', type=Path, help='save the results as JSON')
    options = parser.parse_args()
    if not any(mark.exists() for mark in CONTAINER_MARKS):
        logger.error('Run this only in a throw-away container: it installs '
                     'and removes packages')
        return 2
    try:
        prepare_container()
        rows = check_updates(options.core, options.storage)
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
