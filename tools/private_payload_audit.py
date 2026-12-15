#!/usr/bin/env python3
"""Audit private DEB payloads and cross-package path ownership without installing."""
import argparse
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import subprocess
import tarfile
import tempfile

if __package__:
    from .package_contract import describe
    from .private_build_check import (EPOCH, build, package_mode, run,
                                      validate_tree)
else:
    from package_contract import describe
    from private_build_check import (EPOCH, build, package_mode, run,
                                     validate_tree)


def payload_paths(package: Path) -> dict[str, Path]:
    """Collect package-relative paths, excluding Debian control metadata."""
    return {p.relative_to(package).as_posix(): p for p in package.rglob('*')
            if p.relative_to(package).parts[0] != 'DEBIAN'}


def check_collisions(packages: list[Path]) -> int:
    """Allow common directories, reject file/file and file/directory overlaps."""
    owners = {}
    for package in packages:
        for name, path in payload_paths(package).items():
            is_dir = path.is_dir()
            if name in owners and not (is_dir and owners[name]):
                raise ValueError(f'payload collision: {name}')
            owners[name] = is_dir
    return sum(not value for value in owners.values())


def check_conffiles(package: Path) -> int:
    """Verify conffile declarations name existing regular payload files once."""
    config = package / 'DEBIAN/conffiles'
    if not config.exists():
        return 0
    seen = set()
    for line in config.read_text().splitlines():
        if not line.startswith('/') or line != '/' + PurePosixPath(line).relative_to('/').as_posix():
            raise ValueError('invalid conffile path')
        rel = line[1:]
        if ('..' in PurePosixPath(rel).parts or rel in seen
                or rel not in payload_paths(package)
                or not (package / rel).is_file()):
            raise ValueError('invalid or missing conffile')
        seen.add(rel)
    return len(seen)


def member_name(member: tarfile.TarInfo) -> str:
    """Return a canonical relative archive name or reject traversal."""
    raw = member.name
    if raw == '.':
        return ''
    if raw.startswith('./'):
        raw = raw[2:]
    path = PurePosixPath(raw)
    if not raw or path.is_absolute() or '..' in path.parts or raw != path.as_posix():
        raise ValueError('invalid archive path')
    return raw


def compare_member(archive: tarfile.TarFile, member: tarfile.TarInfo,
                   path: Path) -> None:
    """Require expected type, mode, ownership, timestamp and exact file bytes."""
    # The builder sets 0644/0755 itself, whatever the checkout umask was.
    mode = package_mode(path)
    if (member.uid != 0 or member.gid != 0 or member.mode != mode
            or member.mtime != int(EPOCH)):
        raise ValueError('archive metadata mismatch')
    if path.is_dir():
        if not member.isdir():
            raise ValueError('archive type mismatch')
        return
    if not member.isfile() or member.size != path.stat().st_size:
        raise ValueError('archive file mismatch')
    stream = archive.extractfile(member)
    if stream is None or hashlib.sha256(stream.read()).digest() != hashlib.sha256(path.read_bytes()).digest():
        raise ValueError('archive content mismatch')


def compare_archive(package: Path, raw: bytes) -> int:
    """Compare tar data against source paths without extracting files."""
    expected = {'': package, **payload_paths(package)}
    seen = set()
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:') as archive:
        for member in archive:
            name = member_name(member)
            if name in seen or name not in expected:
                raise ValueError('unexpected or duplicate archive member')
            compare_member(archive, member, expected[name])
            seen.add(name)
    if seen != set(expected):
        raise ValueError('missing archive member')
    return sum(path.is_file() for path in expected.values())


def audit(root: Path) -> dict:
    """Inspect fresh disposable archives and reject cross-package collisions."""
    if not (root / 'PUBLICATION_HOLD').is_file():
        raise ValueError('private checkpoint marker required')
    packages = [root / row['scope'] / row['source'] for row in describe(root)['packages']]
    for package in packages:
        validate_tree(package)
    unique = check_collisions(packages)
    results = []
    for package in packages:
        conffiles = check_conffiles(package)
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            evidence = build(package, directory)
            raw = run(['/usr/bin/dpkg-deb', '--fsys-tarfile', str(directory / 'private.deb')])
            count = compare_archive(package, raw)
        results.append({'package': package.name, 'files': count,
                        'conffiles': conffiles, **evidence})
    if sum(row['files'] for row in results) != unique:
        raise ValueError('package file count mismatch')
    return {'payload_verified': True, 'file_collisions': 0, 'unique_files': unique,
            'packages': results, 'installation_qualified': False,
            'publication_allowed': False, 'archives_retained': False}


def main() -> int:
    """Print local audit results; never install or retain an archive."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    args = parser.parse_args()
    try:
        report = audit(args.root.resolve())
    except (OSError, ValueError, tarfile.TarError, subprocess.SubprocessError):
        print(json.dumps({'payload_verified': False, 'publication_allowed': False,
                          'error': 'private payload audit failed'}))
        return 2
    print(json.dumps(report, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
