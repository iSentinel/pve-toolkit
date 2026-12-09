"""Offline tests of the narrow observed empty-field frame allowlist."""
import hashlib
import json
import unittest
from pathlib import Path
from itertools import product

from tools.qa_graphical_country_caret_review import (
    HELD, OFF, ON, SIZES, regional_frames_match, review,
)

DOCS = Path(__file__).resolve().parents[1] / 'docs'


def encode(data: dict) -> tuple[bytes, str]:
    """Serialize and pin a synthetic mutated record."""
    raw = json.dumps(data, sort_keys=True).encode()
    return raw, hashlib.sha256(raw).hexdigest()


class TestCountryCaretReview(unittest.TestCase):
    """Reject unknown phases and keep every authority flag disabled."""

    def setUp(self) -> None:
        path = DOCS / 'QA_NATIVE_LAB_GRAPHICAL_COUNTRY_CARET_OBSERVATION_V1.json'
        self.parent_raw = path.read_bytes()
        self.parent = json.loads(self.parent_raw)
        self.pin = hashlib.sha256(self.parent_raw).hexdigest()
        path = DOCS / 'QA_NATIVE_LAB_GRAPHICAL_COUNTRY_CARET_REVIEW_V1.json'
        self.data = json.loads(path.read_bytes())

    def test_exact_review(self) -> None:
        raw, pin = encode(self.data)
        result = review(raw, pin, self.parent_raw, self.pin)
        self.assertEqual(result['status'], 'COUNTRY_CARET_VARIANTS_MATCH_HELD')
        self.assertTrue(all(result[k] is False for k in HELD))

    def test_all_known_phases(self) -> None:
        for phases in product((OFF, ON), repeat=3):
            with self.subTest(phases=phases):
                frames = [dict(sha256=h, bytes=SIZES[h], width=1280,
                          height=800, elapsed_after_release_seconds=t)
                          for h, t in zip(phases, (2, 8, 20))]
                self.assertTrue(regional_frames_match(frames))

    def test_bad_frame(self) -> None:
        for field, value in (('sha256', '0' * 64), ('bytes', 0),
                             ('width', 1279),
                             ('height', 799),
                             ('elapsed_after_release_seconds', 0),
                             ('elapsed_after_release_seconds', float('nan'))):
            with self.subTest(field=field, value=value):
                frames = [dict(f) for f in self.parent['regional_page_frames']]
                frames[0][field] = value
                self.assertFalse(regional_frames_match(frames))

    def test_frame_count(self) -> None:
        self.assertFalse(regional_frames_match([]))
        frames = self.parent['regional_page_frames']
        self.assertFalse(regional_frames_match(frames[:2]))

    def test_authority(self) -> None:
        for field in HELD:
            with self.subTest(field=field):
                raw, pin = encode(dict(self.data, **{field: True}))
                result = review(raw, pin, self.parent_raw, self.pin)
                self.assertEqual(result['status'],
                                 'COUNTRY_CARET_REJECTED_HELD')

    def test_modified_policy(self) -> None:
        for field, value in (('arbitrary_masking_allowed', True),
                             ('allowed_empty_field_frames', {OFF: SIZES[OFF]}),
                             ('later_prefix_variants_verified', True),
                             ('autocomplete_verified', True),
                             ('require_independent_focus_review', False),
                             ('require_exact_fresh_reviewed_frame', False),
                             ('parent_observation_sha256', 'bad')):
            with self.subTest(field=field):
                raw, pin = encode(dict(self.data, **{field: value}))
                result = review(raw, pin, self.parent_raw, self.pin)
                self.assertEqual(result['status'],
                                 'COUNTRY_CARET_REJECTED_HELD')

    def test_modified_observation(self) -> None:
        for field, value in (('country_intent_created', True),
                             ('country_keys_attempted', ['u']),
                             ('readback_exit', 2),
                             ('pixel_diff_exit', 2), ('stop_verified', False),
                             ('pixel_diff', dict(self.parent['pixel_diff'],
                                                 count=18)),
                             ('pixel_diff', dict(self.parent['pixel_diff'],
                                                 bbox=[594, 621, 595, 637]))):
            with self.subTest(field=field):
                parent = dict(self.parent, **{field: value})
                parent_raw, parent_pin = encode(parent)
                data = dict(self.data, parent_observation_sha256=parent_pin)
                raw, pin = encode(data)
                result = review(raw, pin, parent_raw, parent_pin)
                self.assertEqual(result['status'],
                                 'COUNTRY_CARET_REJECTED_HELD')

    def test_bad_digest(self) -> None:
        raw, pin = encode(self.data)
        result = review(raw, 'bad', self.parent_raw, self.pin)
        self.assertEqual(result['status'],
                         'COUNTRY_CARET_REJECTED_HELD')
        self.assertEqual(review(raw, pin, self.parent_raw, 'bad')['status'],
                         'COUNTRY_CARET_REJECTED_HELD')
