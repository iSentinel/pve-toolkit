"""Check strict candidate binding and evidence integrity offline."""
import hashlib
import unittest

from tools import vnvme_lab_evidence as evidence

CANDIDATE = 'a' * 64


def fixture():
    """Produce distinct synthetic evidence bytes for every fixed role."""
    raw = {role: role.encode() for role in evidence.expected_roles()}
    manifest = {'schema': evidence.SCHEMA, 'candidate_sha256': CANDIDATE,
                'artifacts': {role: hashlib.sha256(data).hexdigest()
                              for role, data in raw.items()}}
    return manifest, raw


class LabEvidenceTests(unittest.TestCase):
    """Matching evidence bytes never prove successful live qualification."""

    def test_complete_bytes_never_authorize(self):
        manifest, raw = fixture()
        report = evidence.verify(manifest, CANDIDATE, raw)
        self.assertTrue(report['evidence_bytes_match'])
        self.assertEqual(report['case_count'], 7)
        self.assertEqual(report['artifact_count'], 21)
        for key, value in report.items():
            if key.endswith(('_verified', '_allowed')):
                self.assertIs(value, False, key)

    def test_foreign_candidate_and_schema(self):
        manifest, raw = fixture()
        for key, value in [('candidate_sha256', 'b' * 64), ('schema', 'old')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                evidence.verify(dict(manifest, **{key: value}), CANDIDATE, raw)
        with self.assertRaises(ValueError):
            evidence.verify(manifest, 'A' * 64, raw)

    def test_missing_and_extra_manifest_roles(self):
        manifest, raw = fixture()
        for role in raw:
            with self.subTest(role=role), self.assertRaises(ValueError):
                shortened = dict(manifest['artifacts'])
                del shortened[role]
                evidence.verify(dict(manifest, artifacts=shortened), CANDIDATE, raw)
        with self.assertRaises(ValueError):
            evidence.verify(dict(manifest, artifacts=dict(manifest['artifacts'],
                            extra='b' * 64)), CANDIDATE, raw)

    def test_missing_bytes(self):
        manifest, raw = fixture()
        raw.pop(next(iter(raw)))
        with self.assertRaises(ValueError):
            evidence.verify(manifest, CANDIDATE, raw)

    def test_tampered_bytes(self):
        manifest, raw = fixture()
        role = next(iter(raw))
        raw[role] += b'changed'
        report = evidence.verify(manifest, CANDIDATE, raw)
        self.assertIn(role + ':digest-mismatch', report['issues'])
        self.assertFalse(report['evidence_bytes_match'])

    def test_invalid_bytes(self):
        for invalid in (b'', b'a' * (evidence.MAX_ARTIFACT + 1), 'text'):
            with self.subTest(invalid_type=type(invalid)):
                manifest, raw = fixture()
                role = next(iter(raw))
                raw[role] = invalid
                report = evidence.verify(manifest, CANDIDATE, raw)
                self.assertIn(role + ':invalid-size-or-type', report['issues'])

    def test_duplicate_bytes_with_matching_digests(self):
        manifest, raw = fixture()
        first, second = sorted(raw)[:2]
        raw[second] = raw[first]
        manifest['artifacts'][second] = manifest['artifacts'][first]
        report = evidence.verify(manifest, CANDIDATE, raw)
        self.assertIn(second + ':duplicate-bytes', report['issues'])
        self.assertFalse(report['evidence_bytes_match'])
