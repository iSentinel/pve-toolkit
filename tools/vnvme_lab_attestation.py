"""Verify two pinned Ed25519 signatures over candidate-bound lab evidence.

Development only; signatures do not establish physical or review independence.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from tools import vnvme_lab_evidence as evidence

SCHEMA = 'pve-toolkit/vnvme-lab-attestation/1'
ROLES = ('operator', 'reviewer')


def canonical(value: dict) -> bytes:
    """Encode the exact validated statement using deterministic ASCII JSON."""
    return json.dumps(value, sort_keys=True, separators=(',', ':'),
                      ensure_ascii=True, allow_nan=False).encode('ascii')


def statement(manifest: dict, candidate: str, challenge: str) -> dict:
    """Bind a manifest to an independently supplied one-run challenge."""
    artifacts = evidence.validate_manifest(manifest, candidate)
    if not evidence.is_digest(challenge):
        raise ValueError('Invalid expected challenge')
    normalized = {'schema': evidence.SCHEMA, 'candidate_sha256': candidate,
                  'artifacts': artifacts}
    digest = hashlib.sha256(canonical(normalized)).hexdigest()
    return {'schema': SCHEMA, 'candidate_sha256': candidate,
            'manifest_sha256': digest,
            'challenge': challenge}


def signed_message(claim: dict, role: str) -> bytes:
    """Domain-separate operator and reviewer signatures."""
    if role not in ROLES:
        raise ValueError('Invalid signature role')
    return canonical({'role': role, 'statement': claim})


def validate_pins(pins: Any) -> None:
    """Require two distinct, externally supplied raw-key SHA-256 pins."""
    if (not isinstance(pins, dict) or pins.keys() != set(ROLES)
            or not all(evidence.is_digest(value) for value in pins.values())
            or len(set(pins.values())) != len(ROLES)):
        raise ValueError('Two distinct external key pins required')


def verify_signature(key: Any, signature: Any, pin: str,
                     message: bytes) -> bool:
    """Verify a raw Ed25519 signature; missing crypto support fails closed."""
    if (type(key) is not bytes or len(key) != 32
            or type(signature) is not bytes or len(signature) != 64
            or hashlib.sha256(key).hexdigest() != pin):
        return False
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PublicKey,
        )
    except ImportError:
        return False
    try:
        Ed25519PublicKey.from_public_bytes(key).verify(signature, message)
    except (InvalidSignature, ValueError):
        return False
    return True


def verify(manifest: dict, candidate: str, artifacts: dict[str, bytes], *,
           challenge: str, pins: dict[str, str], keys: dict[str, bytes],
           signatures: dict[str, bytes]) -> dict:
    """Check integrity and signatures without granting authority."""
    validate_pins(pins)
    if (not isinstance(keys, dict) or keys.keys() != set(ROLES)
            or not isinstance(signatures, dict)
            or signatures.keys() != set(ROLES)):
        raise ValueError('Exact operator and reviewer signatures required')
    claim = statement(manifest, candidate, challenge)
    report = evidence.verify(manifest, candidate, artifacts)
    matches = {role: verify_signature(keys[role], signatures[role], pins[role],
                                      signed_message(claim, role))
               for role in ROLES}
    matched = all(matches.values())
    return {**report, 'attestation_schema': SCHEMA,
            'signature_matches': matches, 'pinned_signatures_match': matched,
            'signed_evidence_bytes_match': matched
            and report['evidence_bytes_match'],
            'challenge_reuse_checked': False,
            'trust_provisioning_verified': False}
