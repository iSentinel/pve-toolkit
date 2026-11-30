#!/usr/bin/env python3
"""Exercise guarded private DEBs in disposable local amd64 dpkg chroots."""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile

if __package__:
    from .package_contract import describe
    from .private_build_check import build, validate_tree
    from .private_payload_audit import payload_paths
else:
    from package_contract import describe
    from private_build_check import build, validate_tree
    from private_payload_audit import payload_paths

SHELL_FILES = ('/bin/sh', '/bin/bash',
               '/lib/x86_64-linux-gnu/libc.so.6',
               '/lib/x86_64-linux-gnu/libtinfo.so.6',
               '/lib64/ld-linux-x86-64.so.2')
REFUSAL = 'ERROR: private development checkpoint; package lifecycle is not qualified.'


def prepare_root(root: Path) -> None:
    """Create an empty dpkg database and the minimum local shell runtime."""
    db = root / 'var/lib/dpkg'
    (db / 'updates').mkdir(parents=True)
    (db / 'status').touch()
    for source in SHELL_FILES:
        target = root / source.lstrip('/')
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        target.chmod(0o755)


def verify_result(code: int, stderr: str, status: str, unpacked: list[str],
                  package: str) -> dict:
    """Require the exact preinst refusal, uninstalled state and no payload."""
    refused = (code == 1 and REFUSAL in stderr
               and 'pre-installation script subprocess returned error exit status 2' in stderr)
    not_installed = (f'Package: {package}\n' in status
                     and 'Status: install ok not-installed\n' in status)
    return {'package': package, 'dpkg_exit': code, 'preinst_refused': refused,
            'not_installed': not_installed, 'unpacked_files': len(unpacked),
            'guard_verified': refused and not_installed and not unpacked}


def probe(package: Path) -> dict:
    """Build one guarded archive and invoke dpkg only against a fresh chroot."""
    validate_tree(package)
    with tempfile.TemporaryDirectory(prefix='pve-toolkit-refusal-') as tmp:
        directory = Path(tmp)
        build_dir = directory / 'build'
        build_dir.mkdir()
        evidence = build(package, build_dir)
        root = directory / 'root'
        prepare_root(root)
        command = ['/usr/bin/dpkg', '--root=' + str(root), '--no-triggers',
                   '--log=' + str(directory / 'dpkg.log'), '--unpack',
                   str(build_dir / 'private.deb')]
        result = subprocess.run(command, capture_output=True, text=True,
                                env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LC_ALL': 'C'},
                                timeout=30, check=False)
        status = (root / 'var/lib/dpkg/status').read_text()
        unpacked = [name for name, path in payload_paths(package).items()
                    if path.is_file() and os.path.lexists(root / name)]
        return {**verify_result(result.returncode, result.stderr, status,
                                unpacked, package.name), **evidence}


def check(root: Path) -> dict:
    """Require root on a disposable non-PVE amd64 test container."""
    if not (root / 'PUBLICATION_HOLD').is_file():
        raise ValueError('private checkpoint marker required')
    if (os.geteuid() != 0 or platform.machine() != 'x86_64'
            or Path('/usr/bin/pveversion').exists() or Path('/etc/pve').exists()):
        raise ValueError('requires isolated non-PVE amd64 root test environment')
    packages = [root / row['scope'] / row['source']
                for row in describe(root)['packages']]
    results = [probe(package) for package in packages]
    return {'packages': results, 'all_guards_verified': all(r['guard_verified'] for r in results),
            'installation_qualified': False, 'publication_allowed': False,
            'archives_retained': False}


def main() -> int:
    """Report private guard evidence; never install on a PVE host."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--disposable-lab', required=True, action='store_true',
                        help='Confirm this is a disposable non-PVE test container')
    args = parser.parse_args()
    try:
        report = check(args.root.resolve())
    except (OSError, ValueError, subprocess.SubprocessError):
        print(json.dumps({'all_guards_verified': False,
                          'installation_qualified': False}))
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report['all_guards_verified'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
