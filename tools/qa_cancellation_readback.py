"""Review pinned local cancellation claims without executing cancellation."""
from __future__ import annotations

import qa_invocation_publication as publication
import qa_runner_result_contract as runner
from qa_disposable_contract import SHA, TOKEN, pattern

SCHEMA = 'pve-toolkit/qa-cancellation-readback/1'
FIELDS = {'schema', 'publication_sha256', 'invocation_sha256',
          'request_id', 'request_status', 'acknowledged_request_id'}
STATES = ('none-observed', 'requested', 'unknown')


def _held(state: str) -> dict:
    """No observed cancellation claim grants authority or permits replay."""
    result = publication._held(state)
    result.update(schema=SCHEMA, cancellation_acknowledged=False)
    return result


def _validate(raw: bytes, pin: str, publication_pin: str,
              invocation_pin: str) -> dict:
    """Bind a canonical claim to the exact publication and invocation pins."""
    row = runner._pinned(raw, pin)
    if (set(row) != FIELDS or row['schema'] != SCHEMA
            or row['publication_sha256'] != publication_pin
            or row['invocation_sha256'] != invocation_pin
            or type(row['request_status']) is not str
            or row['request_status'] not in STATES):
        raise ValueError('foreign cancellation observation')
    request, ack = row['request_id'], row['acknowledged_request_id']
    if row['request_status'] == 'requested':
        if not pattern(request, TOKEN) or (ack is not None and ack != request):
            raise ValueError('foreign cancellation acknowledgement')
    elif request is not None or ack is not None:
        raise ValueError('contradictory cancellation observation')
    return row


def review(publication_args: dict, initial_raw: bytes, initial_sha256: str,
           final_raw: bytes, final_sha256: str) -> dict:
    """Reconcile two independent pinned observations; no native acknowledgement."""
    try:
        prior = publication.review(**publication_args)
        base = prior['state']
        if base not in ('publication-claims-match-held', 'publication-already-held',
                        'cancellation-unresolved-held'):
            return _held(base)
        pin = publication_args['observation_sha256']
        invocation = publication_args['result_args']['invocation_sha256']
        if not pattern(pin, SHA) or not pattern(invocation, SHA):
            raise ValueError('invalid context')
        before = _validate(initial_raw, initial_sha256, pin, invocation)
        after = _validate(final_raw, final_sha256, pin, invocation)
        row = runner._pinned(publication_args['observation_raw'], pin)
    except (ValueError, TypeError, KeyError):
        return _held('cancellation-invalid-held')
    if before != after:
        return _held('cancellation-changed-held')
    if before['request_status'] != row['cancellation']:
        return _held('cancellation-conflict-held')
    result = _held(_classify(before))
    result['publication_claim_state'] = publication._classify(
        dict(row, cancellation='none-observed'))
    result['runner_claim_state'] = prior['runner_claim_state']
    return result


def _classify(row: dict) -> str:
    """Distinguish stable absence, pending request and claimed acknowledgement."""
    if row['request_status'] == 'unknown':
        return 'cancellation-unknown-held'
    if row['request_status'] == 'requested':
        return ('cancellation-ack-claim-held' if row['acknowledged_request_id']
                else 'cancellation-pending-held')
    return 'cancellation-none-observed-held'
