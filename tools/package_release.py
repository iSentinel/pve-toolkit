"""Give built packages an increasing version and put them into an installer.

APT compares version numbers only. The source tree always has the same
version, for example ``0.1.0-1+pve9``. A package that is kept for a node gets
the UTC time of its commit in addition: ``0.1.0-1+pve9.20261226045855``. So a
build with a later commit time is an upgrade, and the same commit always gives
the same package.

Two commits can have the same time. The version alone is therefore not enough
to find the source, and the field ``Homepage`` of a kept package names the
full commit.
"""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

if __package__:
    from .package_contract import TARGET_VERSION
else:
    from package_contract import TARGET_VERSION

# Folders with files that go into the packages or the installer.
SOURCES = ('source', 'addons', 'installer')
INSTALLER_FILES = ('install.py', 'install.sh')


def _git(root: Path, *arguments: str) -> str:
    """Run a Git command that only reads and return its output."""
    return subprocess.run(
        ['git', '-C', str(root), *arguments], check=True, timeout=60,
        env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'TZ': 'UTC'},
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True).stdout.strip()


def build_version(root: Path) -> str:
    """Return the package version for the checked-out commit.

    Changes without a commit are refused: two different packages could
    otherwise get the same version.
    """
    if _git(root, 'status', '--porcelain', '--', *SOURCES):
        raise ValueError('commit the changes in ' + ', '.join(SOURCES)
                         + ' first; the package version is the time of the commit')
    moment = _git(root, 'log', '-1', '--format=%cd', '--date=format-local:%Y%m%d%H%M%S')
    return f'{TARGET_VERSION}.{moment}'


def build_commit(root: Path) -> str:
    """Return the full ID of the checked-out commit."""
    return _git(root, 'rev-parse', '--verify', 'HEAD')


def set_source(control: Path, commit: str) -> None:
    """Let the field Homepage of a staged package name the exact commit."""
    text = control.read_text()
    text, count = re.subn(r'^(Homepage: https://\S+)$', rf'\1/tree/{commit}',
                          text, flags=re.MULTILINE)
    if count != 1:
        raise ValueError('control file does not have one Homepage field')
    control.write_text(text)


def set_version(control: Path, version: str) -> None:
    """Replace the version in the control file of a staged package."""
    old = f'\nVersion: {TARGET_VERSION}\n'
    text = control.read_text()
    if text.count(old) != 1:
        raise ValueError('control file does not have the expected version')
    control.write_text(text.replace(old, f'\nVersion: {version}\n'))


def _installer_manifest(root: Path, version: str) -> dict:
    """Return the installer manifest with the file names of this build."""
    text = (root / 'installer/standard/manifest.json').read_text()
    return json.loads(text.replace(f'_{TARGET_VERSION}_all.deb', f'_{version}_all.deb'))


def write_installer(root: Path, packages: Path, target: Path, version: str) -> None:
    """Create a new folder with the installer, the packages and checksums."""
    manifest = _installer_manifest(root, version)
    names = [manifest['core_package'],
             *(module['file'] for module in manifest['modules'].values())]
    target.mkdir(parents=True)
    for folder in ('packages', 'checksums'):
        (target / folder).mkdir()
    for name in INSTALLER_FILES:
        shutil.copy(root / 'installer/standard' / name, target / name)
    (target / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    lines = []
    for name in names:
        shutil.copyfile(packages / name, target / 'packages' / name)
        digest = hashlib.sha256((packages / name).read_bytes()).hexdigest()
        lines.append(f'{digest}  packages/{name}\n')
    (target / 'checksums/SHA256SUMS').write_text(''.join(lines))
