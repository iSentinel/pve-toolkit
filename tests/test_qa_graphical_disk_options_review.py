"""Offline review tests; no QMP or guest input."""
import hashlib
import json
import unittest
from pathlib import Path

from tools.qa_graphical_disk_options_review import HELD, review

DOCS = Path(__file__).resolve().parents[1] / 'docs'
PARENT = (DOCS / 'QA_NATIVE_LAB_GRAPHICAL_SPLIT_CLICK_OBSERVATION_V2.json').read_bytes()
DRAFT = (DOCS / 'QA_NATIVE_LAB_GRAPHICAL_DISK_OPTIONS_REVIEW_V1.json').read_bytes()


def digest(raw: bytes) -> str:
    """Hash exact evidence bytes."""
    return hashlib.sha256(raw).hexdigest()


class TestGraphicalDiskOptionsReview(unittest.TestCase):
    """Verify that drift and authority changes are rejected."""

    def check_rejected(self, draft=None, parent=None) -> None:
        """Re-pin mutations to exercise semantic gates."""
        p = PARENT if parent is None else json.dumps(parent).encode()
        d = json.loads(DRAFT) if draft is None else draft
        d['parent_observation_sha256'] = digest(p)
        raw = json.dumps(d).encode()
        result = review(raw, digest(raw), p, digest(p))
        self.assertEqual(result['status'], 'GRAPHICAL_DISK_OPTIONS_REJECTED_HELD')
        self.assertTrue(all(result[key] is False for key in HELD))

    def test_exact(self):
        result = review(DRAFT, digest(DRAFT), PARENT, digest(PARENT))
        self.assertEqual(result['status'], 'GRAPHICAL_DISK_OPTIONS_REFERENCE_MATCH_HELD')
        self.assertTrue(all(result[key] is False for key in HELD))

    def test_wrong_pin(self):
        self.assertEqual(review(DRAFT, '0'*64, PARENT, digest(PARENT))['status'],
                         'GRAPHICAL_DISK_OPTIONS_REJECTED_HELD')

    def test_next_coordinates(self):
        draft = json.loads(DRAFT)
        draft['proposed_hover_pixel'] = [1230, 773]
        self.check_rejected(draft=draft)

    def test_options_bounds(self):
        draft = json.loads(DRAFT)
        draft['observed_options_bounds'] = [0, 0, 100, 100]
        self.check_rejected(draft=draft)

    def test_changed_frame(self):
        parent = json.loads(PARENT)
        parent['page_frames'][1]['sha256'] = '0'*64
        self.check_rejected(parent=parent)

    def test_short_observation(self):
        parent = json.loads(PARENT)
        parent['page_frames'][2]['elapsed_after_release_seconds'] = 8
        self.check_rejected(parent=parent)

    def test_running_vm(self):
        parent = json.loads(PARENT)
        parent['vm_status'] = 'running'
        self.check_rejected(parent=parent)

    def test_target_drift(self):
        draft = json.loads(DRAFT)
        draft['target_label'] = '/dev/sdb'
        self.check_rejected(draft=draft)

    def test_authority(self):
        for key in HELD:
            with self.subTest(key=key):
                draft = json.loads(DRAFT)
                draft[key] = True
                self.check_rejected(draft=draft)

    def test_parent_input(self):
        parent = json.loads(PARENT)
        parent['next_pressed'] = True
        self.check_rejected(parent=parent)

    def test_missing_review(self):
        draft = json.loads(DRAFT)
        draft['require_independent_hover_review'] = False
        self.check_rejected(draft=draft)

    def test_click_budget(self):
        draft = json.loads(DRAFT)
        draft['maximum_proposed_options_clicks'] = 2
        self.check_rejected(draft=draft)
