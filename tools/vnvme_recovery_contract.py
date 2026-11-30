"""Offline-only Virtual NVMe intent record and held-state validation.

No filesystem, cluster, worker or mutation operation is performed here.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

SCHEMA = 'pve-toolkit/vnvme-intent/1'
MAX_BYTES = 16384
ACTIONS = {
    'create-unused': 'vnvmecreate', 'attach': 'vnvmeattach',
    'detach': 'vnvmedetach', 'set-params': 'vnvmeparams',
    'activate': 'vnvmeactivate', 'repair': 'vnvmerepair',
    'move-storage': 'vnvmmove', 'migrate-node': 'vnvmmigrate',
}
UPID = re.compile(
    r'UPID:(?P<node>[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?):'
    r'(?P<pid>[0-9A-Fa-f]{8}):(?P<pstart>[0-9A-Fa-f]{8,9}):'
    r'(?P<start>[0-9A-Fa-f]{8}):(?P<type>[^:\s/]+):'
    r'(?P<vmid>[^:\s/]+):(?P<owner>[^:\s/]+):', re.ASCII)
INTENT_KEYS = frozenset(('schema', 'operation_id', 'vmid', 'node', 'owner',
                         'upid', 'action', 'config_sha256', 'backing_sha256',
                         'request_sha256'))
STATES = frozenset(('unknown-held', 'verified-held'))


def _hex(value: Any, length: int) -> bool:
    """Accept only canonical lower-case hexadecimal strings."""
    return isinstance(value, str) and re.fullmatch(
        rf'[0-9a-f]{{{length}}}', value) is not None


def canonical(record: dict[str, Any]) -> bytes:
    """Encode bounded, deterministic ASCII JSON without nonfinite numbers."""
    raw = json.dumps(record, sort_keys=True, separators=(',', ':'),
                     ensure_ascii=True, allow_nan=False).encode('ascii')
    if len(raw) > MAX_BYTES:
        raise ValueError('Record exceeds size limit')
    return raw


def digest(record: dict[str, Any]) -> str:
    """Hash canonical record bytes; this is not a signature."""
    return hashlib.sha256(canonical(record)).hexdigest()


def validate_intent(record: dict[str, Any]) -> None:
    """Validate exact schema and bind the native worker to the intended VM."""
    if not isinstance(record, dict) or record.keys() != INTENT_KEYS:
        raise ValueError('Invalid intent fields')
    if record['schema'] != SCHEMA or not _hex(record['operation_id'], 32):
        raise ValueError('Invalid schema or operation identity')
    vmid = record['vmid']
    if type(vmid) is not int or not 100 <= vmid <= 999999999:
        raise ValueError('Invalid VMID')
    for key in ('config_sha256', 'backing_sha256', 'request_sha256'):
        if not _hex(record[key], 64):
            raise ValueError(f'Invalid {key}')
    action, upid = record['action'], record['upid']
    if not isinstance(action, str) or action not in ACTIONS:
        raise ValueError('Invalid operation action')
    match = UPID.fullmatch(upid) if isinstance(upid, str) and len(upid) <= 512 else None
    if not match:
        raise ValueError('Invalid native task identity')
    fields = match.groupdict()
    if (fields['type'] != ACTIONS[action] or fields['vmid'] != str(vmid)
            or fields['node'] != record['node'] or fields['owner'] != record['owner']
            or not all(int(fields[key], 16) for key in ('pid', 'pstart', 'start'))
            or not re.fullmatch(r'[^!@\s]+@[^!@\s]+(?:![^!@\s]+)?', fields['owner'])):
        raise ValueError('Native task does not bind intent')
    canonical(record)


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Reject duplicate JSON keys rather than silently accepting the last."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate record field')
        result[key] = value
    return result


def decode_intent(raw: bytes) -> dict[str, Any]:
    """Refuse malformed, oversized, noncanonical or ambiguous intent bytes."""
    if not isinstance(raw, bytes) or len(raw) > MAX_BYTES:
        raise ValueError('Invalid intent byte length')
    try:
        record = json.loads(raw.decode('ascii'), object_pairs_hook=_unique)
    except (UnicodeError, RecursionError) as exc:
        raise ValueError('Invalid intent encoding') from exc
    validate_intent(record)
    if canonical(record) != raw:
        raise ValueError('Noncanonical intent bytes')
    return record


def held_outcome(intent: dict[str, Any], state: str,
                 evidence_sha256: str) -> dict[str, Any]:
    """Construct a candidate held outcome; never authorize release or replay."""
    validate_intent(intent)
    if not isinstance(state, str) or state not in STATES:
        raise ValueError('Only held outcomes are supported')
    if not _hex(evidence_sha256, 64):
        raise ValueError('Invalid evidence digest')
    return {'schema': SCHEMA, 'intent_sha256': digest(intent),
            'state': state, 'evidence_sha256': evidence_sha256}


def observe(intent: dict[str, Any], outcome: dict[str, Any] | None = None) -> dict[str, Any]:
    """Evaluate record consistency only, without trusting evidence or releasing."""
    validate_intent(intent)
    state = 'intent-held'
    if outcome is not None:
        if not isinstance(outcome, dict):
            raise ValueError('Invalid outcome')
        expected = held_outcome(intent, outcome.get('state'),
                                outcome.get('evidence_sha256'))
        if outcome != expected:
            raise ValueError('Outcome does not bind intent')
        state = expected['state']
    return {'state': state, 'intent_sha256': digest(intent),
            'evidence_verified': False, 'durability_verified': False,
            'mutation_allowed': False, 'replay_allowed': False,
            'rollback_allowed': False, 'release_allowed': False}
