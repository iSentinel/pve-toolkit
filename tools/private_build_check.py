#!/usr/bin/env python3
"""Build every private DEB twice and compare the results.

By default no package file is kept. With ``--output DIR`` the first build of
each standard package is copied to DIR under its normal Debian file name, so
it can be installed on a lab node. Publication stays on hold (see
PUBLICATION_HOLD).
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
else:
    from package_contract import describe, TARGET_VERSION

EPOCH = '1795824000'
SCRIPTS = ('preinst', 'postinst', 'prerm', 'postrm')
# Group and other write bits come from the umask of the machine that made the
# checkout (umask 002 gives 0664 and 0775). They are ignored when the source
# tree is checked and removed when the package is staged.
UMASK_BITS = 0o022
# Only the five standard packages are kept with --output. The optional QA
# package still refuses to install.
STANDARD_SCOPE = 'source/pve9'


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


def prepare(package: Path, target: Path) -> None:
    """Copy inputs and normalize mode/mtime in temporary staging only."""
    shutil.copytree(package, target)
    for path in [target, *target.rglob('*')]:
        path.chmod(package_mode(path))
        os.utime(path, (int(EPOCH), int(EPOCH)))


def build(package: Path, directory: Path) -> dict:
    """Build and inspect archive metadata, without running package scripts."""
    staged = directory / 'tree'
    prepare(package, staged)
    archive = directory / 'private.deb'
    run(['/usr/bin/dpkg-deb', '--root-owner-group', '--uniform-compression',
         '-Zxz', '-z6', '--threads-max=1', '--build', str(staged), str(archive)])
    for field, expected in [('Package', package.name), ('Version', TARGET_VERSION),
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


def deb_name(package: Path) -> str:
    """Return the Debian file name, for example pve-toolkit-core_0.1.0-1+pve9_all.deb."""
    return f'{package.name}_{TARGET_VERSION}_all.deb'


def check(root: Path, output: Path | None = None) -> dict:
    """Compare two isolated builds of every package.

    When ``output`` is given, the first archive of each standard package is
    copied there; otherwise all archives are deleted with their temporary
    folders.
    """
    if not (root / 'PUBLICATION_HOLD').is_file():
        raise ValueError('private checkpoint marker required')
    rows = describe(root)['packages']
    results = []
    for row in rows:
        package = root / row['scope'] / row['source']
        validate_tree(package)
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            first = build(package, Path(a))
            second = build(package, Path(b))
            keep = output is not None and row['scope'] == STANDARD_SCOPE
            if keep and first == second:
                output.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(Path(a) / 'private.deb', output / deb_name(package))
        results.append({'package': package.name, **first,
                        'reproducible': first == second})
    return {'packages': results, 'reproducible': all(r['reproducible'] for r in results),
            'epoch': EPOCH, 'builder': run(['/usr/bin/dpkg-deb', '--version']).decode().splitlines()[0],
            'publication_allowed': False,
            'archives_retained': output is not None}


def main() -> int:
    """Report build results; exit 0 only when every package is reproducible."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True,
                        help='source checkout that contains PUBLICATION_HOLD')
    parser.add_argument('--output', type=Path,
                        help='keep the built DEB files in this folder')
    args = parser.parse_args()
    output = args.output.resolve() if args.output else None
    try:
        result = check(args.root.resolve(), output)
    except (OSError, ValueError, subprocess.SubprocessError):
        print(json.dumps({'reproducible': False, 'error': 'private build check failed',
                          'publication_allowed': False}))
        return 2
    print(json.dumps(result, indent=2))
    return 0 if result['reproducible'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
