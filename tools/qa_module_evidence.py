"""Reconcile supplied module evidence bytes with pinned disposable QA scope."""
from __future__ import annotations

from qa_disposable_contract import SHA, decode, digest, pattern, read_scope

SCHEMA = 'pve-toolkit/qa-module-evidence/1'
MAX_CLAIM = 4096
MAX_OBSERVATION = 256 * 1024
PROFILES = {
    'sriov': ('baseline', 'after-reboot'),
    'timesync': ('baseline', 'after-reboot'),
    'vnvme': ('baseline', 'after-storage-move', 'after-offline-migration',
              'after-restore', 'after-interrupted-operation'),
}
KINDS = {'sriov': ('pf', 'vf'), 'timesync': ('vm',), 'vnvme': ('vm',)}


def _report(state: str) -> dict:
    """Return a redacted held result, never qualification authority."""
    return {'state': state, 'claims_match': state == 'claims-match-held',
            'native_verified': False, 'ownership_verified': False,
            'observation_semantics_verified': False, 'execution_allowed': False,
            'publication_allowed': False, 'release_allowed': False}


def _phase(raw: bytes, expected: str, observation: bytes,
           required: dict) -> bool:
    """Bind a strict phase claim to exact bounded observation bytes."""
    if (type(raw) is not bytes or not 0 < len(raw) <= MAX_CLAIM
            or not pattern(expected, SHA) or digest(raw) != expected
            or type(observation) is not bytes
            or not 0 < len(observation) <= MAX_OBSERVATION):
        raise ValueError('invalid evidence size or digest')
    row = decode(raw)
    if (set(row) != set(required) | {'outcome', 'observation_sha256'}
            or type(row.get('index')) is not int
            or any(row.get(key) != value for key, value in required.items())
            or not pattern(row['observation_sha256'], SHA)
            or row['observation_sha256'] != digest(observation)
            or row['outcome'] not in ('match', 'adverse', 'unknown')):
        raise ValueError('invalid module claim')
    return row['outcome'] == 'match'


def review(module: str, pins: dict, scope_raw: bytes, scope_sha256: str,
           identity: str, phase_digests: tuple[str, ...],
           records: tuple[bytes, ...], observations: tuple[bytes, ...]) -> dict:
    """Verify complete pinned phase bytes for one scoped resource, not outcomes."""
    if type(module) is not str or module not in PROFILES or not pattern(identity, SHA):
        return _report('invalid-held')
    phases = PROFILES[module]
    if any(type(seq) is not tuple or len(seq) != len(phases)
           for seq in (phase_digests, records, observations)):
        return _report('invalid-held')
    try:
        scope = read_scope(scope_raw, scope_sha256, pins)
        resource = next((row for row in scope['resources']
                         if row['identity_sha256'] == identity), None)
        if resource is None or resource['kind'] not in KINDS[module]:
            return _report('invalid-held')
        required = {'schema': SCHEMA, 'platform': 'pve9', 'module': module,
                    'scope_sha256': scope_sha256, 'resource_sha256': identity,
                    'candidate_sha256': pins['candidate_sha256']}
        results = [_phase(raw, expected, obs,
                          dict(required, index=i, phase=phase))
                   for i, (phase, expected, raw, obs) in enumerate(
                       zip(phases, phase_digests, records, observations))]
    except (ValueError, TypeError, OverflowError, RecursionError):
        return _report('invalid-held')
    # Equal bytes across phases cannot demonstrate independent capture.
    if len({digest(item) for item in observations}) != len(phases):
        return _report('duplicate-observation-held')
    return _report('claims-match-held' if all(results)
                   else 'adverse-or-unknown-held')
