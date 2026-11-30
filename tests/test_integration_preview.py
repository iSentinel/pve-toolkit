"""Exercise exact in-memory preview and rollback refusal."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import integration_preview as preview


class IntegrationPreviewTests(unittest.TestCase):
    """No actual PVE files or live operations are involved."""

    def test_single_insertion(self):
        result = preview.propose(preview.FIXTURE)
        self.assertEqual(result.replace(preview.INSERTION, b''), preview.FIXTURE)
        self.assertEqual(result.count(preview.INSERTION), 1)

    def test_deterministic_preview(self):
        self.assertEqual(preview.report(), preview.report())
        self.assertNotEqual(preview.report()['before_sha256'],
                            preview.report()['after_sha256'])

    def test_rollback_roundtrip(self):
        self.assertEqual(preview.rollback(preview.FIXTURE,
                                         preview.propose(preview.FIXTURE)),
                         preview.FIXTURE)

    def test_drift_refused(self):
        patched = preview.propose(preview.FIXTURE)
        for current in (patched + b'\n', preview.FIXTURE, patched[:-1], None):
            with self.subTest(current=current), self.assertRaises(ValueError):
                preview.rollback(preview.FIXTURE, current)

    def test_unknown_or_ambiguous_fixture_refused(self):
        for value in (b'', preview.FIXTURE + preview.ANCHOR,
                      preview.propose(preview.FIXTURE),
                      preview.FIXTURE.replace(b'\n', b'\r\n'), 'text'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                preview.propose(value)

    def test_never_grants_apply(self):
        result = preview.report()
        self.assertFalse(result['apply_allowed'])
        self.assertFalse(result['upstream_verified'])
        self.assertEqual(result['scope'], 'synthetic_fixture_only')
        self.assertIn('+<!-- PVE-TOOLKIT BEGIN -->', result['diff'])
