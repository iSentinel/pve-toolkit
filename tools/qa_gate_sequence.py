"""Review local fixed-child gate sequencing; no native execution authority."""
from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Callable

import qa_challenge_ledger as ledger
import qa_child_ready as child
import qa_gate_phase as phase
import qa_ready_provenance as ready
from qa_disposable_contract import canonical, decode, digest

SCHEMA = 'pve-toolkit/qa-local-gate-sequence/1'


def _receipt(issue: bytes, args: dict, now_ns: int) -> tuple[str, bytes]:
    """Reconstruct the exact reserved record, also checking current expiry."""
    manifest = decode(args['provenance_raw'])
    external = {k: manifest[k] for k in ledger.EXTERNAL - {'manifest_sha256'}}
    external['manifest_sha256'] = digest(args['provenance_raw'])
    name, base = ledger._receipt(issue, args['issue_sha256'], external,
                                 manifest['identity']['boot_id'], now_ns)
    return name, canonical(dict(schema=ready.RECEIPT, issuance=decode(base),
                                ready_sha256=digest(args['raw'])))


def _fresh(proc: subprocess.Popen, deadline: float, first: tuple,
           directory: int, issue: bytes, args: dict) -> None:
    """Require unchanged child and record before the single gate attempt."""
    if child._sample(proc, deadline) != first or proc.poll() is not None:
        raise ValueError('child drift')
    name, payload = _receipt(issue, args, time.monotonic_ns())
    if not ledger._readback(directory, name, payload):
        raise ValueError('reservation drift')
    child._remaining(deadline)
    _receipt(issue, args, time.monotonic_ns())


def _ack(proc: subprocess.Popen, deadline: float) -> None:
    """Require exact terminal byte, successful exit and EOF within budget."""
    child._byte(proc, b'D', deadline)
    if proc.wait(timeout=child._remaining(deadline)) != 0:
        raise ValueError('child exit')
    child._eof(proc, deadline)


def _phase_writer(directory: int, issue: bytes, args: dict) -> Callable[[str], None]:
    """Bind local phase recording to the same reservation, even after expiry."""
    name, payload = _receipt(issue, args, decode(issue)['issued_ns'])

    def write(label: str) -> None:
        """Create the next fixed phase before proceeding."""
        phase.record(directory, name, payload, label)

    return write


def _deliver(proc: subprocess.Popen, deadline: float, result: dict,
             journal: Callable[[str], None]) -> None:
    """Attempt delivery once and record separate terminal acknowledgement."""
    result['delivery'] = 'unknown'
    result['state'] = 'delivery-uncertain-held'
    if os.write(proc.stdin.fileno(), b'G') != 1:
        raise OSError('short gate')
    result['delivery'] = 'write-returned'
    result['state'] = 'acknowledgement-uncertain-held'
    journal('write-returned')
    proc.stdin.close()
    _ack(proc, deadline)
    result['acknowledgement'] = 'terminal-match'
    journal('terminal-match')
    result['state'] = 'local-sequence-match-held'



def _finish(proc: subprocess.Popen, directory: int, issue: bytes,
            args: dict, result: dict) -> None:
    """Reap this child and persist a narrow claim only for our own reservation."""
    result['direct_child_reaped'] = child._reap(proc)
    if not result['direct_child_reaped']:
        result['state'] = 'cleanup-uncertain-held'
    if result['reservation'] != 'consumed-readback-held':
        return
    result['cleanup_record'] = 'unknown-held'
    try:
        name, payload = _receipt(issue, args, decode(issue)['issued_ns'])
        phase.record_cleanup(directory, name, payload, result['direct_child_reaped'])
        result['cleanup_record'] = 'recorded-held'
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        pass

def _sequence(proc: subprocess.Popen, deadline: float, directory: int,
              issue: bytes, args: dict, first: tuple) -> dict:
    """Exercise a single already-ready fixed local child; never retry a gate."""
    result = dict(schema=SCHEMA, state='before-reservation-held',
                  reservation='not-attempted', delivery='not-attempted',
                  acknowledgement='not-observed', direct_child_reaped=False,
                  cleanup_record='not-attempted',
                  execution_allowed=False, release_allowed=False,
                  replay_allowed=False, publication_allowed=False,
                  native_verified=False)
    try:
        second = child._sample(proc, deadline)
        child._remaining(deadline)
        result['reservation'] = 'unknown'
        claim = ready.review_and_consume_local(
            directory, issue, now_ns=time.monotonic_ns(),
            **dict(args, first=first, second=second))
        result['reservation'] = claim['state']
        if claim['state'] != 'consumed-readback-held':
            result['state'] = 'reservation-held'
            return result
        result['state'] = 'reserved-no-gate-held'
        _fresh(proc, deadline, first, directory, issue, args)
        journal = _phase_writer(directory, issue, args)
        journal('intent')
        _fresh(proc, deadline, first, directory, issue, args)
        _deliver(proc, deadline, result, journal)
    except (OSError, ValueError, TypeError, KeyError, OverflowError,
            subprocess.TimeoutExpired):
        pass
    finally:
        _finish(proc, directory, issue, args, result)
    return result
