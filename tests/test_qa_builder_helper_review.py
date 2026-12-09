"""Static helper evidence cannot authorize vendor execution."""
import hashlib
import json
import unittest
from pathlib import Path

import qa_builder_helper_review as helper


class BuilderHelperTests(unittest.TestCase):
    def setUp(self):
        docs = Path(__file__).resolve().parents[1] / 'docs'
        self.data = json.loads((docs /
                                'QA_NATIVE_LAB_BUILDER_HELPER_OBSERVATION_V1.json'
                                ).read_bytes())
        self.graph = (docs / 'QA_NATIVE_LAB_BUILDER_PACKAGE_GRAPH_V1.json').read_bytes()
        self.static = (docs /
                       'QA_NATIVE_LAB_AUTHENTICATED_BUILDER_DEPENDENCIES_V1.json'
                       ).read_bytes()

    def check(self, valid=False, pin=None):
        raw = json.dumps(self.data).encode()
        digest = lambda value: hashlib.sha256(value).hexdigest()
        result = helper.review(raw, pin or digest(raw), self.graph,
                               digest(self.graph), self.static, digest(self.static))
        expected = ('STATIC_HELPER_REVIEW_MATCH_HELD' if valid else
                    'HELPER_REVIEW_REJECTED_HELD')
        self.assertEqual(result['status'], expected)
        self.assertEqual(result['unqualified_owner_packages'],
                         ['openssl', 'udev'] if valid else [])
        self.assertTrue(all(v is False for k, v in result.items()
                            if k not in ('status', 'unqualified_owner_packages')))

    def test_original(self):
        self.check(True)

    def test_bad_digest(self):
        self.check(pin='0' * 64)

    def test_parent_binding(self):
        self.data['graph_parent_sha256'] = '0' * 64
        self.check()

    def test_authority_flags(self):
        for key in helper.HELD:
            with self.subTest(key=key):
                self.data[key] = True
                self.check()
                self.data[key] = False

    def test_prepared_image(self):
        self.data['iso_markers']['/answer.toml'] = {'present': True}
        self.check()

    def test_marker_drift(self):
        self.data['iso_markers']['/EULA']['sha256'] = '0' * 64
        self.check()

    def test_elf_drift(self):
        self.data['assistant_sha256'] = '0' * 64
        self.check()

    def test_unobserved_switch(self):
        self.data['token_presence']['--verify-password'] = True
        self.check()

    def test_missing_symbol(self):
        self.data['libcrypto_selected_imports'].remove('dlopen')
        self.check()

    def test_owner_drift(self):
        self.data['path_metadata']['/usr/bin/udevadm']['owner_lines'] = []
        self.check()

    def test_unblocked_claim(self):
        self.data['resource_smoke'] = 'PASS'
        self.check()
