"""Review candidate-bound signed provenance claims; never admit native QA."""
from __future__ import annotations

import re
from typing import Any

import qa_native_preflight as preflight
from qa_disposable_contract import SHA, canonical, decode, digest, pattern
from tools.vnvme_lab_attestation import ROLES, verify_signature

SCHEMA = 'pve-toolkit/qa-native-provenance/1'
MAX_FILES = 128
MAX_BYTES = 128 * 1024 * 1024
PATH = re.compile(r'[a-zA-Z0-9_-][a-zA-Z0-9_.-]*(/[a-zA-Z0-9_-][a-zA-Z0-9_.-]*)*')
EXTERNAL = {'plan_sha256', 'manifest_sha256', 'policy_sha256', 'challenge'}


def _held(state: str) -> dict:
    """Return fixed diagnostics, not native trust or execution authority."""
    return dict(schema=SCHEMA, state=state, provenance_verified=False,
                trust_provisioning_verified=False, independence_verified=False,
                dependency_closure_verified=False, challenge_reuse_checked=False,
                identity_verified=False, execution_allowed=False,
                cleanup_allowed=False, release_allowed=False)


def _pins(external: dict, key_pins: dict) -> bool:
    """Require separate exact external record and distinct role-key pins."""
    return (type(external) is dict and set(external) == EXTERNAL
            and all(pattern(v, SHA) for v in external.values())
            and type(key_pins) is dict and set(key_pins) == set(ROLES)
            and all(pattern(v, SHA) for v in key_pins.values())
            and len(set(key_pins.values())) == len(ROLES))


def _entry(row: Any) -> bool:
    """Require a canonical relative locator and typed bounded byte claim."""
    return (type(row) is dict and set(row) == {'path', 'role', 'bytes', 'sha256'}
            and type(row['path']) is str and len(row['path']) <= 256
            and bool(PATH.fullmatch(row['path']))
            and type(row['role']) is str
            and row['role'] in ('runner', 'interpreter', 'dependency')
            and type(row['bytes']) is int and 0 < row['bytes'] <= MAX_BYTES
            and pattern(row['sha256'], SHA))


def _inventory(rows: Any, artifacts: dict, runner: str, interpreter: str) -> bool:
    """Match exact supplied bytes, without asserting runtime closure."""
    if (type(rows) is not list or not 2 <= len(rows) <= MAX_FILES
            or not all(_entry(row) for row in rows)
            or type(artifacts) is not dict or len(artifacts) != len(rows)):
        return False
    paths = [row['path'] for row in rows]
    if (paths != sorted(set(paths)) or set(paths) != set(artifacts)
            or any('/'.join(p.split('/')[:i]) in artifacts
                   for p in paths for i in range(1, len(p.split('/'))))
            or sum(row['bytes'] for row in rows) > MAX_BYTES):
        return False
    for role, pin in (('runner', runner), ('interpreter', interpreter)):
        if [r['sha256'] for r in rows if r['role'] == role] != [pin]:
            return False
    return all(type(artifacts[r['path']]) is bytes
               and len(artifacts[r['path']]) == r['bytes']
               and digest(artifacts[r['path']]) == r['sha256'] for r in rows)


def signed_message(raw: bytes, role: str) -> bytes:
    """Bind signatures to this protocol, role and exact canonical record."""
    if role not in ROLES:
        raise ValueError('invalid role')
    return canonical(dict(schema=SCHEMA, role=role, record_sha256=digest(raw)))


def _signatures(raw: bytes, keys: dict, signatures: dict, pins: dict) -> bool:
    """Verify both distinct pinned keys with existing Ed25519 verifier."""
    return (type(keys) is dict and type(signatures) is dict
            and set(keys) == set(signatures) == set(ROLES)
            and all(verify_signature(keys[r], signatures[r], pins[r],
                                     signed_message(raw, r)) for r in ROLES))


def review(raw: bytes, *, external: dict, key_pins: dict, keys: dict,
           signatures: dict, plan_raw: bytes, preflight_raw: bytes, pins: dict,
           identity: dict, interpreter_sha256: str, artifacts: dict) -> dict:
    """Compare signed bytes and supplied independent pins, always held."""
    try:
        if not _pins(external, key_pins) or not pattern(interpreter_sha256, SHA):
            return _held('invalid-external-pins-held')
        result = preflight.review_pair(plan_raw, external['plan_sha256'],
                                       preflight_raw, pins, identity)
        if result['state'] != 'preflight-claims-match-held':
            return _held('invalid-preflight-or-plan-held')
        row = decode(raw)
        expected = dict(schema=SCHEMA, pins=pins, identity=identity,
                        interpreter_sha256=interpreter_sha256,
                        plan_sha256=external['plan_sha256'],
                        policy_sha256=external['policy_sha256'],
                        challenge=external['challenge'])
        if (set(row) != set(expected) | {'files'}
                or any(row[k] != v for k, v in expected.items())
                or digest(raw) != external['manifest_sha256']):
            return _held('invalid-manifest-held')
        if not _inventory(row['files'], artifacts, pins['runner_sha256'],
                          interpreter_sha256):
            return _held('inventory-mismatch-held')
        if not _signatures(raw, keys, signatures, key_pins):
            return _held('signature-mismatch-held')
    except (ValueError, TypeError, KeyError, OverflowError):
        return _held('invalid-provenance-held')
    return _held('signed-supplied-claims-match-held')
