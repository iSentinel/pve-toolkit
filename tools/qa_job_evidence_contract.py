"""Review pinned per-node QA job claims without executing or releasing QA."""
from __future__ import annotations

from typing import Any

import qa_receipt_contract as receipt
from qa_disposable_contract import SHA, decode, digest, pattern, report, uint

SCHEMA = 'pve-toolkit/qa-job-evidence/1'
MAX_JOB = 4096
BOOT = r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}'
FIELDS = {'schema', 'scope_sha256', 'generation', 'node', 'job',
          'candidate_sha256', 'provenance_sha256', 'kind', 'status',
          'phase', 'worker', 'outcome', 'cleanup'}
PROVENANCE = {'candidate_sha256', 'manifest_sha256', 'runner_sha256',
              'qualification_payload_sha256', 'core_sha256'}


def _worker(value: Any) -> bool:
    """Require a typed process incarnation, not just a numeric PID."""
    return (type(value) is dict
            and set(value) == {'pid', 'boot_id', 'start_ticks'}
            and uint(value['pid']) and 1 < value['pid'] < 2**31
            and pattern(value['boot_id'], BOOT)
            and uint(value['start_ticks']) and value['start_ticks'] > 0)


def _provenance(raw: bytes, expected: str, candidate: str) -> None:
    """Compare a separately pinned provenance claim without authentication."""
    row = decode(raw)
    if (not pattern(expected, SHA) or digest(raw) != expected
            or set(row) != PROVENANCE
            or not all(pattern(v, SHA) for v in row.values())
            or row['candidate_sha256'] != candidate):
        raise ValueError('invalid provenance claim')


def _classify(row: dict) -> str:
    """Distinguish prewrite refusal from worker terminal claims."""
    status, phase = row['status'], row['phase']
    if (status == 'error' and phase == 'prewrite-refused'
            and row['worker'] is None and row['outcome'] == 'not-started'
            and row['cleanup'] == 'unknown'):
        return 'prewrite-refused-held'
    if (status in ('queued', 'starting', 'running') and phase == 'active'
            and row['outcome'] == 'unknown' and row['cleanup'] == 'unknown'
            and (_worker(row['worker']) or (row['worker'] is None
                 and status in ('queued', 'starting')))):
        return 'active-or-unknown-held'
    if (status in ('done', 'error', 'cancelled', 'deferred')
            and phase == 'terminal' and _worker(row['worker'])
            and row['outcome'] in ('pass', 'fail', 'unknown')
            and row['cleanup'] in ('reported-complete', 'unknown')):
        if row['outcome'] == 'pass' and status != 'done':
            raise ValueError('contradictory result')
        if row['outcome'] == 'pass' and row['cleanup'] == 'reported-complete':
            return 'terminal-claims-held'
        return 'terminal-adverse-or-unknown-held'
    raise ValueError('invalid lifecycle claim')


def _job(raw: bytes, pin: str, entry: dict, context: dict) -> str:
    """Validate a bounded exact job and its relationship to the receipt."""
    if (type(raw) is not bytes or len(raw) > MAX_JOB
            or not pattern(pin, SHA) or digest(raw) != pin):
        raise ValueError('job digest or size mismatch')
    row = decode(raw)
    if (set(row) != FIELDS or row['schema'] != SCHEMA
            or row['kind'] != 'qualification'
            or row['node'] != entry['node'] or row['job'] != entry['job']
            or any(row[key] != value for key, value in context.items())
            or not all(type(row[k]) is str for k in
                       ('status', 'phase', 'outcome', 'cleanup'))):
        raise ValueError('foreign job')
    state = _classify(row)
    if entry['phase'] == 'terminal' and state == 'active-or-unknown-held':
        raise ValueError('receipt contradicts active job')
    if entry['phase'] != 'terminal' and state != 'active-or-unknown-held':
        raise ValueError('receipt contradicts terminal job')
    return state


def _result(state: str) -> dict:
    """Return redacted held diagnostics; no execution or cleanup authority."""
    result = report(state)
    result.update(schema=SCHEMA, job_authenticated=False,
                  provenance_authenticated=False, worker_verified=False,
                  cleanup_verified=False, resource_release_allowed=False)
    return result


def _compare_jobs(entries: list, job_pins: dict, initial: dict,
                  final: dict, context: dict) -> str:
    """Compare two exact per-node observations with independent digest pins."""
    nodes = {entry['node'] for entry in entries}
    if any(type(mapping) is not dict or set(mapping) != nodes
           for mapping in (job_pins, initial, final)):
        return 'jobs-incomplete-held'
    states = []
    for entry in entries:
        node = entry['node']
        try:
            state = _job(initial[node], job_pins[node], entry, context)
        except ValueError:
            return 'job-invalid-held'
        if type(final[node]) is not bytes or initial[node] != final[node]:
            return 'job-changed-held'
        states.append(state)
    for state in ('prewrite-refused-held', 'active-or-unknown-held',
                  'terminal-adverse-or-unknown-held'):
        if state in states:
            return state
    return 'job-terminal-claims-held'


def review(receipt_args: dict, provenance_raw: bytes, provenance_sha256: str,
           job_pins: dict, initial: dict, final: dict) -> dict:
    """Reconcile synthetic observations; never authorize a native operation."""
    try:
        state = receipt.review(**receipt_args)['state']
    except (TypeError, KeyError):
        return _result('receipt-invalid-held')
    if state != 'terminal-claims-held':
        return _result(state)
    pins = receipt_args['pins']
    try:
        _provenance(provenance_raw, provenance_sha256,
                    pins['candidate_sha256'])
    except ValueError:
        return _result('provenance-invalid-held')
    context = dict(scope_sha256=receipt_args['scope_sha256'],
                   generation=receipt_args['generation'],
                   candidate_sha256=pins['candidate_sha256'],
                   provenance_sha256=provenance_sha256)
    entries = decode(receipt_args['retained'])['jobs']
    return _result(_compare_jobs(entries, job_pins, initial, final, context))
