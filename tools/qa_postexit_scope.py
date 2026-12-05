"""Corroborate a local synthetic scope after cleanup without granting release."""
from __future__ import annotations

import os
import stat
import time

import qa_gate_phase as phase
import qa_native_acquisition as acquisition
from qa_disposable_contract import MAX_RECORD, SHA, canonical, digest, pattern

SCHEMA = 'pve-toolkit/qa-synthetic-postexit-scope/1'
BUDGET = 5.0


def binding_pin(receipt: bytes, scope_identity: str) -> str:
    """Bind caller-pinned local scope identity to one exact reservation."""
    if (type(receipt) is not bytes or not 0 < len(receipt) <= MAX_RECORD
            or not pattern(scope_identity, SHA)):
        raise ValueError('scope or receipt pin')
    return digest(canonical(dict(schema=SCHEMA, reservation_sha256=digest(receipt),
                                 scope_identity_sha256=scope_identity)))


def _held(state: str) -> dict:
    """Expose fixed diagnostics, never descendant or resource authority."""
    return dict(schema=SCHEMA, state=state, native_verified=False,
                scope_authenticated=False, descendant_cleanup_verified=False,
                durability_verified=False, containment_verified=False,
                cleanup_allowed=False, execution_allowed=False,
                replay_allowed=False, release_allowed=False,
                publication_allowed=False)


def _remaining(deadline: float) -> None:
    """Refuse late observations; filesystem reads remain cooperative."""
    if time.monotonic() >= deadline:
        raise TimeoutError('observation deadline')


def _scope(parent: int, name: str, fd: int, pin: str) -> tuple:
    """Require the original held directory and the current named entry."""
    info = os.fstat(fd)
    identity = acquisition._identity(info)
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
            or acquisition.scope_pin(info) != pin
            or acquisition._identity(acquisition._named(parent, name)) != identity):
        raise ValueError('scope identity drift')
    return identity


def _sample(parent: int, name: str, fd: int, pin: str,
            deadline: float) -> tuple:
    """Require a stable synthetic leaf with exact empty controller bytes."""
    _remaining(deadline)
    identity = _scope(parent, name, fd, pin)
    inventory = acquisition._sample(fd)
    if _scope(parent, name, fd, pin) != identity:
        raise ValueError('scope changed')
    _remaining(deadline)
    return identity, inventory


def review(directory: int, reservation: str, receipt: bytes, *, parent: int,
           name: str, scope_fd: int, scope_pin: str, expected_binding: str) -> dict:
    """Compose narrow direct-reap claims with two synthetic scope observations."""
    deadline = time.monotonic() + BUDGET
    try:
        if (not pattern(name, r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,62}')
                or not pattern(expected_binding, SHA)
                or binding_pin(receipt, scope_pin) != expected_binding):
            return _held('binding-mismatch-held')
        initial = phase.reconcile(directory, reservation, receipt)
        if initial['cleanup_state'] != 'direct-reap-claim-held':
            return _held('cleanup-not-corroborated-held')
        parent_id = acquisition._identity(os.fstat(parent))
        first = _sample(parent, name, scope_fd, scope_pin, deadline)
        second = _sample(parent, name, scope_fd, scope_pin, deadline)
        if (first != second or acquisition._identity(os.fstat(parent)) != parent_id
                or phase.reconcile(directory, reservation, receipt) != initial
                or _scope(parent, name, scope_fd, scope_pin) != first[0]):
            return _held('invalid-or-changed-held')
        _remaining(deadline)
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return _held('invalid-or-changed-held')
    return _held('synthetic-empty-claims-match-held')
