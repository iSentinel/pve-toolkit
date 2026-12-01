"""Review pinned disposable QA resource claims; grant no authority."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

SCHEMA = 'pve-toolkit/qa-disposable/1'
MAX_RECORD = 65536
MAX_RESOURCES = 64
TOKEN = r'[0-9a-f]{32}'
SHA = r'[0-9a-f]{64}'
NODE = r'[A-Za-z0-9][A-Za-z0-9-]{0,62}'
PINS = {'lab', 'campaign', 'round', 'candidate_sha256', 'nodes'}
RESOURCE = {'kind', 'node', 'locator', 'identity_sha256'}
CLAIMS = {'scope', 'isolated', 'disposable', 'exclusive', 'inactive'}
APPROVAL = {'scope_sha256', 'approval_id', 'issued_at', 'expires_at'}
LOCATORS = {'vm': r'[1-9][0-9]{2,8}', 'storage': NODE,
            'lun': r'[0-9a-f]{64}',
            'pf': r'[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]',
            'vf': r'[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]'}


def pattern(value: Any, regex: str) -> bool:
    """Require a bounded string of the exact expected shape."""
    return type(value) is str and len(value) <= 64 and bool(
        re.fullmatch(regex, value))


def uint(value: Any) -> bool:
    """Reject booleans, negative and unbounded integers."""
    return type(value) is int and 0 <= value < 2**63


def unique(pairs: list[tuple[str, Any]]) -> dict:
    """Reject duplicate keys at every depth."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate key')
        result[key] = value
    return result


def canonical(value: Any) -> bytes:
    """Encode the canonical ASCII representation."""
    return json.dumps(value, ensure_ascii=True, sort_keys=True,
                      separators=(',', ':'), allow_nan=False).encode('ascii')


def decode(raw: Any) -> dict:
    """Decode a bounded canonical record without duplicate keys."""
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_RECORD:
        raise ValueError('invalid record size')
    try:
        row = json.loads(raw.decode('ascii'), object_pairs_hook=unique)
        if type(row) is not dict or canonical(row) != raw:
            raise ValueError('noncanonical record')
    except (UnicodeError, RecursionError) as exc:
        raise ValueError('invalid record') from exc
    return row


def digest(raw: bytes) -> str:
    """Return SHA-256 of the exact supplied bytes."""
    return hashlib.sha256(raw).hexdigest()


def valid_nodes(nodes: Any) -> bool:
    """Require an explicitly ordered unique bounded census."""
    return (type(nodes) is list and 1 <= len(nodes) <= 32
            and all(pattern(node, NODE) for node in nodes)
            and nodes == sorted(set(nodes)))


def valid_pins(pins: Any) -> bool:
    """Validate lab, campaign, round and candidate scope."""
    return (type(pins) is dict and set(pins) == PINS
            and all(pattern(pins[key], TOKEN)
                    for key in ('lab', 'campaign', 'round'))
            and pattern(pins['candidate_sha256'], SHA)
            and valid_nodes(pins['nodes']))


def _resource(row: Any, nodes: list[str]) -> bool:
    """Validate an exact typed resource locator and identity digest."""
    if type(row) is not dict or set(row) != RESOURCE:
        return False
    kind = row['kind']
    return (type(kind) is str and kind in LOCATORS
            and type(row['node']) is str and row['node'] in nodes
            and pattern(row['locator'], LOCATORS[kind])
            and pattern(row['identity_sha256'], SHA))


def _locator(row: dict) -> tuple:
    """Collapse PF and VF BDFs into one node-local namespace."""
    kind = row['kind']
    if kind == 'vm':
        return kind, row['locator']  # VM IDs are cluster-wide.
    if kind in ('lun', 'storage'):
        return kind, row['locator']  # Conservative cluster-wide identity.
    return ('pci' if kind in ('pf', 'vf') else kind,
            row['node'], row['locator'])


def _resources(rows: Any, nodes: list[str]) -> bool:
    """Reject duplicate locators and reused identity digests."""
    if (type(rows) is not list or not 1 <= len(rows) <= MAX_RESOURCES
            or not all(_resource(row, nodes) for row in rows)):
        return False
    keys = [_locator(row) for row in rows]
    identities = [row['identity_sha256'] for row in rows]
    return (len(set(keys)) == len(keys)
            and len(set(identities)) == len(identities)
            and rows == sorted(rows, key=canonical))


def read_scope(raw: bytes, expected: str, pins: dict) -> dict:
    """Read the exact externally pinned resource set; never discover one."""
    if not valid_pins(pins) or not pattern(expected, SHA):
        raise ValueError('invalid pins')
    row = decode(raw)
    if (digest(raw) != expected or set(row) != {'schema', 'pins', 'resources'}
            or row['schema'] != SCHEMA or not valid_pins(row['pins'])
            or row['pins'] != pins
            or not _resources(row['resources'], pins['nodes'])):
        raise ValueError('invalid scope')
    return row


def _approval(raw: Any, expected: Any, scope: str, now: Any) -> bool:
    """Compare an independent approval digest and claimed validity interval."""
    if not pattern(expected, SHA) or not uint(now):
        return False
    try:
        row = decode(raw)
    except ValueError:
        return False
    return (digest(raw) == expected and set(row) == APPROVAL
            and row['scope_sha256'] == scope
            and pattern(row['approval_id'], TOKEN)
            and uint(row['issued_at']) and uint(row['expires_at'])
            and row['issued_at'] <= now < row['expires_at']
            and row['expires_at'] - row['issued_at'] <= 86400)


def _observation(raw: Any, scope: str, resources: list) -> dict:
    """Require an exact resource census with explicit positive claims."""
    row = decode(raw)
    if set(row) != {'scope_sha256', 'claims'} or row['scope_sha256'] != scope:
        raise ValueError('foreign observation')
    claims = row['claims']
    if type(claims) is not list or len(claims) != len(resources):
        raise ValueError('incomplete claims')
    for claim, resource in zip(claims, resources):
        if (type(claim) is not dict or set(claim) != CLAIMS
                or claim['scope'] != resource
                or any(type(claim[key]) is not bool
                       for key in CLAIMS - {'scope'})):
            raise ValueError('invalid resource claim')
    return row


def report(state: str) -> dict:
    """Return only held state, with no resource or approval identifiers."""
    return {'schema': SCHEMA, 'state': state,
            'claims_match': state == 'claims-match-held',
            'approval_authenticated': False, 'ownership_verified': False,
            'isolation_verified': False, 'freshness_verified': False,
            'allocation_allowed': False, 'campaign_allowed': False,
            'fault_allowed': False, 'reset_allowed': False,
            'cleanup_allowed': False, 'replay_allowed': False,
            'publication_allowed': False}


def review(pins: dict, scope_raw: bytes, scope_sha256: str,
           approval_raw: bytes, approval_sha256: str, now: int,
           initial: bytes, final: bytes) -> dict:
    """Compare claims; no signature, live observation or authorization."""
    try:
        scope = read_scope(scope_raw, scope_sha256, pins)
    except ValueError:
        return report('scope-invalid-held')
    if not _approval(approval_raw, approval_sha256, scope_sha256, now):
        return report('approval-invalid-held')
    try:
        before = _observation(initial, scope_sha256, scope['resources'])
        after = _observation(final, scope_sha256, scope['resources'])
    except ValueError:
        return report('observation-invalid-held')
    if before != after:
        return report('changed-held')
    if not all(claim[key] for claim in before['claims']
               for key in CLAIMS - {'scope'}):
        return report('adverse-held')
    return report('claims-match-held')
