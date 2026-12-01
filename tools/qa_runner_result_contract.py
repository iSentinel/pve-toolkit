"""Reconcile bounded QA runner result claims; never execute a runner."""
from typing import Any

import qa_job_evidence_contract as jobs
from qa_disposable_contract import SHA, TOKEN, decode, digest, pattern, report

SCHEMA = 'pve-toolkit/qa-runner-result/1'
MAX_RECORD = 4096
MAX_STREAM = 4 * 1024 * 1024
INVOCATION = {'schema', 'invocation', 'job_sha256', 'candidate_sha256',
              'provenance_sha256', 'worker', 'runner'}
OUTPUT = {'stdout_sha256', 'stderr_sha256', 'stdout_bytes', 'stderr_bytes'}
RESULT = {'schema', 'invocation_sha256', 'exit_code', 'complete',
          'live_pass'} | OUTPUT
EXIT = {'invocation_sha256', 'runner', 'exit_code', 'capture_complete'} | OUTPUT


def _pinned(raw: bytes, pin: str) -> dict:
    """Require a small canonical record with an independent digest pin."""
    if (type(raw) is not bytes or len(raw) > MAX_RECORD
            or not pattern(pin, SHA) or digest(raw) != pin):
        raise ValueError('invalid record pin')
    return decode(raw)


def _invocation(raw: bytes, pin: str, job_raw: bytes) -> dict:
    """Bind one runner incarnation to the exact retained job and candidate."""
    row, job = _pinned(raw, pin), decode(job_raw)
    if (set(row) != INVOCATION or row['schema'] != SCHEMA
            or not pattern(row['invocation'], TOKEN)
            or row['job_sha256'] != digest(job_raw)
            or any(row[k] != job[k] for k in
                   ('candidate_sha256', 'provenance_sha256', 'worker'))
            or not jobs._worker(row['worker']) or not jobs._worker(row['runner'])):
        raise ValueError('foreign invocation')
    worker, runner = row['worker'], row['runner']
    if (worker['boot_id'] != runner['boot_id']
            or worker['pid'] == runner['pid']
            or runner['start_ticks'] < worker['start_ticks']):
        raise ValueError('invalid runner incarnation')
    return row


def _output(stdout: bytes, stderr: bytes) -> dict:
    """Bind bounded supplied output bytes without returning raw content."""
    if any(type(raw) is not bytes or len(raw) > MAX_STREAM
           for raw in (stdout, stderr)):
        raise ValueError('invalid output size')
    return dict(stdout_sha256=digest(stdout), stderr_sha256=digest(stderr),
                stdout_bytes=len(stdout), stderr_bytes=len(stderr))


def _matches_output(row: dict, output: dict) -> bool:
    """Require exact types as well as stream digests and lengths."""
    return all(type(row[key]) is type(value) and row[key] == value
               for key, value in output.items())


def _exit_code(value: Any) -> bool:
    """Accept explicit process return codes, not bool or string coercion."""
    return type(value) is int and -64 <= value <= 255


def _result_record(raw: bytes, pin: str, invocation: str, output: dict) -> dict:
    """Validate a pinned, summary-only runner report."""
    row = _pinned(raw, pin)
    if (set(row) != RESULT or row['schema'] != SCHEMA
            or row['invocation_sha256'] != invocation
            or not _exit_code(row['exit_code'])
            or type(row['complete']) is not bool
            or type(row['live_pass']) is not bool
            or not _matches_output(row, output)):
        raise ValueError('invalid report')
    return row


def _exit(raw: bytes, invocation_pin: str, runner: dict, output: dict) -> dict:
    """Validate supplied exit observation, with no process authentication."""
    if type(raw) is not bytes or len(raw) > MAX_RECORD:
        raise ValueError('invalid exit observation size')
    row = decode(raw)
    if (set(row) != EXIT or row['invocation_sha256'] != invocation_pin
            or not jobs._worker(row['runner']) or row['runner'] != runner
            or not _exit_code(row['exit_code'])
            or type(row['capture_complete']) is not bool
            or not _matches_output(row, output)):
        raise ValueError('invalid exit observation')
    return row


def _held(state: str) -> dict:
    """Return a redacted result without runner or release authority."""
    result = report(state)
    result.update(schema=SCHEMA, runner_authenticated=False,
                  report_authenticated=False, containment_verified=False,
                  live_pass_verified=False, resource_release_allowed=False)
    return result


def _review_result(evidence: dict, invocation: dict, pin: str) -> str:
    """Reconcile result and exit claims and reject drift or incomplete output."""
    output = _output(evidence['stdout'], evidence['stderr'])
    row = _result_record(evidence['report'], evidence['report_sha256'], pin, output)
    if (type(evidence['final_report']) is not bytes
            or evidence['report'] != evidence['final_report']):
        return 'report-changed-held'
    before = _exit(evidence['initial_exit'], pin, invocation['runner'], output)
    after = _exit(evidence['final_exit'], pin, invocation['runner'], output)
    if before != after:
        return 'exit-changed-held'
    if not before['capture_complete']:
        return 'capture-incomplete-held'
    if row['exit_code'] != before['exit_code']:
        return 'exit-conflict-held'
    if row['exit_code'] != 0 or not row['complete'] or not row['live_pass']:
        return 'runner-adverse-held'
    return 'runner-claims-match-held'


def review(job_args: dict, node: str, invocation_raw: bytes,
           invocation_sha256: str, evidence: dict) -> dict:
    """Compare exact synthetic observations; do not accept native live PASS."""
    try:
        state = jobs.review(**job_args)['state']
        if state != 'job-terminal-claims-held':
            return _held(state)
        invocation = _invocation(invocation_raw, invocation_sha256,
                                 job_args['initial'][node])
    except (TypeError, KeyError, ValueError):
        return _held('invocation-invalid-held')
    try:
        state = _review_result(evidence, invocation, invocation_sha256)
    except (TypeError, KeyError, ValueError):
        return _held('runner-evidence-invalid-held')
    return _held(state)
