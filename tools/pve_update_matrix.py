#!/usr/bin/env python3
"""Check the Toolkit patches against real PVE packages of several versions.

The tool takes a folder with DEB files (see pve_package_source.py), unpacks
only the patched PVE files into a temporary folder and runs the real Core
integration code there. It starts with the oldest version of every package
and then updates one package at a time, like APT does on a node. After every
step it checks that:

* every patch is at its place;
* installing again gives exactly the same bytes, so files never grow;
* removing gives back the bytes that PVE shipped.

Nothing outside the temporary folder is changed. Perl syntax is not checked
here, because that needs all PVE Perl modules.
"""
from __future__ import annotations

import argparse
from functools import cmp_to_key
import importlib.util
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
from types import ModuleType

from loguru import logger

sys.path.insert(0, str(Path(__file__).resolve().parent))
from integration_package_provenance import OWNERS  # noqa: E402
from pve_package_source import compare_versions  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INTEGRATION = (ROOT / 'source/pve9/pve-toolkit-core/usr/share/pve-toolkit'
               / 'integration.py')
SCHEMA = 'pve-toolkit/pve-update-matrix/1'
# Paths in integration.py that must point into the temporary folder.
PATH_NAMES = ('UI', 'OPTIONAL_UI_DIR', 'NODES', 'SCAN', 'HTTP', 'QEMU',
              'VZDUMP', 'PLATFORM', 'DPKG_INFO', 'BACKUP_ROOT')
REPEATS = 3


def load_integration(root: Path) -> ModuleType:
    """Load the Core integration code with all its paths below ``root``."""
    spec = importlib.util.spec_from_file_location('matrix_core', INTEGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def inside(path: Path) -> Path:
        return root / path.relative_to('/')

    module.ANCHOR_LIMITS = {
        inside(path): limit for path, limit in module.ANCHOR_LIMITS.items()}
    for name in PATH_NAMES:
        setattr(module, name, inside(getattr(module, name)))
    module.BACKUP_ROOT.parent.mkdir(parents=True, exist_ok=True)
    # The Perl modules of PVE are not here; see the module docstring.
    module._perl_check = lambda path: None
    return module


def package_identity(deb: Path) -> tuple[str, str]:
    """Return the package name and version written inside a DEB."""
    result = subprocess.run(
        ['dpkg-deb', '--show', '--showformat=${Package} ${Version}',
         str(deb)], capture_output=True, text=True, check=True, timeout=60)
    name, version = result.stdout.split()
    return name, version


def patched_files(deb: Path, package: str) -> dict[str, bytes]:
    """Read the files of one DEB that Toolkit patches now or did before."""
    result = subprocess.run(['dpkg-deb', '--fsys-tarfile', str(deb)],
                            capture_output=True, check=True, timeout=120)
    files = {}
    with tarfile.open(fileobj=io.BytesIO(result.stdout)) as archive:
        for path, owner in OWNERS.items():
            if owner == package:
                files[path] = archive.extractfile('.' + path).read()
    return files


def load_packages(folder: Path) -> dict[str, list[tuple[str, dict]]]:
    """Return (version, files) of every package, oldest version first."""
    packages = {name: [] for name in OWNERS.values()}
    for deb in sorted(folder.glob('*.deb')):
        name, version = package_identity(deb)
        if name in packages:
            packages[name].append((version, patched_files(deb, name)))
    for name, versions in packages.items():
        if not versions:
            raise ValueError(f'no {name} package in {folder}')
        versions.sort(key=cmp_to_key(
            lambda a, b: compare_versions(a[0], b[0])))
    return packages


class Node:
    """The patched PVE files of one imaginary node in a temporary folder."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.core = load_integration(root)
        self.stock: dict[str, bytes] = {}

    def unpack(self, files: dict[str, bytes]) -> None:
        """Replace files with the shipped ones, as dpkg does."""
        self.stock.update(files)
        for path, data in files.items():
            target = self.root / path.lstrip('/')
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

    def current(self) -> dict[str, bytes]:
        """Return the present content of every file."""
        return {path: (self.root / path.lstrip('/')).read_bytes()
                for path in self.stock}

    def _install(self) -> None:
        """Apply all patches and check their places.

        Core names a safety copy after the second and the process, because
        on a node every install is a new process. Here one process installs
        many times, so the old copies are deleted first.
        """
        shutil.rmtree(self.core.BACKUP_ROOT, ignore_errors=True)
        self.core.install_all()

    def check(self) -> list[str]:
        """Install, repeat, remove and install again; return the problems."""
        try:
            self._install()
            first = self.current()
            problems = []
            for _ in range(REPEATS):
                self._install()
            problems += self._differences(first, 'changed by a repeat install')
            shutil.rmtree(self.core.BACKUP_ROOT, ignore_errors=True)
            self.core.remove_all()
            problems += self._differences(
                self.stock, 'not restored by removal')
            self._install()
            problems += self._differences(first, 'differs after reinstall')
        except (OSError, RuntimeError) as exc:
            return [str(exc).replace(str(self.root), '')]
        return problems

    def _differences(self, expected: dict[str, bytes],
                     reason: str) -> list[str]:
        """Name every file whose bytes are not the expected ones."""
        return [f'{path}: {reason}' for path, data in self.current().items()
                if data != expected[path]]


def run_matrix(packages: dict[str, list[tuple[str, dict]]]) -> list[dict]:
    """Walk from the oldest to the newest versions; return one row a step."""
    rows = []
    with tempfile.TemporaryDirectory(prefix='pve-matrix-') as folder:
        node = Node(Path(folder))
        installed = {}
        for name, versions in packages.items():
            installed[name] = versions[0][0]
            node.unpack(versions[0][1])

        def record(step: str) -> None:
            problems = node.check()
            rows.append({'step': step, 'versions': dict(installed),
                         'result': 'FAIL' if problems else 'PASS',
                         'problems': problems})

        record('first install')
        for name, versions in packages.items():
            for version, files in versions[1:]:
                step = f'{name} {installed[name]} -> {version}'
                installed[name] = version
                node.unpack(files)
                record(step)
    return rows


def main() -> int:
    """Return 0 when all steps pass, 1 on a failed step, 2 on an error."""
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='Exit codes: 0 all steps passed, 1 a step failed, 2 error.')
    parser.add_argument('folder', type=Path, help='folder with PVE DEB files')
    parser.add_argument('--output', type=Path, help='save the results as JSON')
    options = parser.parse_args()
    try:
        rows = run_matrix(load_packages(options.folder))
        if options.output:
            report = {'schema': SCHEMA, 'perl_syntax': 'NOT_RUN',
                      'steps': rows}
            options.output.write_text(json.dumps(report, indent=2) + '\n')
    except (KeyError, OSError, ValueError, subprocess.SubprocessError,
            tarfile.TarError) as exc:
        logger.error('The check could not run: {}', exc)
        return 2
    for row in rows:
        logger.info('{} {}', row['result'], row['step'])
        for problem in row['problems']:
            logger.error('  {}', problem)
    return int(any(row['problems'] for row in rows))


if __name__ == '__main__':
    raise SystemExit(main())
