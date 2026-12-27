"""Give built packages an increasing version and put them into an installer.

APT compares version numbers only. The source tree always has the same
version, for example ``0.1.0-1+pve9``. A package that is kept for a node gets
the UTC time of its commit in addition: ``0.1.0-1+pve9.20261226045855``. If a
commit is not later than the commits it is based on, because the times are
equal or a clock was wrong, it counts as one second later than the latest of
them. So a build is an upgrade of every build from its own history, and the
same commit always gives the same package.

Commits of two separate branches can still get the same version. Therefore
the field ``Homepage`` of a kept package names the full commit, and
``check_previous`` compares a build with the packages that were given out.
"""
from datetime import datetime, timezone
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
    """Run a Git command that only reads and return its output.

    Local replacements of commits are ignored, so every computer sees the
    same history.
    """
    return subprocess.run(
        ['git', '-C', str(root), *arguments], check=True, timeout=60,
        env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'TZ': 'UTC',
             'GIT_NO_REPLACE_OBJECTS': '1'},
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True).stdout.strip()


def commit_moment(root: Path) -> int:
    """Return the time of the checked-out commit in seconds since 1970.

    The result is always later than for every earlier commit in its history.
    """
    if _git(root, 'rev-parse', '--is-shallow-repository') != 'false':
        raise ValueError('the package version needs the whole Git history; '
                         'run: git fetch --unshallow')
    moments: dict[str, int] = {}
    moment = 0
    # Every line has a commit, its time and the commits it is based on. Those
    # come first, so their results are already known.
    history = _git(root, 'log', '--topo-order', '--reverse', '--format=%H %ct %P')
    for line in history.splitlines():
        commit, own_time, *parents = line.split()
        moment = max([int(own_time), *(moments[parent] + 1 for parent in parents)])
        moments[commit] = moment
    return moment


def build_version(root: Path) -> str:
    """Return the package version for the checked-out commit.

    Changes without a commit are refused: two different packages could
    otherwise get the same version.
    """
    if _git(root, 'status', '--porcelain', '--', *SOURCES):
        raise ValueError('commit the changes in ' + ', '.join(SOURCES)
                         + ' first; the package version is the time of the commit')
    moment = datetime.fromtimestamp(commit_moment(root), timezone.utc)
    return f'{TARGET_VERSION}.{moment:%Y%m%d%H%M%S}'


def build_commit(root: Path) -> str:
    """Return the full ID of the checked-out commit."""
    return _git(root, 'rev-parse', '--verify', 'HEAD')


def _is_older(first: str, second: str) -> bool:
    """Tell whether dpkg sees the first version as older than the second."""
    result = subprocess.run(['/usr/bin/dpkg', '--compare-versions', first, 'lt', second],
                            check=False, timeout=60)
    return result.returncode == 0


def check_previous(folder: Path, version: str, commit: str) -> None:
    """Refuse a build that is not an upgrade of the packages in a folder.

    Packages of the same version are accepted only if they were built from
    the same commit. Their contents are not compared.
    """
    packages = sorted(folder.rglob('pve-toolkit-*.deb'))
    if not packages:
        raise ValueError(f'no earlier packages in {folder}')
    for package in packages:
        fields = [subprocess.run(['/usr/bin/dpkg-deb', '-f', str(package), name],
                                 check=True, timeout=60, stdout=subprocess.PIPE,
                                 text=True).stdout.strip()
                  for name in ('Version', 'Homepage')]
        same = fields[0] == version and fields[1].endswith(f'/tree/{commit}')
        if not same and not _is_older(fields[0], version):
            raise ValueError(f'{version} is not an upgrade of {package.name}')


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
