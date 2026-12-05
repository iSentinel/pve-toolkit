"""Record and reconcile local gate phase claims; grant no execution authority."""
from __future__ import annotations

import os
import stat

import qa_challenge_ledger as ledger
import qa_ready_provenance as ready
from qa_disposable_contract import SHA, TOKEN, canonical, decode, digest, pattern

SCHEMA = 'pve-toolkit/qa-local-gate-phase/1'
PHASES = ('intent', 'write-returned', 'terminal-match')


def _records(name: str, receipt: bytes) -> list[tuple[str, bytes]]:
    """Bind fixed phase names and chained records to a canonical reservation."""
    row = decode(receipt)
    issue = row['issuance']
    if (set(row) != {'schema', 'issuance', 'ready_sha256'}
            or row['schema'] != ready.RECEIPT
            or not pattern(row['ready_sha256'], SHA)
            or type(issue) is not dict
            or set(issue) != ledger.EXTERNAL | {'schema', 'issue_sha256', 'boot_id'}
            or issue['schema'] != ledger.RECEIPT
            or not pattern(issue['boot_id'], TOKEN)
            or not all(pattern(issue[k], SHA) for k in ledger.EXTERNAL | {'issue_sha256'})
            or name != issue['challenge'] + '.json'):
        raise ValueError('invalid receipt')
    pin = digest(receipt)
    previous = pin
    records = []
    for phase in PHASES:
        payload = canonical(dict(schema=SCHEMA, phase=phase,
                                 reservation_sha256=pin, previous_sha256=previous))
        records.append((name[:-5] + '.' + phase + '.json', payload))
        previous = digest(payload)
    return records


def _scope(directory: int) -> None:
    """Require a private directory owned by the current effective user."""
    info = os.fstat(directory)
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != 0o700):
        raise ValueError('invalid store')


def _present(directory: int, name: str, payload: bytes) -> bool:
    """Distinguish missing leaf from a conflicting or unreadable record."""
    try:
        os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return False
    if not ledger._readback(directory, name, payload):
        raise ValueError('conflicting phase')
    return True


def _prefix(directory: int, records: list[tuple[str, bytes]]) -> int:
    """Refuse a later record following any absent predecessor."""
    seen = [_present(directory, name, payload) for name, payload in records]
    count = sum(seen)
    if seen != [True] * count + [False] * (len(records) - count):
        raise ValueError('phase gap')
    return count



def _cleanup_leaf(name: str) -> str:
    """Return the single immutable cleanup slot for a validated reservation."""
    return name[:-5] + '.cleanup.json'


def _cleanup_payload(receipt: bytes, records: list, count: int,
                     reaped: bool) -> bytes:
    """Bind a narrow direct-child claim to the exact observed phase prefix."""
    if type(reaped) is not bool:
        raise ValueError('invalid reap claim')
    previous = digest(records[count - 1][1]) if count else digest(receipt)
    return canonical(dict(schema=SCHEMA, phase='cleanup',
                          reservation_sha256=digest(receipt),
                          previous_sha256=previous, phase_count=count,
                          direct_child_reaped=reaped))


def _cleanup_state(directory: int, name: str, receipt: bytes,
                   records: list, count: int) -> str:
    """Accept only the two exact narrow claims, never resource release."""
    leaf = _cleanup_leaf(name)
    try:
        os.stat(leaf, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return 'not-recorded-held'
    for reaped in (True, False):
        if ledger._readback(directory, leaf,
                            _cleanup_payload(receipt, records, count, reaped)):
            return 'direct-reap-claim-held' if reaped else 'reap-uncertain-held'
    raise ValueError('conflicting cleanup record')


def record_cleanup(directory: int, name: str, receipt: bytes,
                   reaped: bool) -> None:
    """Create one cleanup claim for the existing exact prefix, without retry."""
    _scope(directory)
    records = _records(name, receipt)
    if not ledger._readback(directory, name, receipt):
        raise ValueError('reservation drift')
    count = _prefix(directory, records)
    if _cleanup_state(directory, name, receipt, records, count) != 'not-recorded-held':
        raise ValueError('cleanup replay')
    payload = _cleanup_payload(receipt, records, count, reaped)
    leaf = _cleanup_leaf(name)
    if ledger._reserve(directory, leaf, payload) != 'consumed-readback-held':
        raise ValueError('uncertain cleanup write')
    if (_prefix(directory, records) != count
            or not ledger._readback(directory, name, receipt)
            or not ledger._readback(directory, leaf, payload)):
        raise ValueError('cleanup readback drift')

def record(directory: int, name: str, receipt: bytes, phase: str) -> None:
    """Create exactly the next phase; existing or uncertain writes are adverse."""
    _scope(directory)
    records = _records(name, receipt)
    index = PHASES.index(phase)
    if not ledger._readback(directory, name, receipt):
        raise ValueError('reservation drift')
    if _prefix(directory, records) != index:
        raise ValueError('phase order or replay')
    if _cleanup_state(directory, name, receipt, records, index) != 'not-recorded-held':
        raise ValueError('cleanup already recorded')
    leaf, payload = records[index]
    if ledger._reserve(directory, leaf, payload) != 'consumed-readback-held':
        raise ValueError('uncertain phase write')
    if (_prefix(directory, records) != index + 1
            or not ledger._readback(directory, name, receipt)):
        raise ValueError('phase readback drift')


def reconcile(directory: int, name: str, receipt: bytes) -> dict:
    """Read phase claims only; missing evidence never proves non-delivery."""
    state, cleanup = 'unknown-held', 'unknown-held'
    try:
        _scope(directory)
        records = _records(name, receipt)
        if ledger._readback(directory, name, receipt):
            count = _prefix(directory, records)
            observed = _cleanup_state(directory, name, receipt, records, count)
            if (_prefix(directory, records) == count
                    and _cleanup_state(directory, name, receipt, records, count) == observed
                    and ledger._readback(directory, name, receipt)):
                state = ('reservation-only-held', 'intent-only-held',
                         'write-returned-held', 'terminal-claim-held')[count]
                cleanup = observed
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        pass
    return dict(schema=SCHEMA, state=state, cleanup_state=cleanup,
                descendant_cleanup_verified=False, execution_allowed=False,
                replay_allowed=False, completion_verified=False,
                durability_verified=False, cleanup_allowed=False,
                publication_allowed=False, release_allowed=False)
