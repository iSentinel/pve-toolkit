"""Review a first QA reset step without moving or deleting any resources."""
from __future__ import annotations

import qa_job_evidence_contract as jobs
import qa_receipt_contract as receipts
from qa_disposable_contract import decode, digest, pattern, report, SHA

SCHEMA = 'pve-toolkit/qa-reset-evidence/1'
FIELDS = {'schema', 'scope_sha256', 'generation', 'node', 'job',
          'before_receipt_sha256', 'after_receipt_sha256',
          'workspace_sha256', 'archive_sha256', 'source_absent',
          'archive_present', 'worker_absent', 'job_marker'}
FLAGS = {'source_absent', 'archive_present', 'worker_absent', 'job_marker'}


def _result(state: str) -> dict:
    """Return only held classifications, never resource release authority."""
    result = report(state)
    result.update(schema=SCHEMA, reset_verified=False,
                  workspace_authenticated=False,
                  resource_release_allowed=False)
    return result


def _step(before: dict, after: dict) -> str:
    """Require one exact first reset step with unchanged job membership."""
    immutable = set(before) - {'revision', 'reset_started', 'reset_nodes',
                               'retired'}
    if (any(before[k] != after[k] for k in immutable)
            or before['reset_started'] or not after['reset_started']
            or after['revision'] != before['revision'] + 1
            or len(after['reset_nodes']) != 1):
        raise ValueError('invalid first reset transition')
    return after['reset_nodes'][0]


def _observation(raw: bytes, expected: str, context: dict) -> dict:
    """Validate bounded claims and match their separately pinned digest."""
    if (type(raw) is not bytes or len(raw) > jobs.MAX_JOB
            or not pattern(expected, SHA) or digest(raw) != expected):
        raise ValueError('invalid observation digest')
    row = decode(raw)
    if (set(row) != FIELDS or row['schema'] != SCHEMA
            or any(row[k] != v for k, v in context.items())
            or not pattern(row['workspace_sha256'], SHA)
            or row['archive_sha256'] != row['workspace_sha256']
            or any(type(row[k]) is not bool for k in FLAGS)):
        raise ValueError('invalid reset claim')
    return row


def review(job_args: dict, after_args: dict, observation_sha256: str,
           initial: bytes, final: bytes) -> dict:
    """Compare a first reset step without authenticating workspace evidence."""
    try:
        before_state = jobs.review(**job_args)['state']
        if before_state != 'job-terminal-claims-held':
            return _result('prior-jobs-unqualified-held')
        after_state = receipts.review(**after_args)['state']
        if after_state not in ('reset-incomplete-held', 'retired-held'):
            return _result('reset-receipt-unqualified-held')
        before_args = job_args['receipt_args']
        for key in ('pins', 'scope_raw', 'scope_sha256', 'generation'):
            if before_args[key] != after_args[key]:
                return _result('reset-scope-changed-held')
        before = decode(before_args['retained'])
        after = decode(after_args['retained'])
        node = _step(before, after)
        entry = next(j for j in before['jobs'] if j['node'] == node)
        context = dict(scope_sha256=before['scope_sha256'],
                       generation=before['generation'], node=node,
                       job=entry['job'],
                       before_receipt_sha256=before_args['receipt_sha256'],
                       after_receipt_sha256=after_args['receipt_sha256'])
        observed = _observation(initial, observation_sha256, context)
    except (ValueError, TypeError, KeyError, StopIteration):
        return _result('reset-evidence-invalid-held')
    if type(final) is not bytes or initial != final:
        return _result('reset-evidence-changed-held')
    if not all(observed[k] for k in FLAGS):
        return _result('reset-evidence-incomplete-held')
    return _result('first-reset-claims-held')
