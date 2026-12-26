#!/usr/bin/env python3
"""Read-only SAN observation using verified PVE 9.3.1 GET routes."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import time

if __package__:
    from .pve_toolkit_native_capture import capture_json, MAX_ROWS
else:
    from pve_toolkit_native_capture import capture_json, MAX_ROWS
from typing import Any

NODE = re.compile(r'[A-Za-z0-9][A-Za-z0-9-]{0,62}\Z')
ROUTES = {
    'luns': '/nodes/{node}/san/luns',
    'nvmeof': '/nodes/{node}/san/nvmeof/controller',
    'nvme_status': '/nodes/{node}/san/nvmeof/status',
    'iscsi': '/nodes/{node}/san/iscsi/target',
    'iscsi_status': '/nodes/{node}/san/iscsi/status',
    'multipath': '/cluster/multipath/wwid',
}
STATUS_KEYS = {
    'nvme_status': ('host-id', 'host-nqn', 'error'),
    'iscsi_status': ('initiator-name', 'initiator-alias'),
}
CONSUMER_KEYS = ('used-by-storage', 'used-by-guest', 'used-by-process')
OBSERVATION_BUDGET = 45
REQUEST_BUDGET = 15
MAX_INTEGER = (1 << 64) - 1
REQUIRED_TEXT = {
    'luns': ('devpath', 'wwid', 'usage', 'multipath'),
    'nvmeof': ('controller', 'subsysnqn', 'transport', 'portal', 'state'),
    'iscsi': ('target', 'portal', 'state'),
    'multipath': ('wwid',),
}
ENUMS = {
    'usage': ('unused', 'lvm', 'other'),
    'multipath': ('none', 'pending', 'storage', 'manual', 'unmanaged', 'native'),
    'lun-state': ('optimal', 'degraded', 'failed'),
    'iscsi-state': ('logged-in', 'recovering', 'failed', 'not-connected', 'unknown'),
    'controller-state': ('live', 'connecting', 'deleting', 'dead', 'new',
                         'resetting', 'deleting-no-io'),
    'transport': ('sata', 'sas', 'usb', 'fc', 'iscsi', 'nvme', 'nvme-fc',
                  'nvme-tcp', 'nvme-rdma', 'tcp', 'rdma', 'loop', 'pcie'),
}


def integer(value: Any) -> bool:
    """Accept only bounded nonnegative JSON integers, not booleans."""
    return type(value) is int and 0 <= value <= MAX_INTEGER


def text_fields(row: dict, keys: tuple[str, ...]) -> bool:
    """Validate required strings privately; portal can be empty."""
    return all(isinstance(row.get(key), str) and
               (key == 'portal' or bool(row[key])) for key in keys)


def project_status(section: str, data: Any) -> dict:
    """Report capability without exposing optional host identity or errors."""
    if (not isinstance(data, dict) or type(data.get('supported')) not in (int, bool)
            or data['supported'] not in (0, 1)
            or any(key in data and not isinstance(data[key], str)
                   for key in STATUS_KEYS[section])):
        raise ValueError('invalid status')
    return {'supported': bool(data['supported'])}


def project_counts(row: dict, keys: tuple[str, ...]) -> dict:
    """Keep only explicitly admitted numeric fields."""
    result = {key: row[key] for key in keys if key in row}
    if not all(integer(value) for value in result.values()):
        raise ValueError('invalid numeric field')
    return result


def project_enum(value: Any, kind: str, *, strict: bool = True) -> str:
    """Never expose arbitrary native strings, even in diagnostic states."""
    if not isinstance(value, str):
        raise ValueError('invalid state type')
    if value in ENUMS[kind]:
        return value
    if strict:
        raise ValueError('invalid native enum')
    return 'unknown'


def validate_members(rows: Any, keys: tuple[str, ...], *, lun: bool = False) -> int:
    """Validate nested path/device structure without publishing identities."""
    if (not isinstance(rows, list) or len(rows) > MAX_ROWS or
            any(not isinstance(row, dict) or not text_fields(row, keys)
                or (lun and not integer(row.get('lun'))) for row in rows)):
        raise ValueError('invalid nested inventory')
    return len(rows)


def project_lun(row: dict) -> dict:
    """Project only health and counts, not device or consumer identity."""
    result = project_counts(row, ('size', 'paths-total', 'paths-active',
                                  'paths-expected'))
    for key in ('usage', 'multipath'):
        result[key] = project_enum(row[key], key)
    if 'state' in row:
        result['state'] = project_enum(row['state'], 'lun-state')
    if 'transport' in row:
        result['transport'] = project_enum(row['transport'], 'transport', strict=False)
    # PVE names the storage, guest or process that uses the volume. "usage" can
    # still say "unused", for example for a volume that is the disk of a guest.
    result['use-reported'] = any(row.get(key) not in (None, '') for key in CONSUMER_KEYS)
    if 'path-list' in row:
        result['path-count'] = validate_members(row['path-list'], ('device', 'state'))
    if ('paths-active' in result and 'paths-total' in result and
            result['paths-active'] > result['paths-total']):
        raise ValueError('contradictory path counts')
    return result


def project_row(section: str, row: Any) -> dict:
    """Check native required fields, then emit a redacted advisory projection."""
    if not isinstance(row, dict) or not text_fields(row, REQUIRED_TEXT[section]):
        raise ValueError('invalid native row')
    if section == 'luns':
        return project_lun(row)
    if section == 'nvmeof':
        if not re.fullmatch(r'nvme[0-9]+', row['controller']) or not integer(row.get('namespaces')):
            raise ValueError('invalid controller')
        return {'namespaces': row['namespaces'],
                'transport': project_enum(row['transport'], 'transport', strict=False),
                'state': project_enum(row['state'], 'controller-state', strict=False)}
    if section == 'iscsi':
        project_counts(row, ('session-id',))
        return {'state': project_enum(row['state'], 'iscsi-state'),
                'device-count': validate_members(row.get('devices'), ('devpath',), lun=True)}
    return {'configured': True}


def project_response(section: str, data: Any) -> Any:
    """Reject malformed sections atomically; discard all unprojected fields."""
    if section in STATUS_KEYS:
        return project_status(section, data)
    if not isinstance(data, list) or len(data) > MAX_ROWS:
        raise ValueError('invalid native list')
    projected = [project_row(section, row) for row in data]
    unique_key = {'luns': 'devpath', 'nvmeof': 'controller', 'multipath': 'wwid'}.get(section)
    if unique_key and len({row[unique_key] for row in data}) != len(data):
        raise ValueError('duplicate native identity')
    return projected


def unavailable(message: str) -> dict[str, Any]:
    """Return a safe, non-authoritative observation without raw command errors."""
    return {'state': 'unavailable', 'data': None, 'error': message}


def read_section(node: str, section: str, *,
                 deadline: float | None = None) -> dict[str, Any]:
    """Return independent GET results; reject malformed or mismatched shapes."""
    if not isinstance(node, str) or not NODE.fullmatch(node) or section not in ROUTES:
        raise ValueError('Invalid node or SAN section')
    command = ['/usr/bin/pvesh', 'get', ROUTES[section].format(node=node),
               '--output-format', 'json']
    budget = REQUEST_BUDGET if deadline is None else min(
        REQUEST_BUDGET, deadline - time.monotonic())
    if budget <= 0:
        return unavailable('Observation deadline exceeded')
    try:
        data = project_response(section, capture_json(command, timeout=budget))
    except (OSError, subprocess.TimeoutExpired, ValueError, RecursionError):
        return unavailable('Native API unavailable or invalid response')
    if deadline is not None and time.monotonic() >= deadline:
        return unavailable('Observation deadline exceeded')
    return {'state': 'observed', 'data': data}


def inventory(node: str) -> dict[str, Any]:
    """Collect independent observations, never infer ownership from completeness."""
    deadline = time.monotonic() + OBSERVATION_BUDGET
    sections = {section: read_section(node, section, deadline=deadline)
                for section in ROUTES}
    complete = (time.monotonic() < deadline and
                all(row['state'] == 'observed' for row in sections.values()))
    return {'schema': 'pve-toolkit/native-san-summary/2', 'node': node,
            'complete': complete, 'ownership_verified': False,
            'identity_verified': False, 'exclusive_access_verified': False,
            'apply_allowed': False, 'sections': sections}


def main() -> int:
    """Print a read-only observation; never invoke mutations or fallback."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--node', required=True)
    args = parser.parse_args()
    if not NODE.fullmatch(args.node):
        parser.error('invalid node name')
    result = inventory(args.node)
    print(json.dumps(result, indent=2))
    return 0 if result['complete'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
