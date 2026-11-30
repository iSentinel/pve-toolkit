#!/usr/bin/env python3
"""Audit a quiescent private source tree with an optional external identity policy."""
import argparse
import gzip
import json
from pathlib import Path
import re

FORBIDDEN_NAMES = {'.git', '__pycache__', '.pytest_cache', '.mypy_cache'}
FORBIDDEN_SUFFIXES = {'.tar', '.tgz', '.zip', '.deb', '.pyc', '.pyo', '.7z', '.xz'}
MAX_FILE = 16 * 1024 * 1024


def inspect_file(path: Path, policy: re.Pattern | None) -> str | None:
    """Check file type, bounded contents and the supported compressed metadata."""
    if path.suffix.lower() in FORBIDDEN_SUFFIXES:
        return 'unexpected artifact'
    if path.stat().st_size > MAX_FILE:
        return 'file exceeds audit budget'
    data = path.read_bytes()
    if data.startswith((b'PK\x03\x04', b'!<arch>\n', b'7z\xbc\xaf\x27\x1c')):
        return 'unexpected archive signature'
    if data.startswith(b'\x1f\x8b') or path.suffix.lower() == '.gz':
        if path.name != 'changelog.Debian.gz':
            return 'unexpected compressed artifact'
        try:
            with gzip.open(path, 'rb') as stream:
                data = stream.read(MAX_FILE + 1)
        except (OSError, EOFError):
            return 'invalid compressed metadata'
        if len(data) > MAX_FILE:
            return 'decompressed metadata exceeds budget'
        plain = path.with_name('changelog')
        if not plain.is_file() or plain.is_symlink() or plain.stat().st_size > MAX_FILE:
            return 'missing or invalid plain metadata'
        if policy and policy.search(data):
            return 'external policy match in compressed metadata'
        if data != plain.read_bytes():
            return 'compressed metadata mismatch'
    if policy and policy.search(data):
        return 'external policy match in contents'
    return None


def tree_entries(root: Path, working_tree: bool):
    """Walk a private tree, excluding only its real root Git directory on request."""
    pending = list(sorted(root.iterdir(), reverse=True))
    while pending:
        path = pending.pop()
        if (working_tree and path == root / '.git' and path.is_dir()
                and not path.is_symlink()):
            continue
        yield path
        if path.is_dir() and not path.is_symlink():
            if path.name not in FORBIDDEN_NAMES:
                pending.extend(sorted(path.iterdir(), reverse=True))


def audit_tree(root: Path, policy: re.Pattern | None = None,
               *, working_tree: bool = False) -> list[dict]:
    """Inspect names and regular files, refusing links and unexpected artifacts."""
    if not root.is_dir() or root.is_symlink():
        raise ValueError('expected a real directory')
    findings = []
    for path in tree_entries(root, working_tree):
        relative = path.relative_to(root)
        issue = None
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            issue = 'unsupported entry'
        elif any(part in FORBIDDEN_NAMES for part in relative.parts):
            issue = 'unexpected working metadata'
        elif policy and policy.search(str(relative).encode()):
            issue = 'external policy match in name'
        elif path.is_file():
            issue = inspect_file(path, policy)
        if issue:
            findings.append({'path': str(relative), 'reason': issue})
    return findings


def main() -> int:
    """Print a machine-readable report; an external policy is explicit."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--policy', type=Path, help='external byte-regex policy')
    parser.add_argument('--working-tree', action='store_true',
                        help='ignore a real root Git directory; never use for exports')
    args = parser.parse_args()
    policy = re.compile(args.policy.read_bytes().strip(), re.I) if args.policy else None
    findings = audit_tree(args.root, policy, working_tree=args.working_tree)
    print(json.dumps({'ok': not findings, 'external_policy': policy is not None,
                      'working_tree': args.working_tree,
                      'findings': findings}, indent=2))
    return 1 if findings else 0


if __name__ == '__main__':
    raise SystemExit(main())
