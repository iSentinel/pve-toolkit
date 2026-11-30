"""In-memory model of held intent publication, not a pmxcfs writer."""
from __future__ import annotations

from threading import Lock
from typing import Any

from tools import vnvme_cluster_authority as authority
from tools import vnvme_recovery_contract as recovery


def decision(intent: dict[str, Any], before: dict[str, Any],
             after: dict[str, Any], existing: bytes | None) -> str:
    """Classify a modeled create; never replace an existing intent."""
    comparison = authority.compare(intent, before, after)
    if existing is not None:
        try:
            retained = recovery.decode_intent(existing)
        except ValueError:
            return 'corrupt-held'
        if retained['vmid'] != intent['vmid']:
            return 'corrupt-held'
        if existing == recovery.canonical(intent):
            return 'already-held'
        return 'conflict-held'
    if not comparison['claims_consistent']:
        return 'observation-held'
    return 'model-create-held'


def observe_readback(intent: dict[str, Any], observed: bytes | None) -> dict[str, Any]:
    """Classify modeled readback without treating absence as a retry grant."""
    recovery.validate_intent(intent)
    state = 'unknown-held'
    if observed is not None:
        try:
            recovery.decode_intent(observed)
            if observed == recovery.canonical(intent):
                state = 'matching-held'
            else:
                state = 'conflict-held'
        except ValueError:
            state = 'corrupt-held'
    return {'state': state, 'durability_verified': False,
            'publication_allowed': False, 'mutation_allowed': False,
            'replay_allowed': False, 'rollback_allowed': False,
            'release_allowed': False}


class MemoryJournal:
    """Serialize modeled creates within one process; no persistence or release."""

    def __init__(self) -> None:
        self._records: dict[int, bytes] = {}
        self._lock = Lock()

    def read(self, vmid: int) -> bytes | None:
        """Return immutable modeled bytes, not native journal evidence."""
        with self._lock:
            return self._records.get(vmid)

    def attempt(self, intent: dict[str, Any], before: dict[str, Any],
                after: dict[str, Any]) -> dict[str, Any]:
        """Atomically compare and create only within this in-memory model."""
        if not all(isinstance(record, dict) for record in (intent, before, after)):
            raise ValueError('Expected record dictionaries')
        # All validated fields are scalars; use private snapshots for the decision.
        intent, before, after = dict(intent), dict(before), dict(after)
        recovery.validate_intent(intent)
        raw = recovery.canonical(intent)
        vmid = intent['vmid']
        with self._lock:
            state = decision(intent, before, after, self._records.get(vmid))
            if state == 'model-create-held':
                self._records[vmid] = raw
            stored = self._records.get(vmid)
        return {'state': state, 'model_record_matches': stored == raw,
                'durability_verified': False, 'exclusion_verified': False,
                'publication_allowed': False, 'mutation_allowed': False,
                'replay_allowed': False, 'rollback_allowed': False,
                'release_allowed': False}
