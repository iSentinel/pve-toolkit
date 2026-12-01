"""Compose offline support evidence without authorizing any live operation."""
from __future__ import annotations

from typing import Any

from support_job_contract import completed_digest, review_poll
from support_retention_contract import review_retained

SCHEMA = 'pve-toolkit/support-evidence/1'
ARCHIVE_FIELDS = {'generation', 'name', 'observation'}


def _report(state: str) -> dict:
    """Project only held classifications, without identifying raw evidence."""
    return {'schema': SCHEMA, 'state': state,
            'observations_match': state == 'completion-match-held',
            'authority_verified': False, 'source_authenticated': False,
            'ownership_authenticated': False, 'freshness_verified': False,
            'durability_verified': False, 'writer_exclusion_verified': False,
            'collection_allowed': False, 'publication_allowed': False,
            'transfer_allowed': False, 'download_allowed': False,
            'retention_allowed': False, 'cleanup_allowed': False,
            'replay_allowed': False, 'cancellation_confirmed': False}


def _archive_scope(value: Any) -> bool:
    """Require explicit named observations rather than a discovered archive."""
    return type(value) is dict and set(value) == ARCHIVE_FIELDS


def _review_archive(pins: dict, expected: str, initial: Any, final: Any,
                    job: dict) -> str:
    """Bind both named archive observations to the completed job."""
    if not _archive_scope(initial) or not _archive_scope(final):
        return 'archive-unknown-held'
    name = f"summary-{pins['generation']}-{expected}.tar.gz"
    for item in (initial, final):
        if (type(item['generation']) is not str
                or type(item['name']) is not str):
            return 'archive-invalid-held'
        if item['generation'] != pins['generation'] or item['name'] != name:
            return 'archive-foreign-held'
    before, after = initial['observation'], final['observation']
    result = review_retained(pins['generation'], pins['generation'], name,
                             expected, before, after)
    if result['state'] != 'match-held':
        return 'archive-' + result['state']
    meta = job['metadata']
    if (after['dev'], after['ino']) == (meta['dev'], meta['ino']):
        return 'archive-identity-conflict-held'
    return 'completion-match-held'


def review_completion(pins: dict, worker: dict, retained: Any,
                      initial_job: Any, final_job: Any, cancel_before: Any,
                      cancel_after: Any, archive_initial: Any,
                      archive_final: Any) -> dict:
    """Corroborate a pinned completion and two named archive observations."""
    first = review_poll(pins, retained, initial_job, cancel_before,
                        cancel_after)
    if first['state'] != 'observation-match-held':
        return _report(first['state'])
    try:
        expected = completed_digest(pins, worker, retained)
    except ValueError:
        return _report('invalid-completion-held')
    state = _review_archive(pins, expected, archive_initial, archive_final,
                            retained)
    last = review_poll(pins, initial_job, final_job, cancel_before,
                       cancel_after)
    if last['state'] != 'observation-match-held':
        return _report(last['state'])
    return _report(state)
