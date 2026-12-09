"""Test the held initial focus proposal and fail-closed mutations."""
import hashlib
import json
import unittest
from pathlib import Path
from tools.qa_graphical_country_initial_focus_review import known_empty, review
from tools.qa_graphical_country_caret_review import HELD, SIZES

DOCS = Path(__file__).resolve().parents[1] / 'docs'


def encode(data: dict) -> tuple[bytes, str]:
    """Encode and pin a test record."""
    raw = json.dumps(data, sort_keys=True).encode()
    return raw, hashlib.sha256(raw).hexdigest()


class TestInitialFocusReview(unittest.TestCase):
    """Verify narrow reference admission without execution authority."""

    def setUp(self) -> None:
        self.parent = json.loads((DOCS /
            'QA_NATIVE_LAB_GRAPHICAL_COUNTRY_FOCUS_TIMEOUT_OBSERVATION_V2.json'
            ).read_bytes())
        self.draft = json.loads((DOCS /
            'QA_NATIVE_LAB_GRAPHICAL_COUNTRY_INITIAL_FOCUS_REVIEW_V1.json'
            ).read_bytes())

    def evaluate(self, data: dict, parent: dict) -> dict:
        """Re-pin synthetic records so semantic gates are exercised."""
        p, pp = encode(parent)
        r, rp = encode(dict(data, parent_observation_sha256=pp))
        return review(r, rp, p, pp)

    def test_held(self) -> None:
        result = self.evaluate(self.draft, self.parent)
        self.assertEqual(result['status'],
                         'COUNTRY_INITIAL_FOCUS_REFERENCE_MATCH_HELD')
        self.assertTrue(all(result[k] is False for k in HELD))

    def test_known_frames(self) -> None:
        for h, size in SIZES.items():
            self.assertTrue(known_empty(dict(sha256=h, bytes=size,
                                            width=1280, height=800)))

    def test_unknown_frames(self) -> None:
        for field, value in (('sha256', '0' * 64), ('bytes', 0),
                             ('width', 1279), ('height', 799)):
            with self.subTest(field=field):
                self.assertFalse(known_empty(dict(self.parent['country_before'],
                                                  **{field: value})))

    def test_authority(self) -> None:
        for k in HELD:
            with self.subTest(k=k):
                result = self.evaluate(dict(self.draft, **{k: True}), self.parent)
                self.assertEqual(result['status'],
                                 'COUNTRY_INITIAL_FOCUS_REJECTED_HELD')

    def test_policy(self) -> None:
        for k, v in (('proposed_initial_key', 'k'),
                     ('arbitrary_masking_allowed', True),
                     ('require_independent_later_prefix_review', False),
                     ('require_exact_later_fresh_frame', False),
                     ('require_durable_intent', False),
                     ('require_fresh_known_empty_frame_after_intent', False),
                     ('require_fresh_known_empty_frame_before_intent', False),
                     ('require_new_owner_approval', False),
                     ('require_new_owner_eula_acceptance', False)):
            with self.subTest(k=k):
                result = self.evaluate(dict(self.draft, **{k: v}), self.parent)
                self.assertEqual(result['status'],
                                 'COUNTRY_INITIAL_FOCUS_REJECTED_HELD')

    def test_parent(self) -> None:
        for k, v in (('country_keys_attempted', ['u']),
                     ('country_intent_created', True),
                     ('focus_review_delivered', True),
                     ('stop_verified', False), ('readback_exit', 2),
                     ('country_before_visually_reviewed', False)):
            with self.subTest(k=k):
                result = self.evaluate(self.draft, dict(self.parent, **{k: v}))
                self.assertEqual(result['status'],
                                 'COUNTRY_INITIAL_FOCUS_REJECTED_HELD')

    def test_bad_digest(self) -> None:
        p, pp = encode(self.parent)
        r, rp = encode(dict(self.draft, parent_observation_sha256=pp))
        self.assertEqual(review(r, 'bad', p, pp)['status'],
                         'COUNTRY_INITIAL_FOCUS_REJECTED_HELD')
        self.assertEqual(review(r, rp, p, 'bad')['status'],
                         'COUNTRY_INITIAL_FOCUS_REJECTED_HELD')
