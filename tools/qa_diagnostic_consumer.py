"""Compare retained diagnostic observations without operational authority."""
from __future__ import annotations

import qa_diagnostic_report_contract as diagnostic
from qa_disposable_contract import SHA, digest, pattern, report

SCHEMA = 'pve-toolkit/qa-diagnostic-consumer/1'
PINS = {'context_sha256', 'receipt_sha256'}
FIELDS = {'receipt', 'report'}


def _held(state: str, claim: dict | None = None) -> dict:
    """Preserve held classifications without exposing raw evidence."""
    result = report(state)
    result.update(schema=SCHEMA, observations_match=False,
                  report_bytes_matched=False, diagnostic_claim=None,
                  persistence_claim=None, cleanup_claim=None,
                  source_authenticated=False, durability_verified=False,
                  semantic_result_verified=False, execution_authority=False,
                  product_runtime_verified=False, retention_verified=False,
                  resource_release_allowed=False)
    if claim is not None:
        result.update(observations_match=True,
                      report_bytes_matched=claim['report_bytes_matched'],
                      diagnostic_claim=claim['diagnostic_claim'],
                      persistence_claim=claim['persistence_claim'],
                      cleanup_claim=claim['cleanup_claim'])
    return result


def _valid(value: object) -> bool:
    """Require bounded byte snapshots, not paths or inferred evidence."""
    return (type(value) is dict and set(value) == FIELDS
            and type(value['receipt']) is bytes
            and 0 < len(value['receipt']) <= 65536
            and type(value['report']) is bytes
            and 0 < len(value['report']) <= diagnostic.MAX_REPORT)


def review(pins: dict, initial: dict, final: dict) -> dict:
    """Compare two externally supplied observations and independent pins."""
    if (type(pins) is not dict or set(pins) != PINS
            or not all(pattern(v, SHA) for v in pins.values())):
        return _held('diagnostic-pins-invalid-held')
    if not _valid(initial) or not _valid(final):
        return _held('diagnostic-observation-incomplete-held')
    if initial != final:
        return _held('diagnostic-observation-changed-held')
    if digest(initial['receipt']) != pins['receipt_sha256']:
        return _held('diagnostic-receipt-foreign-held')
    claim = diagnostic.review(pins['context_sha256'], pins['receipt_sha256'],
                              initial['receipt'], initial['report'])
    if not claim['report_bytes_matched']:
        return _held(claim['state'])
    if claim['persistence_claim'] != 'PERSISTED':
        state = 'diagnostic-persistence-unconfirmed-held'
    elif claim['cleanup_claim'] != 'COMPLETE':
        state = 'diagnostic-cleanup-unconfirmed-held'
    elif claim['diagnostic_claim'] != 'EVIDENCE_COMPLETE':
        state = 'diagnostic-incomplete-held'
    else:
        state = 'diagnostic-observations-match-held'
    return _held(state, claim)
