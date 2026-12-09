"""Offline admission tests for the regional-page reference."""
import hashlib
import json
import unittest
from pathlib import Path

from tools.qa_graphical_regional_page_review import HELD, review

DOCS = Path(__file__).resolve().parents[1] / 'docs'
PARENT = (DOCS / 'QA_NATIVE_LAB_GRAPHICAL_DISK_OPTIONS_OBSERVATION_V1.json').read_bytes()
DRAFT = (DOCS / 'QA_NATIVE_LAB_GRAPHICAL_REGIONAL_PAGE_REVIEW_V1.json').read_bytes()


def digest(raw: bytes) -> str:
    """Hash exact evidence bytes."""
    return hashlib.sha256(raw).hexdigest()


class TestRegionalPageReview(unittest.TestCase):
    """Verify held reference and reject drift or authority escalation."""

    def check_rejected(self, draft=None, parent=None):
        """Re-pin mutated input to exercise the semantic gate."""
        p = PARENT if parent is None else json.dumps(parent).encode()
        d = json.loads(DRAFT) if draft is None else draft
        d['parent_observation_sha256'] = digest(p)
        raw = json.dumps(d).encode()
        result = review(raw, digest(raw), p, digest(p))
        self.assertEqual(result['status'], 'GRAPHICAL_REGIONAL_PAGE_REJECTED_HELD')
        self.assertTrue(all(result[key] is False for key in HELD))

    def test_exact(self):
        result = review(DRAFT, digest(DRAFT), PARENT, digest(PARENT))
        self.assertEqual(result['status'], 'GRAPHICAL_REGIONAL_PAGE_REFERENCE_MATCH_HELD')
        self.assertTrue(all(result[key] is False for key in HELD))

    def test_bad_pin(self):
        result = review(DRAFT, '0' * 64, PARENT, digest(PARENT))
        self.assertEqual(result['status'], 'GRAPHICAL_REGIONAL_PAGE_REJECTED_HELD')

    def test_authority(self):
        for key in HELD:
            with self.subTest(key=key):
                draft = json.loads(DRAFT)
                draft[key] = True
                self.check_rejected(draft=draft)

    def test_coordinates(self):
        for point in ([845, 718], [44, 773], [1259, 800], [1237.0, 773]):
            with self.subTest(point=point):
                draft = json.loads(DRAFT)
                draft['proposed_hover_pixel'] = point
                self.check_rejected(draft=draft)

    def test_filesystem_drift(self):
        parent = json.loads(PARENT)
        parent['observed_filesystem'] = 'xfs'
        self.check_rejected(parent=parent)

    def test_layout_not_known(self):
        parent = json.loads(PARENT)
        parent['final_partition_sizes_verified'] = True
        self.check_rejected(parent=parent)

    def test_frame_drift(self):
        for key in ('page_frames', 'options_page_frames'):
            with self.subTest(key=key):
                parent = json.loads(PARENT)
                parent[key][1]['sha256'] = '0' * 64
                self.check_rejected(parent=parent)

    def test_options_unstable(self):
        parent = json.loads(PARENT)
        parent['options_page_frames'][2]['elapsed_after_release_seconds'] = 8
        self.check_rejected(parent=parent)

    def test_running(self):
        parent = json.loads(PARENT)
        parent['vm_status'] = 'running'
        self.check_rejected(parent=parent)

    def test_prior_input(self):
        for key in ('next_requested', 'filesystem_change_requested',
                    'disk_install_requested', 'options_dismissed'):
            with self.subTest(key=key):
                parent = json.loads(PARENT)
                parent[key] = True
                self.check_rejected(parent=parent)

    def test_no_visual_review(self):
        draft = json.loads(DRAFT)
        draft['require_independent_hover_review'] = False
        self.check_rejected(draft=draft)

    def test_no_new_eula(self):
        draft = json.loads(DRAFT)
        draft['require_new_owner_eula_acceptance'] = False
        self.check_rejected(draft=draft)

    def test_budget(self):
        draft = json.loads(DRAFT)
        draft['maximum_proposed_next_clicks'] = 2
        self.check_rejected(draft=draft)
