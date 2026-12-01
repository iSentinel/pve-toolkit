"""Review bounded support lifecycle claims in memory; grant no authority."""
from __future__ import annotations

import json
import re
from typing import Any

SCHEMA = 'pve-toolkit/support-job/1'
MAX_RECORD = 4096
PIN_FIELDS = {'job', 'generation', 'node', 'caller'}
META_FIELDS = {'dev', 'ino', 'directory_dev', 'directory_ino', 'uid', 'gid',
               'mode', 'nlink', 'mtime_ns', 'ctime_ns'}
RECORD_FIELDS = PIN_FIELDS | {'schema', 'state', 'revision', 'worker',
                              'archive_sha256'}
WORKER_FIELDS = {'pid', 'boot_id', 'start_ticks'}


def _pattern(value: Any, pattern: str) -> bool:
    """Accept only bounded canonical identifiers."""
    return (type(value) is str and len(value) <= 256
            and re.fullmatch(pattern, value) is not None)


def _uint(value: Any, minimum: int = 0) -> bool:
    """Exclude booleans and out-of-range integer claims."""
    return type(value) is int and minimum <= value < 2**64


def _pins(value: Any) -> bool:
    """Check exact externally supplied job and caller scope."""
    return (type(value) is dict and set(value) == PIN_FIELDS
            and _pattern(value['job'], r'[0-9a-f]{32}')
            and _pattern(value['generation'], r'[0-9a-f]{32}')
            and _pattern(value['node'], r'[A-Za-z0-9][A-Za-z0-9.-]{0,62}')
            and _pattern(value['caller'],
                         r'[A-Za-z0-9_.-]+@[A-Za-z0-9_.-]+'
                         r'(?:![A-Za-z0-9_.-]+)?'))


def _worker(value: Any) -> bool:
    """Validate a claimed process incarnation, not a live process."""
    return (type(value) is dict and set(value) == WORKER_FIELDS
            and _uint(value['pid'], 2) and _uint(value['start_ticks'], 1)
            and _pattern(value['boot_id'], r'[0-9a-f]{8}-[0-9a-f]{4}-'
                         r'[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'))


def _unique(pairs: list[tuple[str, Any]]) -> dict:
    """Reject duplicate fields at any JSON depth."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate field')
        result[key] = value
    return result


def _decode(raw: Any) -> dict:
    """Decode bounded canonical ASCII JSON without duplicate keys."""
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_RECORD:
        raise ValueError('invalid record size')
    try:
        value = json.loads(raw.decode('ascii'), object_pairs_hook=_unique)
        encoded = json.dumps(value, sort_keys=True, separators=(',', ':'),
                             ensure_ascii=True,
                             allow_nan=False).encode('ascii')
    except (UnicodeError, RecursionError) as exc:
        raise ValueError('invalid record encoding') from exc
    if type(value) is not dict or raw != encoded:
        raise ValueError('noncanonical record')
    return value


def _metadata(value: Any) -> bool:
    """Validate a supplied private regular file identity."""
    return (type(value) is dict and set(value) == META_FIELDS
            and all(_uint(v) for v in value.values())
            and value['ino'] > 0 and value['directory_ino'] > 0
            and value['uid'] == value['gid'] == 0
            and value['mode'] == 0o100600 and value['nlink'] == 1)


def _snapshot(value: Any) -> dict:
    """Decode an exact supplied file observation."""
    if (type(value) is not dict or set(value) != {'data', 'metadata'}
            or not _metadata(value['metadata'])):
        raise ValueError('invalid snapshot')
    return _decode(value['data'])


def _record(value: Any, pins: dict) -> dict:
    """Validate state-dependent job fields and pinned scope."""
    row = _snapshot(value)
    if (set(row) != RECORD_FIELDS or row['schema'] != SCHEMA
            or any(row[k] != pins[k] for k in PIN_FIELDS)
            or not _uint(row['revision'])):
        raise ValueError('invalid job scope')
    state, revision = row['state'], row['revision']
    if state == 'queued':
        valid = revision == 0 and row['worker'] is None
    elif state in ('running', 'completed', 'failed', 'unknown'):
        valid = revision > 0 and _worker(row['worker'])
    else:
        valid = False
    sha = row['archive_sha256']
    valid = valid and (_pattern(sha, r'[0-9a-f]{64}') if state == 'completed'
                       else sha is None)
    if not valid:
        raise ValueError('invalid job state')
    return row


def _directory(value: dict) -> tuple[int, int]:
    """Return the directory identity claimed by a file observation."""
    meta = value['metadata']
    return meta['directory_dev'], meta['directory_ino']


def _absence(value: Any) -> bool:
    """Require explicit absence evidence, not missing observations."""
    return (type(value) is dict
            and set(value) == {'absent', 'directory_dev', 'directory_ino'}
            and value['absent'] is True and _uint(value['directory_dev'])
            and _uint(value['directory_ino'], 1))


def _absence_dir(value: dict) -> tuple[int, int]:
    """Return the claimed directory for an absent file."""
    return value['directory_dev'], value['directory_ino']


def _report(state: str) -> dict:
    """No model result grants execution, cleanup, publication or replay."""
    return {'schema': SCHEMA, 'state': state, 'authority_verified': False,
            'freshness_verified': False, 'collection_allowed': False,
            'publication_allowed': False, 'replay_allowed': False,
            'cleanup_allowed': False, 'cancellation_confirmed': False}


def review_reservation(pins: dict, initial: Any, published: Any,
                       readback: Any) -> dict:
    """Compare create-only publication claims with exact readback."""
    if not _pins(pins):
        raise ValueError('invalid pinned identity')
    if not _absence(initial):
        state = 'conflict-held' if initial is not None else 'unknown-held'
        return _report(state)
    try:
        row = _record(published, pins)
        _record(readback, pins)
    except ValueError:
        return _report('invalid-held')
    if row['state'] != 'queued':
        return _report('invalid-held')
    if published != readback or _directory(published) != _absence_dir(initial):
        return _report('changed-held')
    return _report('reservation-match-held')


def _cancel(value: Any, pins: dict, directory: tuple[int, int]) -> str:
    """Recognize exact cancel intent or explicit same-directory absence."""
    if _absence(value):
        return 'absent' if _absence_dir(value) == directory else 'unknown'
    try:
        row = _snapshot(value)
    except ValueError:
        return 'unknown'
    expected = {**pins, 'schema': SCHEMA, 'intent': 'cancel'}
    if row != expected or _directory(value) != directory:
        return 'unknown'
    return 'present'


def _transition(before: dict, after: dict, worker: Any) -> bool:
    """Allow only a single claim, progress or terminal model transition."""
    if not _worker(worker) or after['worker'] != worker:
        return False
    if after['revision'] != before['revision'] + 1:
        return False
    if before['state'] == 'queued':
        return after['state'] == 'running'
    return (before['state'] == 'running' and before['worker'] == worker
            and after['state'] in ('running', 'completed', 'failed',
                                   'unknown'))


def review_transition(pins: dict, worker: dict, retained: Any, current: Any,
                      candidate: Any, readback: Any, cancel_before: Any,
                      cancel_after: Any) -> dict:
    """Review a retained claim transition and two cancel observations."""
    if not _pins(pins) or not _worker(worker):
        raise ValueError('invalid pinned identity')
    try:
        before = _record(retained, pins)
        _record(current, pins)
        after = _record(candidate, pins)
        _record(readback, pins)
    except ValueError:
        return _report('invalid-held')
    directory = _directory(retained)
    if (retained != current or candidate != readback
            or _directory(candidate) != directory):
        return _report('changed-held')
    if not _transition(before, after, worker):
        return _report('invalid-transition-held')
    first = _cancel(cancel_before, pins, directory)
    last = _cancel(cancel_after, pins, directory)
    if 'unknown' in (first, last) or cancel_before != cancel_after:
        return _report('cancellation-unknown-held')
    if first == 'present':
        return _report('cancellation-intent-held')
    return _report('transition-match-held')


def review_cancellation(pins: dict, retained: Any, current: Any,
                        initial: Any, published: Any, readback: Any,
                        final_job: Any) -> dict:
    """Review a create-only cancellation marker against a retained job."""
    if not _pins(pins):
        raise ValueError('invalid pinned identity')
    try:
        job = _record(retained, pins)
        _record(current, pins)
    except ValueError:
        return _report('invalid-held')
    if retained != current:
        return _report('changed-held')
    if job['state'] not in ('queued', 'running'):
        return _report('terminal-held')
    directory = _directory(retained)
    if _cancel(initial, pins, directory) != 'absent':
        return _report('cancellation-conflict-held')
    if (_cancel(published, pins, directory) != 'present'
            or _cancel(readback, pins, directory) != 'present'):
        return _report('cancellation-unknown-held')
    if published != readback:
        return _report('cancellation-unknown-held')
    try:
        _record(final_job, pins)
    except ValueError:
        return _report('cancellation-unknown-held')
    if retained != final_job:
        return _report('cancellation-unknown-held')
    return _report('cancellation-intent-held')


def review_poll(pins: dict, initial: Any, final: Any,
                cancel_before: Any, cancel_after: Any) -> dict:
    """Return only a held projected state, never raw job or caller data."""
    if not _pins(pins):
        raise ValueError('invalid pinned identity')
    try:
        row = _record(initial, pins)
        _record(final, pins)
    except ValueError:
        return _report('invalid-held')
    if initial != final:
        return _report('changed-held')
    directory = _directory(initial)
    first = _cancel(cancel_before, pins, directory)
    last = _cancel(cancel_after, pins, directory)
    if 'unknown' in (first, last) or cancel_before != cancel_after:
        return _report('cancellation-unknown-held')
    if first == 'present':
        return _report('cancellation-intent-held')
    result = _report('observation-match-held')
    result['reported_state'] = row['state']
    return result


def completed_digest(pins: dict, worker: dict, snapshot: Any) -> str:
    """Return a validated completion digest for internal evidence composition."""
    if not _pins(pins) or not _worker(worker):
        raise ValueError('invalid pinned identity')
    row = _record(snapshot, pins)
    if (row['state'] != 'completed' or row['revision'] < 2
            or row['worker'] != worker):
        raise ValueError('not a pinned completion')
    return row['archive_sha256']
