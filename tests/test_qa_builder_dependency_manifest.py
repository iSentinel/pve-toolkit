"""Test static observation shape and fail-closed authority separation."""
import hashlib
import json
import unittest
from pathlib import Path

import qa_builder_dependency_manifest as manifest


class DependencyManifestTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[1] / 'docs' / (
            'QA_NATIVE_LAB_AUTHENTICATED_BUILDER_DEPENDENCIES_V1.json')
        self.raw = path.read_bytes()
        self.data = json.loads(self.raw)

    def check(self, valid=False, raw=None, pin=None):
        if raw is None:
            raw = json.dumps(self.data).encode()
        result = manifest.review(raw, pin or hashlib.sha256(raw).hexdigest())
        expected = 'STATIC_MANIFEST_MATCH_HELD' if valid else 'MANIFEST_REJECTED_HELD'
        self.assertEqual(result['status'], expected)
        self.assertTrue(all(v is False for k, v in result.items() if k != 'status'))

    def test_observed_manifest(self):
        self.check(valid=True, raw=self.raw)

    def test_digest(self):
        self.check(raw=self.raw, pin='0' * 64)

    def test_missing_library(self):
        del self.data['closure']['libz.so.1']
        self.check()

    def test_unknown_dependency(self):
        self.data['closure']['xorriso']['needed'].append('libunknown.so.1')
        self.check()

    def test_path_traversal(self):
        self.data['closure']['xorriso']['path'] = 'usr/bin/../../xorriso'
        self.check()

    def test_invalid_interpreter(self):
        self.data['closure']['xorriso']['interpreter'] = ['/tmp/loader']
        self.check()

    def test_host_byte_mismatch(self):
        self.data['closure']['libc.so.6']['host_bytes_match'] = None
        self.check()

    def test_authority_claims(self):
        for name in manifest.HELD:
            with self.subTest(name=name):
                self.data[name] = True
                self.check()
                self.data[name] = False

    def test_wrong_tree(self):
        self.data['trees']['xorriso'].pop()
        self.check()

    def test_bad_package_pin(self):
        self.data['packages']['libc6']['sha256'] = 'invalid'
        self.check()

    def test_invalid_size_type(self):
        self.data['closure']['xorriso']['bytes'] = True
        self.check()

    def test_invalid_json(self):
        self.check(raw=b'{')

    def test_extra_elf(self):
        self.data['closure']['unexpected'] = self.data['closure']['xorriso']
        self.check()
