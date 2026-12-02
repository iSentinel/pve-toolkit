"""Review pinned invocation publication claims; no filesystem or native action."""
from __future__ import annotations

import qa_runner_result_contract as runner
from qa_disposable_contract import SHA, decode, digest, pattern, report

SCHEMA = 'pve-toolkit/qa-invocation-publication/1'
FIELDS = {'schema', 'receipt_sha256', 'generation', 'job_sha256',
          'invocation_sha256', 'executable_sha256', 'report_sha256',
          'prior_report_sha256', 'readback_sha256', 'create_status',
          'cancellation'}
CREATE_STATES = ('created', 'exists', 'unknown')
CANCEL_STATES = ('none-observed', 'requested', 'unknown')


def _held(state: str) -> dict:
    """Project only fixed diagnostics, never authorization or live evidence."""
    result = report(state)
    result.update(schema=SCHEMA, executable_authenticated=False,
                  invocation_authenticated=False, publication_verified=False,
                  durability_verified=False, cancellation_verified=False,
                  containment_verified=False, replay_allowed=False,
                  resource_release_allowed=False, live_pass_verified=False)
    return result


def _context(args: dict) -> dict:
    """Bind a supplied observation to the existing held result contract."""
    job_args = args['job_args']
    receipt = job_args['receipt_args']
    evidence = args['evidence']
    raw = job_args['initial'][args['node']]
    provenance = decode(job_args['provenance_raw'])
    return dict(receipt_sha256=receipt['receipt_sha256'],
                generation=receipt['generation'], job_sha256=digest(raw),
                invocation_sha256=args['invocation_sha256'],
                executable_sha256=provenance['runner_sha256'],
                report_sha256=evidence['report_sha256'])


def _observation(raw: bytes, pin: str, context: dict) -> dict:
    """Require exact canonical bounded claims and an independent digest pin."""
    row = runner._pinned(raw, pin)
    if (set(row) != FIELDS or row['schema'] != SCHEMA
            or any(row[k] != v for k, v in context.items())
            or type(row['create_status']) is not str
            or row['create_status'] not in CREATE_STATES
            or type(row['cancellation']) is not str
            or row['cancellation'] not in CANCEL_STATES):
        raise ValueError('foreign publication observation')
    for key in ('prior_report_sha256', 'readback_sha256'):
        if row[key] is not None and not pattern(row[key], SHA):
            raise ValueError('invalid digest claim')
    return row


def _classify(row: dict) -> str:
    """Never equate missing evidence or cancellation with safe replay."""
    if row['cancellation'] != 'none-observed':
        return 'cancellation-unresolved-held'
    prior = row['prior_report_sha256']
    current = row['report_sha256']
    if prior is not None:
        if row['create_status'] == 'created':
            return 'publication-contradictory-held'
        if prior != current or row['readback_sha256'] != prior:
            return 'publication-conflict-held'
        if row['create_status'] != 'exists':
            return 'publication-unknown-held'
        return 'publication-already-held'
    if row['create_status'] != 'created' or row['readback_sha256'] is None:
        return 'publication-unknown-held'
    if row['readback_sha256'] != current:
        return 'publication-conflict-held'
    return 'publication-claims-match-held'


def review(result_args: dict, observation_raw: bytes,
           observation_sha256: str, final_raw: bytes) -> dict:
    """Compare synthetic claims; no native authentication or durable write."""
    try:
        state = runner.review(**result_args)['state']
        if state not in ('runner-claims-match-held', 'runner-adverse-held'):
            return _held(state)
        context = _context(result_args)
        row = _observation(observation_raw, observation_sha256, context)
    except (ValueError, KeyError, TypeError):
        return _held('publication-invalid-held')
    if type(final_raw) is not bytes or final_raw != observation_raw:
        return _held('publication-changed-held')
    result = _held(_classify(row))
    result['runner_claim_state'] = state
    return result
