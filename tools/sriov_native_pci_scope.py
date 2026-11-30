"""Project native PCI parser observations without selecting or reserving devices."""
from __future__ import annotations

import re

from tools.sriov_boot_impact import _devices

NODE = re.compile(r'[a-zA-Z0-9](?:[a-zA-Z0-9-]*[a-zA-Z0-9])?')
SLOTS = frozenset(f'hostpci{i}' for i in range(16))


def _node(value: str) -> str:
    """Validate a native node identity."""
    if not isinstance(value, str) or not NODE.fullmatch(value) or len(value) > 63:
        raise ValueError('Invalid node identity')
    return value


def _alternatives(row: dict) -> tuple[set[str], bool]:
    """Union every native alternative, including multifunction groups."""
    if not isinstance(row, dict) or set(row) != {'slot', 'resolved', 'alternatives'}:
        raise ValueError('Invalid slot observation')
    if not isinstance(row['slot'], str) or row['slot'] not in SLOTS:
        raise ValueError('Invalid hostpci slot')
    groups = row['alternatives']
    if type(row['resolved']) is not bool or not isinstance(groups, list) or len(groups) > 256:
        raise ValueError('Invalid alternatives')
    if row['resolved'] != bool(groups):
        raise ValueError('Contradictory resolution')
    devices = set()
    for group in groups:
        if not group:
            raise ValueError('Empty PCI alternative')
        devices.update(_devices(group))
        if len(devices) > 4096:
            raise ValueError('PCI scope exceeds limit')
    return devices, row['resolved']


def project(claim: dict, *, target_node: str) -> dict:
    """Project one effective config observation, not native startup authority.

    Slot rows represent present hostpci properties only. An incomplete scan,
    raw QEMU arguments or unobserved overrides cannot establish an empty scope.
    """
    _node(target_node)
    if not isinstance(claim, dict) or set(claim) != {
            'node', 'slots_complete', 'args_absent', 'overrides_absent', 'slots'}:
        raise ValueError('Invalid native PCI observation')
    node = _node(claim['node'])
    flags = ('slots_complete', 'args_absent', 'overrides_absent')
    if any(type(claim[key]) is not bool for key in flags):
        raise ValueError('Invalid observation flags')
    rows = claim['slots']
    if not isinstance(rows, list) or len(rows) > len(SLOTS):
        raise ValueError('Invalid slot scope')
    devices, seen = set(), set()
    complete = all(claim[key] for key in flags) and node == target_node
    for row in rows:
        ids, resolved = _alternatives(row)
        if row['slot'] in seen:
            raise ValueError('Duplicate hostpci slot')
        seen.add(row['slot'])
        devices.update(ids)
        complete = complete and resolved
    if len(devices) > 4096:
        raise ValueError('PCI scope exceeds limit')
    # Source-node BDFs cannot establish destination-node exposure.
    return {'devices': sorted(devices) if node == target_node else [],
            'complete': complete}
