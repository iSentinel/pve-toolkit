"""Exercise real signatures using disposable, generated test keys only."""
import hashlib
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from tools import vnvme_lab_attestation as attestation
from tools import vnvme_lab_evidence as evidence

CANDIDATE = 'a' * 64
CHALLENGE = 'b' * 64


class AttestationTests(unittest.TestCase):
    """Signatures prove key possession, not lab or release authority."""

    def setUp(self):
        self.raw = {role: role.encode() for role in evidence.expected_roles()}
        self.manifest = {'schema': evidence.SCHEMA,
                         'candidate_sha256': CANDIDATE,
                         'artifacts': {r: hashlib.sha256(b).hexdigest()
                                       for r, b in self.raw.items()}}
        self.private = {r: Ed25519PrivateKey.generate()
                        for r in attestation.ROLES}
        self.keys = {r: k.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw)
                     for r, k in self.private.items()}
        self.pins = {r: hashlib.sha256(k).hexdigest()
                     for r, k in self.keys.items()}
        claim = attestation.statement(self.manifest, CANDIDATE, CHALLENGE)
        self.signatures = {r: k.sign(attestation.signed_message(claim, r))
                           for r, k in self.private.items()}

    def report(self, **overrides):
        options = dict(challenge=CHALLENGE, pins=self.pins, keys=self.keys,
                       signatures=self.signatures)
        options.update(overrides)
        return attestation.verify(self.manifest, CANDIDATE, self.raw,
                                  **options)

    def test_real_signatures_match_but_never_authorize(self):
        report = self.report()
        self.assertTrue(report['signed_evidence_bytes_match'])
        for key, value in report.items():
            if key.endswith(('_verified', '_allowed', '_checked')):
                self.assertIs(value, False, key)

    def test_wrong_challenge(self):
        report = self.report(challenge='c' * 64)
        self.assertFalse(report['pinned_signatures_match'])

    def test_tampered_artifact(self):
        role = next(iter(self.raw))
        self.raw[role] += b'changed'
        report = self.report()
        self.assertTrue(report['pinned_signatures_match'])
        self.assertFalse(report['signed_evidence_bytes_match'])

    def test_resigned_manifest_required(self):
        role = next(iter(self.raw))
        self.raw[role] += b'changed'
        digest = hashlib.sha256(self.raw[role]).hexdigest()
        self.manifest['artifacts'][role] = digest
        report = self.report()
        self.assertTrue(report['evidence_bytes_match'])
        self.assertFalse(report['pinned_signatures_match'])

    def test_wrong_pins_and_duplicate_pins(self):
        pins = dict(self.pins, reviewer='c' * 64)
        self.assertFalse(self.report(pins=pins)['pinned_signatures_match'])
        with self.assertRaises(ValueError):
            self.report(pins=dict(self.pins, reviewer=self.pins['operator']))

    def test_role_separation(self):
        claim = attestation.statement(self.manifest, CANDIDATE, CHALLENGE)
        wrong = self.private['reviewer'].sign(
            attestation.signed_message(claim, 'operator'))
        self.assertFalse(self.report(signatures=dict(self.signatures,
                         reviewer=wrong))['pinned_signatures_match'])

    def test_missing_roles_and_invalid_sizes(self):
        with self.assertRaises(ValueError):
            self.report(signatures={'operator': self.signatures['operator']})
        self.assertFalse(self.report(keys=dict(self.keys, reviewer=b'x'))
                         ['pinned_signatures_match'])
        report = self.report(signatures=dict(self.signatures, reviewer=b'x'))
        self.assertFalse(report['pinned_signatures_match'])

    def test_invalid_signature(self):
        original = self.signatures['reviewer']
        invalid = bytes([original[0] ^ 1]) + original[1:]
        report = self.report(signatures=dict(self.signatures, reviewer=invalid))
        self.assertFalse(report['pinned_signatures_match'])

    def test_missing_crypto_fails_closed(self):
        with patch.dict('sys.modules', {'cryptography.exceptions': None}):
            self.assertFalse(self.report()['pinned_signatures_match'])
