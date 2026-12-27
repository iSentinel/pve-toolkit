#!/usr/bin/env python3
"""Build every DEB twice and compare the results.

By default no package file is kept. With ``--output DIR`` the first build of
each published package is copied to DIR under its normal Debian file name, so
it can be installed on a lab node. ``--installer DIR`` creates a folder with
the installer and these packages. Kept packages have the time of the commit in
their version, and it grows with every commit, so APT sees a later build as an
upgrade. Their field Homepage names the full commit, so the source is always
clear. ``--previous DIR`` compares the version with packages given out before.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

if __package__:
    from .package_contract import describe, TARGET_VERSION
    from .package_release import (build_commit, build_version, check_previous,
                                  set_source, set_version, write_installer)
else:
    from package_contract import describe, TARGET_VERSION
    from package_release import (build_commit, build_version, check_previous,
                                 set_source, set_version, write_installer)

EPOCH = '1795824000'
SCRIPTS = ('preinst', 'postinst', 'prerm', 'postrm')
# Group and other write bits come from the umask of the machine that made the
# checkout (umask 002 gives 0664 and 0775). They are ignored when the source
# tree is checked and removed when the package is staged.
UMASK_BITS = 0o022
# Folders of the published packages, which --output keeps: the five standard
# packages and the optional UPS package. The QA package is internal.
PUBLISHED_SCOPES = ('source/pve9', 'addons/ups')


def check_script(path: Path) -> None:
    """Require a shell maintainer script that its owner may run.

    The packages are no longer held: these scripts run when the package is
    installed, upgraded or removed. The check only makes sure that dpkg can
    start them.
    """
    lines = path.read_text().splitlines()
    if (not lines or lines[0] not in ('#!/bin/sh', '#!/bin/bash')
            or path.stat().st_mode & 0o777 & ~UMASK_BITS != 0o755):
        raise ValueError('maintainer script needs a shell line and mode 0755')


def validate_tree(package: Path) -> None:
    """Refuse links, special files, unusual modes and unexpected control scripts."""
    for path in [package, *package.rglob('*')]:
        mode = path.lstat().st_mode & 0o7777 & ~UMASK_BITS
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise ValueError('unsupported payload entry')
        allowed = (0o755, 0o2755) if path.is_dir() else (0o644, 0o755)
        if mode not in allowed:
            raise ValueError('unexpected payload mode')
    allowed_control = {*SCRIPTS, 'control', 'conffiles', 'triggers'}
    if any(p.name not in allowed_control or not p.is_file()
           for p in (package / 'DEBIAN').iterdir()):
        raise ValueError('unexpected control entry')
    for name in SCRIPTS:
        if (package / 'DEBIAN' / name).exists():
            check_script(package / 'DEBIAN' / name)


def run(command: list[str]) -> bytes:
    """Use a fixed tool, deterministic environment, and finite deadline."""
    env = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'TZ': 'UTC',
           'SOURCE_DATE_EPOCH': EPOCH}
    return subprocess.run(command, check=True, timeout=60, env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout


def package_mode(path: Path) -> int:
    """Return the mode an entry gets inside the package.

    Folders and files that their owner may execute get 0755, all other
    files get 0644. This way the package does not depend on the umask of
    the machine that builds it.
    """
    if path.is_dir() or path.stat().st_mode & 0o100:
        return 0o755
    return 0o644


def prepare(package: Path, target: Path, version: str = TARGET_VERSION,
            commit: str | None = None) -> None:
    """Copy inputs, set version and commit, normalize mode/mtime in staging only."""
    shutil.copytree(package, target)
    set_version(target / 'DEBIAN/control', version)
    if commit:
        set_source(target / 'DEBIAN/control', commit)
    for path in [target, *target.rglob('*')]:
        path.chmod(package_mode(path))
        os.utime(path, (int(EPOCH), int(EPOCH)))


def build(package: Path, directory: Path, version: str = TARGET_VERSION,
          commit: str | None = None) -> dict:
    """Build and inspect archive metadata, without running package scripts."""
    staged = directory / 'tree'
    prepare(package, staged, version, commit)
    archive = directory / 'private.deb'
    run(['/usr/bin/dpkg-deb', '--root-owner-group', '--uniform-compression',
         '-Zxz', '-z6', '--threads-max=1', '--build', str(staged), str(archive)])
    for field, expected in [('Package', package.name), ('Version', version),
                            ('Architecture', 'all')]:
        got = run(['/usr/bin/dpkg-deb', '-f', str(archive), field]).decode().strip()
        if got != expected:
            raise ValueError('archive metadata mismatch')
    control = directory / 'control'
    run(['/usr/bin/dpkg-deb', '-e', str(archive), str(control)])
    for name in SCRIPTS:
        source = package / 'DEBIAN' / name
        copied = control / name
        if source.exists() != copied.exists() or (
                source.exists() and copied.read_bytes() != source.read_bytes()):
            raise ValueError('archive lifecycle script mismatch')
    return {'sha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
            'bytes': archive.stat().st_size}


def deb_name(package: Path, version: str = TARGET_VERSION) -> str:
    """Return the Debian file name, for example pve-toolkit-core_0.1.0-1+pve9_all.deb."""
    return f'{package.name}_{version}_all.deb'


def check(root: Path, output: Path | None = None,
          version: str = TARGET_VERSION, commit: str | None = None) -> dict:
    """Compare two isolated builds of every package.

    When ``output`` is given, the first archive of each published package is
    copied there; otherwise all archives are deleted with their temporary
    folders.
    """
    if not (root / 'VERSION').is_file():
        raise ValueError('not a source folder of PVE Toolkit')
    rows = describe(root)['packages']
    results = []
    for row in rows:
        package = root / row['scope'] / row['source']
        validate_tree(package)
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            first = build(package, Path(a), version, commit)
            second = build(package, Path(b), version, commit)
            keep = output is not None and row['scope'] in PUBLISHED_SCOPES
            if keep and first == second:
                output.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(Path(a) / 'private.deb', output / deb_name(package, version))
        results.append({'package': package.name, **first,
                        'reproducible': first == second})
    return {'packages': results, 'reproducible': all(r['reproducible'] for r in results),
            'epoch': EPOCH, 'builder': run(['/usr/bin/dpkg-deb', '--version']).decode().splitlines()[0],
            'version': version, 'commit': commit, 'publication_allowed': False,
            'archives_retained': output is not None}


def run_check(root: Path, output: Path | None, installer: Path | None,
              previous: Path | None = None) -> dict:
    """Build all packages; keep the DEB files or a complete installer."""
    if not output and not installer:
        if previous:
            raise ValueError('--previous needs --output or --installer')
        return check(root)
    version, commit = build_version(root), build_commit(root)
    if previous:
        check_previous(previous, version, commit)
    if not installer:
        return check(root, output, version, commit)
    with tempfile.TemporaryDirectory() as folder:
        packages = output or Path(folder)
        result = check(root, packages, version, commit)
        if result['reproducible']:
            write_installer(root, packages, installer, version)
    return result


def build_parser() -> argparse.ArgumentParser:
    """Create the command-line parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True,
                        help='source checkout of PVE Toolkit')
    parser.add_argument('--output', type=Path,
                        help='keep the built DEB files in this folder')
    parser.add_argument('--installer', type=Path,
                        help='create this folder with install.sh and the packages')
    parser.add_argument('--previous', type=Path,
                        help='stop unless the build is an upgrade of all packages '
                             'in this folder')
    return parser


def main() -> int:
    """Report build results; exit 0 only when every package is reproducible."""
    args = build_parser().parse_args()
    output, installer, previous = (
        path.resolve() if path else None
        for path in (args.output, args.installer, args.previous))
    try:
        result = run_check(args.root.resolve(), output, installer, previous)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        detail = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        print(json.dumps({'reproducible': False, 'error': 'private build check failed',
                          'detail': detail, 'publication_allowed': False}))
        return 2
    print(json.dumps(result, indent=2))
    return 0 if result['reproducible'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
