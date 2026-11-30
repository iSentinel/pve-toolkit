"""Read-only package identity migration inventory for the private checkpoint."""
import argparse
import json
from pathlib import Path

STANDARD = frozenset({'pve-toolkit-core', 'pve-toolkit-storage',
                      'pve-toolkit-sriov', 'pve-toolkit-timesync',
                      'pve-toolkit-vnvme'})
OPTIONAL = frozenset({'pve-toolkit-addon-qa'})
TARGETS = STANDARD | OPTIONAL
TARGET_VERSION = '0.1.0-1+pve9'


def parse_control(path: Path) -> dict[str, str]:
    """Read Debian fields and continuation lines, rejecting duplicates."""
    fields = {}
    name = None
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        if line[0].isspace():
            if name is None:
                raise ValueError('unexpected control continuation')
            fields[name] += ' ' + line.strip()
            continue
        name, separator, value = line.partition(':')
        if not separator or not name or name in fields:
            raise ValueError('invalid or duplicate control field')
        fields[name] = value.strip()
    return fields


def describe(root: Path) -> dict:
    """Inventory six package controls and refuse unknown package identities."""
    entries = []
    seen = set()
    for scope in ('source/pve9', 'addons/qa'):
        for path in sorted((root / scope).glob('*/DEBIAN/control')):
            fields = parse_control(path)
            package = fields.get('Package')
            if package not in TARGETS or package in seen or fields.get('Version') != TARGET_VERSION:
                raise ValueError('unexpected or duplicate package identity')
            if (scope == 'addons/qa') != (package in OPTIONAL):
                raise ValueError('package distribution boundary mismatch')
            seen.add(package)
            entries.append({'source': package, 'target': package,
                            'version': fields['Version'], 'target_version': TARGET_VERSION,
                            'scope': scope, 'control': path.relative_to(root).as_posix(),
                            'depends': fields.get('Depends', ''),
                            'recommends': fields.get('Recommends', '')})
    if seen != set(TARGETS):
        raise ValueError('incomplete package set')
    return {'inventory_complete': True, 'package_metadata_complete': True, 'migration_complete': False,
            'apply_allowed': False, 'packages': entries}


def main() -> int:
    """Print the local inventory without changing files."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    args = parser.parse_args()
    try:
        result = describe(args.root)
    except (OSError, ValueError) as exc:
        print(json.dumps({'inventory_complete': False, 'error': str(exc)}))
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
