"""Review supplied native preflight claims without granting execution authority."""
from __future__ import annotations

import qa_native_lab_plan as plan
from qa_disposable_contract import SHA, TOKEN, decode, digest, pattern, uint

SCHEMA = 'pve-toolkit/qa-native-preflight/1'
SHARED = plan.PINS - {'preflight_sha256'}
IDENTITY = {'boot_id', 'namespace_sha256', 'scope_identity_sha256',
            'owner_identity_sha256'}
STATE = {'mount': 'read-write-reported', 'type': 'domain',
         'controllers': ['cpu', 'memory', 'pids'],
         'subtree_control': [], 'populated': 0, 'pids_current': 0,
         'child_cgroups': 0, 'kill_present': True, 'exclusive': True,
         'delegated': True, 'frozen': 0, 'memory_swap_max': 0}
CAPS = {key: plan.LIMITS[key] for key in ('pids_max', 'memory_bytes',
                                         'cpu_quota_us', 'cpu_period_us')}
MAX_SPAN_NS = 5_000_000_000


def _exact(row: dict, expected: dict) -> bool:
    """Compare closed scalar/list claims without numeric type coercion."""
    return (type(row) is dict and row.keys() == expected.keys()
            and all(type(row[k]) is type(v) and row[k] == v
                    for k, v in expected.items()))


def _identity(row: dict) -> bool:
    """Require opaque boot, scope, namespace and ownership pins."""
    return (type(row) is dict and set(row) == IDENTITY
            and pattern(row['boot_id'], TOKEN)
            and all(pattern(row[key], SHA) for key in IDENTITY - {'boot_id'}))


def _observation(row: dict, identity: dict, sequence: int) -> bool:
    """Require an exact empty, capped leaf claim and bounded sample time."""
    return (type(row) is dict
            and set(row) == {'identity', 'sequence', 'monotonic_ns', 'state',
                             'caps'}
            and _identity(row['identity']) and row['identity'] == identity
            and type(row['sequence']) is int and row['sequence'] == sequence
            and uint(row['monotonic_ns'])
            and _exact(row['state'], STATE) and _exact(row['caps'], CAPS))


def _held(state: str) -> dict:
    """Only fixed diagnostics; never grant native or release authority."""
    return {'schema': SCHEMA, 'state': state, 'identity_verified': False,
            'freshness_verified': False, 'approval_verified': False,
            'delegation_verified': False, 'containment_verified': False,
            'execution_allowed': False, 'cleanup_allowed': False,
            'release_allowed': False}


def review(raw: bytes, pins: dict, identity: dict) -> dict:
    """Compare preflight bytes to independent pins, not live observations."""
    try:
        if not plan.valid_pins(pins) or not _identity(identity):
            raise ValueError('invalid pins')
        row = decode(raw)
        shared = {key: pins[key] for key in SHARED}
        if (digest(raw) != pins['preflight_sha256']
                or set(row) != {'schema', 'pins', 'observations'}
                or row['schema'] != SCHEMA or not _exact(row['pins'], shared)):
            raise ValueError('invalid preflight')
        samples = row['observations']
        if (type(samples) is not list or len(samples) != 2
                or not all(_observation(s, identity, i)
                           for i, s in enumerate(samples, 1))):
            raise ValueError('invalid observations')
        elapsed = samples[1]['monotonic_ns'] - samples[0]['monotonic_ns']
        if not 0 < elapsed <= MAX_SPAN_NS:
            raise ValueError('invalid observation interval')
    except (ValueError, TypeError, KeyError):
        return _held('invalid-preflight-held')
    return _held('preflight-claims-match-held')


def review_pair(plan_raw: bytes, expected_plan: str, raw: bytes,
                pins: dict, identity: dict) -> dict:
    """Compose plan and preflight reviews without circular digest binding."""
    if plan.review(plan_raw, expected_plan, pins)['state'] != (
            'plan-claims-match-held'):
        return _held('invalid-plan-held')
    return review(raw, pins, identity)
