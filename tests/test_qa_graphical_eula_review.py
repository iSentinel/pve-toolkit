"""Held graphical EULA metadata never authorizes guest input."""
import hashlib
import json
from pathlib import Path
import unittest

import qa_graphical_eula_review as gate


class GraphicalEulaReviewTests(unittest.TestCase):
    def setUp(self):
        docs = Path(__file__).resolve().parents[1] / 'docs'
        self.parent = (docs / 'QA_NATIVE_LAB_GRAPHICAL_READINESS_OBSERVATION_V1.json').read_bytes()
        self.data = json.loads((docs / 'QA_NATIVE_LAB_GRAPHICAL_EULA_INTERACTION_REVIEW_V1.json').read_bytes())

    def check(self, valid=False, pin=None):
        raw = json.dumps(self.data).encode()
        digest = lambda value: hashlib.sha256(value).hexdigest()
        result = gate.review(raw, pin or digest(raw), self.parent, digest(self.parent))
        expected = ('GRAPHICAL_EULA_REFERENCE_MATCH_HELD' if valid else
                    'GRAPHICAL_EULA_REJECTED_HELD')
        self.assertEqual(result['status'], expected)
        self.assertTrue(all(v is False for k, v in result.items() if k != 'status'))

    def test_valid(self):
        self.check(True)

    def test_digest(self):
        self.check(pin='0' * 64)

    def test_parent(self):
        self.data['parent_observation_sha256'] = '0' * 64
        self.check()

    def test_frame(self):
        self.data['reference_frame_sha256'] = '0' * 64
        self.check()

    def test_eula(self):
        self.data['eula_sha256'] = '0' * 64
        self.check()

    def test_wrong_resolution(self):
        self.data['reference_width'] = 1024
        self.check()

    def test_outside_button(self):
        self.data['proposed_hover_pixel'] = [44, 773]
        self.check()

    def test_button_edge(self):
        self.data['proposed_hover_pixel'] = [1192, 773]
        self.check()

    def test_bool_pixel(self):
        self.data['proposed_hover_pixel'] = [True, 773]
        self.check()

    def test_action_budget(self):
        self.data['maximum_proposed_click_actions'] = 2
        self.check()

    def test_requirements(self):
        for key in gate.REQUIRED:
            with self.subTest(key=key):
                self.data[key] = False
                self.check()
                self.data[key] = True

    def test_authority(self):
        for key in gate.HELD:
            with self.subTest(key=key):
                self.data[key] = True
                self.check()
                self.data[key] = False
