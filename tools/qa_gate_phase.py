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


def record(directory: int, name: str, receipt: bytes, phase: str) -> None:
    """Create exactly the next phase; existing or uncertain writes are adverse."""
    _scope(directory)
    records = _records(name, receipt)
    index = PHASES.index(phase)
    if not ledger._readback(directory, name, receipt):
        raise ValueError('reservation drift')
    if _prefix(directory, records) != index:
        raise ValueError('phase order or replay')
    leaf, payload = records[index]
    if ledger._reserve(directory, leaf, payload) != 'consumed-readback-held':
        raise ValueError('uncertain phase write')
    if (_prefix(directory, records) != index + 1
            or not ledger._readback(directory, name, receipt)):
        raise ValueError('phase readback drift')


def reconcile(directory: int, name: str, receipt: bytes) -> dict:
    """Read phase claims only; missing evidence never proves non-delivery."""
    state = 'unknown-held'
    try:
        _scope(directory)
        records = _records(name, receipt)
        if ledger._readback(directory, name, receipt):
            count = _prefix(directory, records)
            if (_prefix(directory, records) == count
                    and ledger._readback(directory, name, receipt)):
                state = ('reservation-only-held', 'intent-only-held',
                         'write-returned-held', 'terminal-claim-held')[count]
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        pass
    return dict(schema=SCHEMA, state=state, execution_allowed=False,
                replay_allowed=False, completion_verified=False,
                durability_verified=False, cleanup_allowed=False,
                publication_allowed=False, release_allowed=False)
