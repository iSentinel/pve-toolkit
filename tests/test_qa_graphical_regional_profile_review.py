"""Test the held regional profile contract using reviewed frame metadata."""
import hashlib
import json
import unittest
from pathlib import Path

from tools.qa_graphical_regional_profile_review import GATES, HELD, review

DOCS = Path(__file__).resolve().parents[1] / 'docs'
PARENT = (DOCS / 'QA_NATIVE_LAB_GRAPHICAL_REGIONAL_PAGE_OBSERVATION_V1.json').read_bytes()
DRAFT = (DOCS / 'QA_NATIVE_LAB_GRAPHICAL_REGIONAL_PROFILE_REVIEW_V1.json').read_bytes()


def digest(raw):
    """Hash exact input bytes."""
    return hashlib.sha256(raw).hexdigest()


class TestRegionalProfileReview(unittest.TestCase):
    """Reject drift and any authority escalation."""

    def rejected(self, draft=None, parent=None):
        """Re-pin mutations to exercise semantic checks."""
        p = PARENT if parent is None else json.dumps(parent).encode()
        d = json.loads(DRAFT) if draft is None else draft
        d['parent_observation_sha256'] = digest(p)
        raw = json.dumps(d).encode()
        result = review(raw, digest(raw), p, digest(p))
        self.assertEqual(result['status'], 'GRAPHICAL_REGIONAL_PROFILE_REJECTED_HELD')
        self.assertTrue(all(result[key] is False for key in HELD))

    def test_exact(self):
        result = review(DRAFT, digest(DRAFT), PARENT, digest(PARENT))
        self.assertEqual(result['status'], 'GRAPHICAL_REGIONAL_PROFILE_MATCH_HELD')
        self.assertTrue(all(result[key] is False for key in HELD))

    def test_digest(self):
        self.assertEqual(review(DRAFT, '0' * 64, PARENT, digest(PARENT))['status'],
                         'GRAPHICAL_REGIONAL_PROFILE_REJECTED_HELD')

    def test_authority(self):
        for key in HELD:
            with self.subTest(key=key):
                d = json.loads(DRAFT)
                d[key] = True
                self.rejected(draft=d)

    def test_required_gates(self):
        for key in GATES:
            with self.subTest(key=key):
                d = json.loads(DRAFT)
                d[key] = False
                self.rejected(draft=d)

    def test_proposed_drift(self):
        for key, value in (('country', 'Austria'), ('timezone', 'Europe/Vienna'),
                           ('keyboard', 'German')):
            with self.subTest(key=key):
                d = json.loads(DRAFT)
                d['proposed_values'][key] = value
                self.rejected(draft=d)

    def test_observed_drift(self):
        p = json.loads(PARENT)
        p['observed_values']['country'] = 'Ukraine'
        self.rejected(parent=p)

    def test_frame_drift(self):
        p = json.loads(PARENT)
        p['regional_page_frames'][1]['sha256'] = '0' * 64
        self.rejected(parent=p)

    def test_offset(self):
        p = json.loads(PARENT)
        p['regional_page_frames'][2]['elapsed_after_release_seconds'] = 8
        self.rejected(parent=p)

    def test_running(self):
        p = json.loads(PARENT)
        p['vm_status'] = 'running'
        self.rejected(parent=p)

    def test_unobserved_behavior(self):
        for key in ('autocomplete_behavior_verified', 'timezone_choice_verified'):
            with self.subTest(key=key):
                d = json.loads(DRAFT)
                d[key] = True
                self.rejected(draft=d)

    def test_geometry(self):
        d = json.loads(DRAFT)
        d['observed_country_bounds'] = [1205, 756, 1269, 790]
        self.rejected(draft=d)

    def test_prior_input(self):
        for key in ('regional_edits_requested', 'credential_input_requested',
                    'disk_install_requested', 'options_opened'):
            with self.subTest(key=key):
                p = json.loads(PARENT)
                p[key] = True
                self.rejected(parent=p)
