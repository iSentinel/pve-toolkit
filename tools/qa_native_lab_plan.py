"""Review an exact synthetic containment plan; never authorize or execute it."""
from __future__ import annotations

from qa_disposable_contract import SHA, TOKEN, decode, digest, pattern

SCHEMA = 'pve-toolkit/qa-native-lab-plan/1'
SCOPE = 'ONE_DISPOSABLE_SYNTHETIC_CONTAINMENT_ROUND'
CASES = (
    'normal', 'nonzero', 'dual-limit', 'stdout-overflow', 'stderr-overflow',
    'timeout', 'closed-pipes-timeout', 'cancel', 'detached-descendant',
    'inherited-pipe-holder', 'resource-limit',
)
LIMITS = {'stream_bytes': 4194304, 'pids_max': 16,
          'memory_bytes': 134217728, 'cpu_quota_us': 50000,
          'cpu_period_us': 100000, 'case_seconds': 10,
          'cleanup_seconds': 5, 'round_seconds': 180}
PINS = {'lab', 'campaign', 'candidate_sha256', 'scope_sha256',
        'fixture_sha256', 'runner_sha256', 'preflight_sha256'}
FIELDS = {'schema', 'scope', 'pins', 'platform', 'limits', 'cases',
          'max_attempts', 'stop_on_unknown'}


def valid_pins(pins: dict) -> bool:
    """Require explicit opaque lab identifiers and all independent digests."""
    return (type(pins) is dict and set(pins) == PINS
            and all(pattern(pins[k], TOKEN) for k in ('lab', 'campaign'))
            and all(pattern(pins[k], SHA) for k in PINS - {'lab', 'campaign'}))


def _valid_limits(limits: dict) -> bool:
    """Require exact proposed caps, rejecting boolean/integer aliases."""
    return (type(limits) is dict and set(limits) == set(LIMITS)
            and all(type(limits[k]) is int and limits[k] == v
                    for k, v in LIMITS.items()))


def _held(state: str) -> dict:
    """A matching plan is not approval, delegation or execution evidence."""
    return {'schema': SCHEMA, 'state': state, 'approval_verified': False,
            'delegation_verified': False, 'containment_verified': False,
            'execution_allowed': False, 'cleanup_allowed': False,
            'release_allowed': False}


def review(raw: bytes, expected: str, pins: dict) -> dict:
    """Check a pinned fixed plan only; no native observation or effects."""
    try:
        if not valid_pins(pins) or not pattern(expected, SHA):
            raise ValueError('invalid external pins')
        row = decode(raw)
        if (digest(raw) != expected or set(row) != FIELDS
                or row['schema'] != SCHEMA or row['scope'] != SCOPE
                or row['platform'] != 'pve9.3-debian13'
                or not valid_pins(row['pins']) or row['pins'] != pins
                or not _valid_limits(row['limits'])
                or type(row['cases']) is not list
                or row['cases'] != list(CASES)
                or type(row['max_attempts']) is not int
                or row['max_attempts'] != 1
                or row['stop_on_unknown'] is not True):
            raise ValueError('invalid plan')
    except (ValueError, TypeError, KeyError):
        return _held('invalid-plan-held')
    return _held('plan-claims-match-held')
