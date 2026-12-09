"""Review a pinned package graph without permitting execution or installation."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess

from qa_builder_dependency_manifest import review as review_static

VERSION = r'[0-9][A-Za-z0-9.+:~\-]{0,127}'
TERM = re.compile(r'([a-z0-9][a-z0-9+.-]*)'
                  r'(?: \((>=|=) (' + VERSION + r')\))?')
HELD = ('package_installed', 'vendor_executed', 'dynamic_load_verified',
        'aggregate_limits_verified', 'execution_allowed',
        'image_creation_allowed', 'installation_allowed', 'publication_allowed',
        'proxmox_cache_fields_independently_signed_in_graph_job')


def _require(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def _digest(raw: bytes, pin: str) -> None:
    _require(type(raw) is bytes and 0 < len(raw) <= 128 * 1024 and
             hashlib.sha256(raw).hexdigest() == pin, 'digest')


def _dependency(term: str, rows: dict) -> str:
    match = TERM.fullmatch(term)
    _require(match is not None, 'unsupported dependency syntax')
    name, operator, version = match.groups()
    _require(name in rows, 'missing dependency')
    if operator:
        rc = subprocess.run(['/usr/bin/dpkg', '--compare-versions',
                             rows[name]['version'], {'>=': 'ge', '=': 'eq'}[operator],
                             version], check=False, timeout=2,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _require(rc.returncode == 0, 'version constraint')
    return name


def _edges(rows: dict) -> dict:
    result = {}
    for name, row in rows.items():
        _require(re.fullmatch(VERSION, row['version']) is not None and
                 re.fullmatch('[0-9a-f]{64}', row['sha256']) is not None and
                 type(row['bytes']) is int and 0 < row['bytes'] < 32 * 1024**2 and
                 row['architecture'] in ('amd64', 'all'), 'package metadata')
        terms = [term.strip() for field in ('depends', 'pre_depends')
                 for term in row[field].split(',') if row[field]]
        _require(len(terms) <= 20, 'dependency bound')
        result[name] = {_dependency(term, rows) for term in terms}
    return result


def _validate(data: dict, parent: dict) -> list[str]:
    _require(data['schema'] == 'pve-toolkit/builder-package-graph-observation/1'
             and all(data[k] is False for k in HELD), 'held state')
    rows = data['packages']
    old = {('proxmox-auto-install-assistant' if k == 'assistant' else k): v
           for k, v in parent['packages'].items()}
    _require(set(rows) == set(old) | {'gcc-14-base', 'openssl-provider-legacy'},
             'package inventory')
    for name, row in old.items():
        _require(all(rows[name][k] == row[k] for k in ('version', 'sha256', 'bytes')),
                 'parent package drift')
    provider = data['provider_elf']
    _require(provider['path'] == 'usr/lib/x86_64-linux-gnu/ossl-modules/legacy.so'
             and provider['needed'] == ['libcrypto.so.3', 'libc.so.6']
             and set(provider['needed']) <= parent['closure'].keys()
             and type(provider['bytes']) is int and 0 < provider['bytes'] < 32 * 1024**2
             and re.fullmatch('[0-9a-f]{64}', provider['sha256']), 'provider')
    edges = _edges(rows)
    seen, pending = set(), ['proxmox-auto-install-assistant', 'xorriso']
    while pending:
        name = pending.pop()
        if name not in seen:
            seen.add(name)
            pending.extend(edges[name] - seen)
    _require(seen == set(rows), 'unreachable package')
    return sorted(seen)


def review(raw: bytes, pin: str, parent: bytes, parent_pin: str) -> dict:
    """Check observed required dependencies; never grant builder admission."""
    result = dict(status='PACKAGE_GRAPH_REJECTED_HELD', package_count=0,
                  builder_qualified=False, execution_allowed=False,
                  image_creation_allowed=False, installation_allowed=False,
                  publication_allowed=False, dynamic_load_verified=False)
    try:
        _digest(raw, pin)
        _require(review_static(parent, parent_pin)['status'] ==
                 'STATIC_MANIFEST_MATCH_HELD', 'parent static manifest')
        data = json.loads(raw)
        _require(data['parent_sha256'] == parent_pin, 'parent binding')
        result['package_count'] = len(_validate(data, json.loads(parent)))
        result['status'] = 'REQUIRED_PACKAGE_GRAPH_MATCH_HELD'
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError,
            OSError, subprocess.SubprocessError):
        pass
    return result
