"""Verify synthetic exact UI insertion evidence and fail-closed behavior."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import integration_marker_review as model
import integration_preview as preview
from integration_rollback_contract import digest


class MarkerReviewTests(unittest.TestCase):
    """The review never opens or changes a PVE file."""

    def review(self, original=preview.FIXTURE, candidate=None,
               block=preview.INSERTION):
        if candidate is None:
            candidate = original.replace(preview.ANCHOR,
                                         preview.ANCHOR + block, 1)
        return model.review_ui_insertion(original, candidate, block,
                                         digest(original), digest(candidate),
                                         digest(block))

    def test_exact_review(self):
        report = self.review()
        self.assertEqual(report['state'], 'exact-insertion-held')
        self.assertTrue(all(report[k] is False for k in (
            'source_authenticated', 'ownership_verified', 'apply_allowed',
            'rollback_allowed')))

    def test_drift(self):
        patched = preview.propose(preview.FIXTURE)
        for candidate in (patched + b'\n', patched.replace(b'</html>', b'<x>'),
                          patched.replace(b'ver=0.1.0', b'ver=other'),
                          preview.FIXTURE):
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                self.review(candidate=candidate)

    def test_ambiguous_original(self):
        for original in (preview.FIXTURE + preview.ANCHOR,
                         preview.FIXTURE + b'pvemanagerlib.js\n',
                         preview.FIXTURE + model.END + b'\n',
                         preview.FIXTURE.replace(b'\n', b'\r\n')):
            with self.subTest(original=original), self.assertRaises(ValueError):
                self.review(original=original)

    def test_unsupported_bootstrap_line(self):
        for line in (b'<!-- ' + preview.ANCHOR.rstrip() + b' -->\n',
                     preview.ANCHOR.replace(b'src=', b'data-src='),
                     preview.ANCHOR.replace(b'<script ', b'<script async '),
                     b' ' * 4096 + preview.ANCHOR):
            with self.subTest(line=line[:100]), self.assertRaises(ValueError):
                original = preview.FIXTURE.replace(preview.ANCHOR, line)
                candidate = original.replace(line, line + preview.INSERTION)
                self.review(original=original, candidate=candidate)

    def test_bad_marker_shape(self):
        for block in (b'prefix\n' + preview.INSERTION,
                      preview.INSERTION + model.END + b'\n',
                      preview.INSERTION.replace(model.END, model.BEGIN),
                      preview.INSERTION[:-1],
                      preview.INSERTION.replace(b'\n', b'\r\n')):
            with self.subTest(block=block), self.assertRaises(ValueError):
                self.review(block=block)

    def test_pinned_digest_mismatch(self):
        with self.assertRaises(ValueError):
            model.review_ui_insertion(preview.FIXTURE,
                                      preview.propose(preview.FIXTURE),
                                      preview.INSERTION, '0' * 64,
                                      digest(preview.propose(preview.FIXTURE)),
                                      digest(preview.INSERTION))
