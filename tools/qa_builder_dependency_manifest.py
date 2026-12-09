"""Validate a pinned static ELF observation; never grant execution authority."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import PurePosixPath

ROOTS = {'proxmox-auto-install-assistant': 'assistant', 'xorriso': 'xorriso'}
LOADER = 'ld-linux-x86-64.so.2'
INTERPRETER = '/lib64/' + LOADER
HELD = ('downloaded_binary_executed', 'package_installed',
        'dynamic_dlopen_verified', 'actual_loaded_closure_verified',
        'installation_allowed', 'publication_allowed')


def _require(condition: bool, reason: str) -> None:
    if not condition:
        raise ValueError(reason)


def _digest(value: str) -> bool:
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value) is not None


def _size(value: int) -> bool:
    return type(value) is int and 0 < value < 32 * 1024**2


def _check_package(row: dict) -> None:
    _require(_digest(row['sha256']) and _size(row['bytes']) and
             isinstance(row['version'], str) and bool(row['version']), 'package')


def _check_elf(name: str, row: dict, packages: dict) -> None:
    _require(re.fullmatch('[A-Za-z0-9_.+-]+', name) is not None, 'ELF name')
    _require(row['package'] in packages and _digest(row['sha256']) and
             _size(row['bytes']), 'ELF metadata')
    path = PurePosixPath(row['path'])
    _require(str(path) == row['path'] and not path.is_absolute() and
             '..' not in path.parts, 'ELF path')
    if name in ROOTS:
        _require(path == PurePosixPath('usr/bin') / name and
                 row['package'] == ROOTS[name] and
                 row['interpreter'] == [INTERPRETER], 'executable path')
    else:
        _require(path.parent == PurePosixPath('usr/lib/x86_64-linux-gnu') and
                 (path.name == name or path.name.startswith(name + '.')) and
                 row['interpreter'] in ([], [INTERPRETER]), 'library path')
    _require(type(row['needed']) is list and
             all(isinstance(x, str) for x in row['needed']) and
             len(set(row['needed'])) == len(row['needed']), 'dependency list')
    _require(row['host_bytes_match'] is True or row['host_bytes_match'] is None,
             'host byte observation')


def _tree(root: str, closure: dict) -> list[str]:
    seen: set[str] = set()
    queue = [root]
    while queue:
        name = queue.pop()
        if name in seen:
            continue
        _require(name in closure, 'missing dependency')
        seen.add(name)
        row = closure[name]
        queue.extend(row['needed'])
        if row['interpreter']:
            queue.append(LOADER)
    return sorted(seen)


def _validate(data: dict) -> None:
    _require(data['schema'] == 'pve-toolkit/builder-static-dependency-observation/1'
             and data['static_needed_closed'] is True and
             all(data[k] is False for k in HELD), 'held evidence')
    packages, closure = data['packages'], data['closure']
    _require(len(packages) == len(closure) == 17, 'manifest count')
    for row in packages.values():
        _check_package(row)
    for name, row in closure.items():
        _check_elf(name, row, packages)
    _require(len({row['path'] for row in closure.values()}) == len(closure),
             'duplicate ELF path')
    trees = {root: _tree(root, closure) for root in ROOTS}
    _require(trees == data['trees'] and sorted(map(len, trees.values())) == [8, 12]
             and set().union(*map(set, trees.values())) == set(closure), 'closure')
    _require(all(closure[name]['host_bytes_match'] is True
                 for name in trees['proxmox-auto-install-assistant']
                 if name not in ROOTS), 'assistant host comparison')


def review(raw: bytes, expected_sha256: str) -> dict:
    """Check the observed static manifest against an external exact digest."""
    result = dict(status='MANIFEST_REJECTED_HELD', builder_qualified=False,
                  execution_allowed=False, image_creation_allowed=False,
                  installation_allowed=False, publication_allowed=False)
    try:
        _require(type(raw) is bytes and 0 < len(raw) <= 128 * 1024 and
                 _digest(expected_sha256) and hashlib.sha256(raw).hexdigest() ==
                 expected_sha256, 'manifest digest/size')
        _validate(json.loads(raw))
        result['status'] = 'STATIC_MANIFEST_MATCH_HELD'
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        pass
    return result
