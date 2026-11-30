"""Read-only live qualification evidence for Virtual NVMe lifecycle phases."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import platform
import socket
import time
from typing import Any

from .client import ProxmoxClient, VirtualNvmeError
from .engine import layout, preflight, verify
from .qemu_compat import capabilities

PHASES = ('baseline', 'after-storage-move', 'after-offline-migration', 'after-restore', 'after-interrupted-operation')


def _identity(devices: list[dict[str, Any]]) -> str:
    """Hash guest-visible logical NVMe identity independently of backing location."""
    fields = [
        {key: row.get(key) for key in (
            'index', 'serial', 'nsid', 'uuid', 'nguid', 'eui64',
            'logical_block_size', 'physical_block_size',
        )}
        for row in devices
    ]
    payload = json.dumps(fields, sort_keys=True, separators=(',', ':')).encode()
    return hashlib.sha256(payload).hexdigest()


def _backing(devices: list[dict[str, Any]]) -> str:
    """Hash the current PVE backing-volume relationship for comparison evidence."""
    fields = [
        {key: row.get(key) for key in ('index', 'slot', 'volid', 'path')}
        for row in devices
    ]
    payload = json.dumps(fields, sort_keys=True, separators=(',', ':')).encode()
    return hashlib.sha256(payload).hexdigest()


def _digest_record(record: dict[str, Any]) -> str:
    """Return the stable SHA-256 digest for one qualification record."""
    clean = dict(record)
    clean.pop('evidence_sha256', None)
    payload = json.dumps(clean, sort_keys=True, separators=(',', ':')).encode()
    return hashlib.sha256(payload).hexdigest()


def _seal(record: dict[str, Any]) -> dict[str, Any]:
    """Attach a self-digest to one Virtual NVMe evidence record."""
    record['evidence_sha256'] = _digest_record(record)
    return record


def _baseline(path: Path | None) -> dict[str, Any] | None:
    """Load and verify one immutable baseline qualification record."""
    if path is None:
        return None
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise ValueError('baseline evidence must contain one JSON object')
    claimed = str(data.get('evidence_sha256') or '')
    if not claimed or claimed != _digest_record(data):
        raise ValueError('baseline evidence digest is missing or invalid')
    return data



def _status_error(record: dict[str, Any], label: str) -> str:
    """Convert an explicit engine error status into a qualification failure."""
    return f'{label} reports an error' if record.get('status') == 'error' else ''



def _baseline_errors(vmid: str, phase: str, baseline: dict[str, Any] | None) -> list[str]:
    """Validate baseline provenance before comparing lifecycle evidence."""
    if phase == 'baseline' or baseline is None:
        return []
    errors = []
    if baseline.get('phase') != 'baseline':
        errors.append('reference evidence is not a baseline phase')
    if str(baseline.get('vmid') or '') != str(vmid):
        errors.append('baseline VMID does not match the current VM')
    claimed = str(baseline.get('evidence_sha256') or '')
    if not claimed or claimed != _digest_record(baseline):
        errors.append('baseline evidence digest is missing or invalid')
    return errors

def _comparison_errors(phase: str, baseline: dict[str, Any] | None,
                       identity: str, backing: str) -> tuple[list[str], bool | None]:
    """Evaluate phase-specific identity/backing invariants against a baseline."""
    if phase == 'baseline':
        return [], None
    if baseline is None:
        return ['baseline evidence is required for non-baseline phases'], None
    errors: list[str] = []
    if baseline.get('device_identity_sha256') != identity:
        errors.append('guest-visible NVMe identity differs from baseline')
    old_backing = str(baseline.get('backing_identity_sha256') or '')
    changed = old_backing != backing if old_backing else None
    if phase == 'after-storage-move' and changed is False:
        errors.append('storage-move phase did not change backing identity')
    return errors, changed

def collect(vmid: str, phase: str, baseline: dict[str, Any] | None = None) -> dict[str, Any]:
    """Collect VM/device health without mutating VM or storage configuration."""
    client = ProxmoxClient(dry_run=False)
    current_layout = layout(client, vmid)
    current_verify = verify(client, vmid)
    current_preflight = preflight(client, vmid)
    devices = current_layout.get('data', {}).get('devices', [])
    identity = _identity(devices)
    backing = _backing(devices)
    errors = [item for item in (
        _status_error(current_verify, 'Virtual NVMe verify'),
        _status_error(current_preflight, 'Virtual NVMe preflight'),
    ) if item]
    errors.extend(_baseline_errors(vmid, phase, baseline))
    comparison, backing_changed = _comparison_errors(phase, baseline, identity, backing)
    errors.extend(comparison)
    record = {
        'schema': 3, 'phase': phase, 'vmid': str(vmid), 'observed_at': time.time(),
        'host': socket.gethostname(), 'kernel': platform.release(), 'ok': not errors,
        'errors': errors, 'device_identity_sha256': identity,
        'backing_identity_sha256': backing, 'backing_changed': backing_changed,
        'baseline_host': str((baseline or {}).get('host') or ''),
        'baseline_sha256': str((baseline or {}).get('evidence_sha256') or ''), 'layout': current_layout,
        'verify': current_verify, 'preflight': current_preflight, 'qemu': capabilities(),
        'live_migration_supported': False,
        'live_migration_reason': 'custom QEMU args/backing volumes are not integrated with native PVE block migration',
    }
    return _seal(record)


def parser() -> argparse.ArgumentParser:
    """Build the live qualification command-line interface."""
    root = argparse.ArgumentParser(prog="pve-toolkit-vnvme-qualify", description=__doc__)
    root.add_argument('--vmid', required=True)
    root.add_argument('--phase', choices=PHASES, required=True)
    root.add_argument('--baseline', type=Path)
    root.add_argument('--output', type=Path)
    return root


def main() -> int:
    """Print and optionally persist one Virtual NVMe qualification record."""
    args = parser().parse_args()
    try:
        result = collect(args.vmid, args.phase, _baseline(args.baseline))
    except (OSError, ValueError, VirtualNvmeError, json.JSONDecodeError) as exc:
        result = {'schema': 3, 'phase': args.phase, 'vmid': args.vmid, 'ok': False, 'errors': [str(exc)]}
    text = json.dumps(result, indent=2, sort_keys=True) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding='utf-8')
    print(text, end='')
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
