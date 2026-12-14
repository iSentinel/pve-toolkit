"""Review externally pinned diagnostic claims without granting authority."""
from __future__ import annotations

import json

from qa_disposable_contract import SHA, decode, digest, pattern, report, unique

SCHEMA = 'pve-toolkit/qa-diagnostic-report/1'
MAX_REPORT = 1024 * 1024
FIELDS = {'schema', 'context_sha256', 'receipt'}
RECEIPT_FIELDS = {'status', 'issues', 'cleanup', 'bytes', 'sha256',
                  'execution_authority'}
STATES = ('PERSISTED', 'NOT_PUBLISHED', 'PERSISTENCE_UNCERTAIN')


def _receipt(raw: bytes, pin: str, context: str) -> dict:
    """Bind the exact original receipt to an independently supplied context."""
    if not pattern(pin, SHA) or not pattern(context, SHA):
        raise ValueError('invalid pins')
    row = decode(raw)
    if (digest(raw) != pin or set(row) != FIELDS or row['schema'] != SCHEMA
            or row['context_sha256'] != context):
        raise ValueError('receipt identity mismatch')
    r = row['receipt']
    if type(r) is not dict or set(r) not in (
            RECEIPT_FIELDS, RECEIPT_FIELDS | {'staging_name'}):
        raise ValueError('receipt fields')
    if (r['status'] not in STATES or r['execution_authority'] is not False
            or type(r['bytes']) is not int or not 0 < r['bytes'] <= MAX_REPORT
            or not pattern(r['sha256'], SHA)
            or r['cleanup'] not in ('COMPLETE', 'UNCERTAIN', 'NOT_APPLICABLE')
            or type(r['issues']) is not list
            or not all(type(x) is str for x in r['issues'])):
        raise ValueError('invalid receipt')
    if r['status'] == 'PERSISTED' and (r['cleanup'] == 'NOT_APPLICABLE'
            or set(r['issues']) - {'DIRECTORY_CLOSE_UNCERTAIN'}):
        raise ValueError('contradictory persistence claim')
    if ('staging_name' in r and (r['cleanup'] != 'UNCERTAIN'
            or not pattern(r['staging_name'], r'\.report-[0-9a-f]{32}\.tmp'))):
        raise ValueError('invalid staging claim')
    return r


def _diagnostic(raw: bytes, receipt: dict) -> str:
    """Check exact report bytes, not the underlying diagnostic event."""
    if (type(raw) is not bytes or len(raw) != receipt['bytes']
            or digest(raw) != receipt['sha256']):
        raise ValueError('report mismatch')
    row = json.loads(raw.decode('utf-8'), object_pairs_hook=unique)
    if (type(row) is not dict or row.get('execution_authority') is not False
            or row.get('semantic_result_verified') is not False
            or row.get('status') not in ('EVIDENCE_COMPLETE', 'EVIDENCE_HOLD')):
        raise ValueError('invalid diagnostic claim')
    encoded = (json.dumps(row, sort_keys=True, indent=2, allow_nan=False)
               + '\n').encode('utf-8')
    if encoded != raw:
        raise ValueError('noncanonical report')
    return row['status']


def _result(state: str, matched: bool = False, diagnostic: str | None = None,
            persistence: str | None = None, cleanup: str | None = None) -> dict:
    """Use existing held-result conventions; never authenticate the producer."""
    result = report(state)
    result.update(schema=SCHEMA, report_bytes_matched=matched,
                  diagnostic_claim=diagnostic, persistence_claim=persistence,
                  cleanup_claim=cleanup, source_authenticated=False,
                  durability_verified=False, semantic_result_verified=False,
                  execution_authority=False, product_runtime_verified=False)
    return result


def review(context_sha256: str, receipt_sha256: str, receipt_raw: bytes,
           report_raw: bytes) -> dict:
    """Compare offline data and caller-provided pins; never read host files."""
    try:
        receipt = _receipt(receipt_raw, receipt_sha256, context_sha256)
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        return _result('diagnostic-receipt-invalid-held')
    try:
        diagnostic = _diagnostic(report_raw, receipt)
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        return _result('diagnostic-report-invalid-held')
    state = ('diagnostic-claims-held' if receipt['status'] == 'PERSISTED'
             else 'diagnostic-persistence-unconfirmed-held')
    return _result(state, True, diagnostic, receipt['status'], receipt['cleanup'])
