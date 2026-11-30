#!/usr/bin/env python3
"""Observe RDMA ports and NVMe/RDMA controllers without changing state."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

SYS_CLASS = Path('/sys/class')
DEVICE = re.compile(r'[A-Za-z0-9_.-]{1,128}\Z')
CONTROLLER = re.compile(r'nvme[0-9]+\Z')
PORT = re.compile(r'[0-9]+\Z')


def attribute(path: Path) -> str | None:
    """Read a bounded sysfs attribute; distinguish missing from empty."""
    try:
        with path.open(encoding='ascii') as stream:
            value = stream.read(257).strip()
        return value if 0 < len(value) <= 256 else None
    except (OSError, UnicodeError):
        return None


def entries(path: Path, pattern: re.Pattern[str]) -> list[Path] | None:
    """Enumerate expected sysfs entry names, with explicit failure."""
    try:
        return sorted(p for p in path.iterdir() if pattern.fullmatch(p.name)
                      and p.name not in {'.', '..'})
    except OSError:
        return None


def rdma_ports(root: Path) -> dict[str, Any]:
    """Observe port state and link layer, not end-to-end connectivity."""
    devices = entries(root / 'infiniband', DEVICE)
    if devices is None:
        return {'state': 'unavailable', 'rows': None}
    rows = []
    complete = True
    for device in devices:
        ports = entries(device / 'ports', PORT)
        if not ports:
            complete = False
        for port in ports or []:
            state = attribute(port / 'state')
            layer = attribute(port / 'link_layer')
            if state is None or layer is None:
                complete = False
            rows.append({'device': device.name, 'port': port.name,
                         'port_state': state, 'link_layer': layer})
    return {'state': 'observed' if complete else 'partial', 'rows': rows}


def rdma_controllers(root: Path) -> dict[str, Any]:
    """Observe only controllers whose transport is explicitly RDMA."""
    devices = entries(root / 'nvme', CONTROLLER)
    if devices is None:
        return {'state': 'unavailable', 'rows': None}
    rows = []
    complete = True
    for device in devices:
        transport = attribute(device / 'transport')
        if transport is None:
            complete = False
        if transport != 'rdma':
            continue
        state = attribute(device / 'state')
        if state is None:
            complete = False
        rows.append({'controller': device.name, 'transport': transport,
                     'controller_state': state})
    return {'state': 'observed' if complete else 'partial', 'rows': rows}


def inventory(root: Path = SYS_CLASS) -> dict[str, Any]:
    """Report independent local observations, never authorize storage writes."""
    ports = rdma_ports(root)
    controllers = rdma_controllers(root)
    return {'ports': ports, 'controllers': controllers,
            'complete': all(section['state'] == 'observed'
                            for section in (ports, controllers)),
            'connectivity_verified': False, 'ownership_verified': False,
            'apply_allowed': False}


def main() -> int:
    """Print a local read-only inventory; no external commands are invoked."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    result = inventory()
    print(json.dumps(result, indent=2))
    return 0 if result['complete'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
