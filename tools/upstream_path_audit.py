#!/usr/bin/env python3
"""Compare candidate payload against a read-only host namespace observation."""
import argparse
import json
from pathlib import Path
import re

if __package__:
    from .package_contract import describe
    from .private_payload_audit import payload_paths
else:
    from package_contract import describe
    from private_payload_audit import payload_paths

PATTERN = re.compile(r'pve-toolkit|pve_toolkit|pvetoolkit|virtualnvme', re.I)


def candidate_paths(root: Path) -> tuple[set[str], set[str], set[str]]:
    """Return files, namespace roots, and non-namespaced parent directories."""
    files, paths = set(), set()
    for row in describe(root)['packages']:
        package = root / row['scope'] / row['source']
        for name, path in payload_paths(package).items():
            absolute = '/' + name
            paths.add(absolute)
            if path.is_file():
                files.add(absolute)
    if any(not PATTERN.search(path) for path in files):
        raise ValueError('namespace observation does not cover candidate files')
    parents = {path for path in paths if not PATTERN.search(path)}
    roots = {path for path in paths if PATTERN.search(path)
             and not PATTERN.search(str(Path(path).parent))}
    if any(str(Path(path).parent) not in parents for path in roots):
        raise ValueError('namespace root parent is not covered')
    return files, roots, parents


def canonical(path: str) -> str:
    """Account for Debian merged-/usr aliases in ownership records."""
    if path.startswith(('/bin/', '/sbin/', '/lib/', '/lib64/')):
        return '/usr' + path
    return path


def compare(root: Path, observation: dict) -> dict:
    """Check coverage and collisions without treating a report as install approval."""
    files, roots, parents = candidate_paths(root)
    if observation.get('pattern') != PATTERN.pattern:
        raise ValueError('namespace filter mismatch')
    if type(observation.get('dpkg_lists')) is not int or observation['dpkg_lists'] <= 0:
        raise ValueError('missing ownership observation')
    parent_report = observation['parents']
    if set(parent_report) != parents:
        raise ValueError('parent coverage mismatch')
    bad_parents = sorted(p for p, state in parent_report.items()
                         if state not in ('directory', 'absent'))
    # Any ownership entry under a candidate root is conservatively reviewed.
    owned = [canonical(path) for _, path in observation['matching_dpkg_paths']]
    existing = [canonical(path) for path in observation['matching_filesystem_roots']]
    def overlaps(path: str) -> bool:
        return any(path == r or path.startswith(r + '/') for r in roots)
    collisions = sorted({p for p in owned + existing if overlaps(p)})
    diversions = observation['matching_diversions']
    return {'candidate_files': len(files), 'namespace_roots': len(roots),
            'parent_directories': len(parents), 'collisions': collisions,
            'unsafe_parents': bad_parents, 'diversion_review': bool(diversions),
            'observed_clear': not (collisions or bad_parents or diversions),
            'installation_qualified': False, 'publication_allowed': False}


def main() -> int:
    """Validate a local observation file; never query or mutate a host."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--observation', type=Path, required=True)
    args = parser.parse_args()
    try:
        result = compare(args.root, json.loads(args.observation.read_text()))
    except (OSError, ValueError, KeyError, TypeError):
        print(json.dumps({'observed_clear': False, 'installation_qualified': False}))
        return 2
    print(json.dumps(result, indent=2))
    return 0 if result['observed_clear'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
