"""Review static helper observations; never grant execution authority."""
from __future__ import annotations

import hashlib
import json
import re

from qa_builder_package_graph import review as review_graph

HELD = ('executed', 'package_installed', 'token_absence_proves_unused',
        'runtime_load_proven', 'execution_allowed', 'image_creation_allowed',
        'installation_allowed', 'publication_allowed')
EXPECTED_COMMANDS = {'validate-answer', 'inspect-iso', 'prepare-iso',
                     'device-info', 'device-match', 'system-info'}
EXPECTED_OWNERS = {
    '/etc/ssl/openssl.cnf': 'openssl',
    '/usr/bin/udevadm': 'udev',
    '/usr/lib/x86_64-linux-gnu/ossl-modules/legacy.so':
        'openssl-provider-legacy',
}


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _parse(raw: bytes, pin: str) -> dict:
    _require(type(raw) is bytes and 0 < len(raw) <= 128 * 1024 and
             hashlib.sha256(raw).hexdigest() == pin, 'exact observation pin')
    data = json.loads(raw)
    _require(type(data) is dict, 'object required')
    return data


def _markers(data: dict) -> None:
    markers = data['iso_markers']
    sizes = {'/.disk/info': 102, '/EULA': 4468, '/Release.txt': 30685,
             '/auto-installer-capable': 0}
    absent = {'/answer.toml', '/auto-installer-mode.toml'}
    _require(set(markers) == set(sizes) | absent, 'marker inventory')
    for name, size in sizes.items():
        row = markers[name]
        _require(set(row) == {'present', 'bytes', 'sha256'} and
                 row['present'] is True and type(row['bytes']) is int and
                 row['bytes'] == size and
                 re.fullmatch('[0-9a-f]{64}', row['sha256']), 'marker')
    _require(markers['/EULA']['sha256'] ==
             '29d22bca021a8ab0f18b360137a69775026769a027c7ec8cd3b1d447b5cded5b',
             'EULA pin')
    _require(markers['/auto-installer-capable']['sha256'] ==
             hashlib.sha256(b'').hexdigest(), 'empty marker')
    _require(all(markers[name] == {'present': False} for name in absent),
             'unexpected installer answer')


def _helpers(data: dict, graph: dict) -> list[str]:
    owners = data['path_metadata']
    _require(set(owners) == set(EXPECTED_OWNERS), 'owner inventory')
    for path, owner in EXPECTED_OWNERS.items():
        _require(owners[path] == {'exists': True,
                                 'owner_lines': [owner + ': ' + path]},
                 'unexpected owner')
    tokens = data['token_presence']
    _require(all(type(x) is bool for x in tokens.values()), 'token states')
    _require(all(tokens[name] is True for name in EXPECTED_COMMANDS |
                 {'xorriso', 'udevadm', '/dev/tty', '/dev/urandom'}),
             'required token observation')
    _require(tokens['--verify-password'] is False, 'version observation drift')
    return sorted(set(EXPECTED_OWNERS.values()) - graph['packages'].keys())


def _symbols(data: dict) -> None:
    selected = data['selected_symbol_names']
    _require(type(selected) is list and len(selected) == len(set(selected))
             and len(selected) <= 64, 'symbol inventory')
    for key, required in (
            ('assistant_selected_imports', {'execvp', 'posix_spawnp',
                                            'getrandom', 'crypt_r'}),
            ('libcrypto_selected_imports', {'dlopen', 'dlsym'})):
        imports = data[key]
        _require(type(imports) is list and len(imports) == len(set(imports))
                 and required <= set(imports) <= set(selected),
                 'symbol observation')


def _validate(data: dict, graph: dict, static: dict) -> list[str]:
    _require(data['schema'] == 'pve-toolkit/builder-helper-observation/1' and
             data['resource_smoke'] == 'BLOCKED_BEFORE_JOB_ID_NOT_RUN' and
             all(data[k] is False for k in HELD), 'held state')
    _require(data['vm_status'] == 'stopped' and data['iso_bytes'] == 1808074752
             and data['config_sha256'] == static['config_sha256'], 'lab pin')
    closure = static['closure']
    for key, elf in (('assistant_sha256', 'proxmox-auto-install-assistant'),
                     ('libcrypto_sha256', 'libcrypto.so.3')):
        _require(data[key] == closure[elf]['sha256'], 'ELF digest')
    _markers(data)
    _symbols(data)
    return _helpers(data, graph)


def review(raw: bytes, pin: str, graph_raw: bytes, graph_pin: str,
           static_raw: bytes, static_pin: str) -> dict:
    """Review held metadata; no vendor execution or deployable profile is emitted."""
    result = dict(status='HELPER_REVIEW_REJECTED_HELD',
                  unqualified_owner_packages=[], dynamic_load_verified=False,
                  execution_allowed=False, image_creation_allowed=False,
                  installation_allowed=False, publication_allowed=False)
    try:
        data = _parse(raw, pin)
        graph = _parse(graph_raw, graph_pin)
        static = _parse(static_raw, static_pin)
        _require(data['graph_parent_sha256'] == graph_pin and
                 data['static_parent_sha256'] == static_pin, 'parent binding')
        _require(review_graph(graph_raw, graph_pin, static_raw, static_pin)
                 ['status'] == 'REQUIRED_PACKAGE_GRAPH_MATCH_HELD', 'graph')
        result['unqualified_owner_packages'] = _validate(data, graph, static)
        result['status'] = 'STATIC_HELPER_REVIEW_MATCH_HELD'
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        pass
    return result
