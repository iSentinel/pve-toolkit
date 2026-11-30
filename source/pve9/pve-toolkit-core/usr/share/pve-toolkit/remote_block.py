#!/usr/bin/python3
"""Shared remote-block identity and path-health contract for PVE Toolkit.

This module contains only transport-neutral normalization.  It deliberately does
not discover devices or run privileged commands.  Connectivity,
Topology, Health and Doctor can therefore consume the same health/identity rules
without coupling their discovery mechanisms together.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable

NVME_USABLE_ANA = frozenset({'optimized', 'non-optimized'})
ISCSI_HEALTHY_SCSI_STATES = frozenset({'running'})


def _clean(value: Any) -> str:
    """Return a normalized lowercase token suitable for state comparison."""
    return str(value or '').strip().lower()


def normalize_nvme_identity(
    subsysnqn: Any,
    nsid: Any,
    identifier_type: Any,
    identifier: Any,
) -> dict[str, str]:
    """Return the immutable NVMe-oF namespace identity used suite-wide."""
    return {
        'protocol': 'nvmeof',
        'subsysnqn': str(subsysnqn or '').strip(),
        'nsid': str(nsid or '').strip(),
        'identifier_type': _clean(identifier_type),
        'identifier': _clean(identifier),
    }


def normalize_iscsi_identity(wwid: Any) -> dict[str, str]:
    """Return the immutable iSCSI LUN identity used suite-wide."""
    return {
        'protocol': 'iscsi',
        'scsi_wwid': str(wwid or '').strip(),
    }


def remote_key(protocol: str, identity: dict[str, Any]) -> str:
    """Return the opaque stable candidate key used by all remote-block views."""
    kind = _clean(protocol)
    if kind == 'iscsi':
        wwid = str(identity.get('wwid') or identity.get('scsi_wwid') or '').strip()
        return 'iscsi:' + wwid
    if kind != 'nvmeof':
        raise ValueError(f'Unsupported remote-block protocol: {protocol}')
    stable = {
        key: str(identity.get(key) or '').strip()
        for key in ('subsysnqn', 'nsid', 'identifier_type', 'identifier')
    }
    digest = hashlib.sha256(
        json.dumps(stable, sort_keys=True, separators=(',', ':')).encode()
    ).hexdigest()
    return 'nvmeof:' + digest


def nvme_path_detail(
    controller: Any,
    transport: Any,
    state: Any,
    ana_state: Any = '',
    ana_available: bool = False,
    address: Any = '',
) -> dict[str, Any]:
    """Normalize one NVMe-oF controller path and calculate usability."""
    current = _clean(state) or 'unknown'
    ana = _clean(ana_state)
    available = bool(ana_available or ana)
    healthy = current == 'live' and (not available or ana in NVME_USABLE_ANA)
    return {
        'name': str(controller or '').strip(),
        'transport': _clean(transport),
        'state': current,
        'ana_state': ana,
        'ana_available': available,
        'address': str(address or '').strip(),
        'healthy': healthy,
    }


def iscsi_path_detail(
    name: Any,
    scsi_state: Any,
    dm_state: Any = '',
    checker_state: Any = '',
    device_state: Any = '',
    mapper: Any = '',
) -> dict[str, Any]:
    """Normalize one iSCSI SCSI path, including optional dm-multipath state."""
    scsi = _clean(scsi_state) or 'unknown'
    dm = _clean(dm_state)
    checker = _clean(checker_state)
    device = _clean(device_state)
    multipath = bool(dm or checker or device)
    healthy = scsi in ISCSI_HEALTHY_SCSI_STATES
    if multipath:
        healthy = healthy and dm == 'active' and checker == 'ready' and device == 'running'
    row: dict[str, Any] = {
        'name': str(name or '').strip(),
        'transport': 'iscsi',
        'state': scsi,
        'ana_state': '',
        'healthy': healthy,
    }
    if multipath:
        row.update({
            'dm_state': dm or 'unknown',
            'checker_state': checker or 'unknown',
            'device_state': device or 'unknown',
        })
    if mapper:
        row['mapper'] = str(mapper)
    return row


def _path_health_state(total: int, healthy: int) -> str:
    """Return the common health label for a path set."""
    if total == 0:
        return "offline"
    if healthy == total:
        return "healthy"
    return "degraded" if healthy else "critical"


def _path_health_reason(
    protocol: str, details: list[dict[str, Any]], healthy: int,
    require_multipath: bool,
) -> str:
    """Explain why a remote path set is not fully usable."""
    total = len(details)
    if require_multipath and (total < 2 or healthy != total):
        return "Multipath requires at least two healthy active/ready/running paths"
    if _clean(protocol) == "nvmeof" and not healthy:
        if any(row.get("ana_available") for row in details):
            return "No live NVMe-oF controller with usable ANA state"
        return "No live NVMe-oF controller path"
    if _clean(protocol) == "iscsi" and not healthy:
        return "iSCSI SCSI device is not running"
    return ""


def summarize_paths(
    paths: Iterable[dict[str, Any]], *, require_multipath: bool = False,
    protocol: str = "",
) -> dict[str, Any]:
    """Summarize normalized path details without rediscovering device state."""
    details = [dict(row) for row in paths]
    healthy = sum(row.get("healthy") is True for row in details)
    degraded = sum(row.get("healthy") is False for row in details)
    return {
        "total_paths": len(details),
        "healthy_paths": healthy,
        "degraded_paths": degraded,
        "health": _path_health_state(len(details), healthy),
        "reason": _path_health_reason(protocol, details, healthy, require_multipath),
        "path_details": details,
    }


def canonical_device(
    protocol: str,
    identity: dict[str, Any],
    paths: Iterable[dict[str, Any]],
    *,
    require_multipath: bool = False,
) -> dict[str, Any]:
    """Return the canonical remote-device view consumed across Suite modules.

    Discovery remains transport-specific, but identity, candidate ID, path counts,
    health and reason are produced here so every caller exposes the same semantic
    fields to UI, topology and diagnostics.
    """
    kind = _clean(protocol)
    if kind == 'iscsi':
        normalized = normalize_iscsi_identity(
            identity.get('scsi_wwid') or identity.get('wwid')
        )
    elif kind == 'nvmeof':
        normalized = normalize_nvme_identity(
            identity.get('subsysnqn'), identity.get('nsid'),
            identity.get('identifier_type'), identity.get('identifier'),
        )
    else:
        raise ValueError(f'Unsupported remote-block protocol: {protocol}')
    summary = summarize_paths(
        paths, require_multipath=require_multipath, protocol=kind
    )
    return {
        'candidate_id': remote_key(kind, normalized),
        'protocol': kind,
        'remote_identity': normalized,
        **summary,
    }

def inventory_summary(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Return a compact Doctor-friendly summary from canonical candidate rows."""
    items = [dict(row) for row in rows]
    healthy = 0
    degraded = 0
    offline = 0
    for row in items:
        state = _clean(row.get('path_health') or row.get('health'))
        if not state:
            details = row.get('path_details') or []
            state = summarize_paths(
                details, protocol=row.get('protocol', '')
            )['health']
        if state == 'healthy':
            healthy += 1
        elif state in {'degraded', 'critical'}:
            degraded += 1
        else:
            offline += 1
    return {
        'count': len(items),
        'healthy': healthy,
        'degraded': degraded,
        'offline': offline,
        'eligible': sum(1 for row in items if row.get('eligible') is True),
    }
