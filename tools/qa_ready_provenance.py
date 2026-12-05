"""Bind supplied child observations to signed local claims; never admit QA."""
from __future__ import annotations

import os
import re
import stat

import qa_challenge_ledger as ledger
import qa_native_provenance as provenance
from qa_disposable_contract import SHA, canonical, decode, digest, pattern, uint
from qa_runtime_dependencies import _path

SCHEMA = 'pve-toolkit/qa-ready-provenance/1'
RECEIPT = 'pve-toolkit/qa-ready-consumption/1'


def _held(state: str) -> dict:
    """Return only fixed diagnostics and no native authority."""
    return dict(schema=SCHEMA, state=state, provenance_verified=False,
                dependency_closure_verified=False, live_identity_verified=False,
                durability_verified=False, execution_allowed=False,
                release_allowed=False, publication_allowed=False)


def _numbers(row: tuple, length: int) -> bool:
    """Validate bounded unsigned local kernel identity fields."""
    return (type(row) is tuple and len(row) == length
            and all(type(v) is int and 0 <= v < 2**64 for v in row))


def _identity(identity: tuple, scope: tuple, exe: tuple) -> str:
    """Normalize the boot and reject malformed process and file identities."""
    if (type(identity) is not tuple or len(identity) != 5
            or type(identity[0]) is not bytes
            or not re.fullmatch(rb'[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}',
                                identity[0])
            or not all(uint(v) and v > 0 for v in identity[1:])
            or identity[1] == identity[3] or identity[4] < identity[2]
            or type(scope) is not tuple or len(scope) != 3
            or not all(_numbers(v, 2) and v[1] > 0 for v in scope)
            or not _numbers(exe, 8) or not stat.S_ISREG(exe[2])):
        raise ValueError('identity')
    return identity[0].decode('ascii').replace('-', '')


def observation(sample: tuple) -> dict:
    """Project a bounded child-ready sample without authenticating its origin."""
    if type(sample) is not tuple or len(sample) != 4:
        raise ValueError('sample shape')
    identity, scope, exe, rows = sample
    boot = _identity(identity, scope, exe)
    if type(rows) is not tuple or not 1 <= len(rows) <= provenance.MAX_FILES:
        raise ValueError('file count')
    files, seen, exe_paths = [], set(), []
    for entry in rows:
        if type(entry) is not tuple or len(entry) != 3:
            raise ValueError('mapped row shape')
        name, info, pin = entry
        _path(name)
        if (not _numbers(info, 8) or not stat.S_ISREG(info[2])
                or info[1] == 0 or not 0 < info[5] <= provenance.MAX_BYTES
                or not pattern(pin, SHA) or info[:2] in seen):
            raise ValueError('mapped identity')
        seen.add(info[:2])
        files.append(dict(locator=name, bytes=info[5], sha256=pin))
        if info[:2] == exe[:2]:
            if info != exe:
                raise ValueError('executable drift')
            exe_paths.append(name)
    paths = [r['locator'] for r in files]
    if (paths != sorted(set(paths)) or len(exe_paths) != 1
            or sum(r['bytes'] for r in files) > provenance.MAX_BYTES):
        raise ValueError('mapped inventory')
    return dict(boot_id=boot, incarnation_sha256=digest(canonical(identity[1:])),
                local_scope_sha256=digest(canonical(scope)),
                sample_sha256=digest(canonical([boot, identity[1:], scope, exe, rows])),
                interpreter_locator=exe_paths[0], files=files)


def signed_message(raw: bytes, role: str) -> bytes:
    """Separate ready signatures from prior provenance signatures."""
    if role not in provenance.ROLES:
        raise ValueError('role')
    return canonical(dict(schema=SCHEMA, role=role, record_sha256=digest(raw)))


def _mapping(observed: dict, mapping: dict, manifest: dict) -> bool:
    """Check exact observed locators against an independently pinned projection."""
    files = observed['files']
    if (type(mapping) is not dict or set(mapping) != {r['locator'] for r in files}
            or not all(type(v) is str and len(v) <= 256 for v in mapping.values())
            or len(set(mapping.values())) != len(mapping)):
        return False
    signed = {row['path']: row for row in manifest['files']}
    for row in files:
        expected = signed.get(mapping[row['locator']])
        role = ('interpreter' if row['locator'] ==
                observed['interpreter_locator'] else 'dependency')
        if (expected is None or expected['role'] != role
                or any(row[k] != expected[k] for k in ('bytes', 'sha256'))):
            return False
    return True


def review(raw: bytes, *, ready_sha256: str, first: tuple, second: tuple,
           provenance_raw: bytes, provenance_args: dict, issue_sha256: str,
           signatures: dict) -> dict:
    """Check signed, externally pinned ready claims against two supplied samples."""
    try:
        if provenance.review(provenance_raw, **provenance_args)['state'] != (
                'signed-supplied-claims-match-held'):
            return _held('provenance-mismatch-held')
        if not pattern(ready_sha256, SHA) or not pattern(issue_sha256, SHA):
            raise ValueError('pins')
        row = decode(raw)
        manifest = decode(provenance_raw)
        observed = observation(first)
        if observed != observation(second):
            return _held('observation-drift-held')
        expected = dict(schema=SCHEMA, manifest_sha256=digest(provenance_raw),
                        issue_sha256=issue_sha256, challenge=manifest['challenge'],
                        pins=manifest['pins'], observation=observed)
        if (digest(raw) != ready_sha256 or observed['boot_id'] !=
                manifest['identity']['boot_id']
                or set(row) != set(expected) | {'mapping'}
                or any(canonical(row[k]) != canonical(v) for k, v in expected.items())
                or not _mapping(observed, row['mapping'], manifest)):
            return _held('ready-mismatch-held')
        if (type(signatures) is not dict or set(signatures) != set(provenance.ROLES)
                or not all(provenance.verify_signature(provenance_args['keys'][r],
                           signatures[r], provenance_args['key_pins'][r],
                           signed_message(raw, r)) for r in provenance.ROLES)):
            return _held('signature-mismatch-held')
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        return _held('invalid-ready-held')
    return _held('ready-claims-match-held')


def review_and_consume_local(directory: int, issue_raw: bytes, *, now_ns: int,
                             raw: bytes, **args: object) -> dict:
    """Reserve the same challenge namespace with the exact ready record bound."""
    try:
        result = review(raw, **args)
        if result['state'] != 'ready-claims-match-held':
            return result
        manifest = decode(args['provenance_raw'])
        external = dict(challenge=manifest['challenge'],
                        plan_sha256=manifest['plan_sha256'],
                        policy_sha256=manifest['policy_sha256'],
                        manifest_sha256=digest(args['provenance_raw']))
        name, base = ledger._receipt(issue_raw, args['issue_sha256'], external,
                                     manifest['identity']['boot_id'], now_ns)
        payload = canonical(dict(schema=RECEIPT, issuance=decode(base),
                                 ready_sha256=digest(raw)))
    except (ValueError, TypeError, KeyError, OverflowError):
        return _held('invalid-issuance-held')
    try:
        info = os.fstat(directory)
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o700):
            return _held('invalid-store-held')
        return _held(ledger._reserve(directory, name, payload))
    except OSError:
        return _held('unknown-held')
