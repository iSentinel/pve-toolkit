#!/usr/bin/env python3
"""Read-only SAN observation using verified PVE 9.3.1 GET routes."""
from __future__ import annotations

import argparse
import json
import re
import subprocess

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
    'nvme_status': ('host-id', 'host-nqn'),
    'iscsi_status': ('initiator-name',),
}


def valid_response(section: str, data: Any) -> bool:
    """Check verified top-level response shapes, not ownership or readiness."""
    if section in STATUS_KEYS:
        return (isinstance(data, dict)
                and type(data.get('supported')) in (int, bool)
                and data['supported'] in (0, 1)
                and all(isinstance(data.get(key), str)
                        for key in STATUS_KEYS[section]))
    return (isinstance(data, list) and len(data) <= MAX_ROWS
            and all(isinstance(row, dict) for row in data))


def unavailable(message: str) -> dict[str, Any]:
    """Return a safe, non-authoritative observation without raw command errors."""
    return {'state': 'unavailable', 'data': None, 'error': message}


def read_section(node: str, section: str) -> dict[str, Any]:
    """Return independent GET results; reject malformed or mismatched shapes."""
    if not isinstance(node, str) or not NODE.fullmatch(node) or section not in ROUTES:
        raise ValueError('Invalid node or SAN section')
    command = ['/usr/bin/pvesh', 'get', ROUTES[section].format(node=node),
               '--output-format', 'json']
    try:
        data = capture_json(command, timeout=15)
        if not valid_response(section, data):
            return unavailable('Unexpected native API response shape')
    except (OSError, subprocess.TimeoutExpired, ValueError, RecursionError):
        return unavailable('Native API unavailable or invalid response')
    return {'state': 'observed', 'data': data}


def inventory(node: str) -> dict[str, Any]:
    """Collect independent observations, never infer ownership from completeness."""
    sections = {section: read_section(node, section) for section in ROUTES}
    complete = all(row['state'] == 'observed' for row in sections.values())
    return {'node': node, 'complete': complete, 'ownership_verified': False,
            'sections': sections}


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
