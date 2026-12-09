"""Exercise held package-graph validation and failure cases."""
import hashlib
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import qa_builder_package_graph as graph


class BuilderPackageGraphTests(unittest.TestCase):
    def setUp(self):
        docs = Path(__file__).resolve().parents[1] / 'docs'
        self.parent = (docs / 'QA_NATIVE_LAB_AUTHENTICATED_BUILDER_DEPENDENCIES_V1.json').read_bytes()
        self.parent_pin = hashlib.sha256(self.parent).hexdigest()
        self.data = json.loads((docs / 'QA_NATIVE_LAB_BUILDER_PACKAGE_GRAPH_V1.json').read_bytes())

    def check(self, valid=False, pin=None):
        raw = json.dumps(self.data).encode()
        result = graph.review(raw, pin or hashlib.sha256(raw).hexdigest(),
                              self.parent, self.parent_pin)
        expected = 'REQUIRED_PACKAGE_GRAPH_MATCH_HELD' if valid else 'PACKAGE_GRAPH_REJECTED_HELD'
        self.assertEqual(result['status'], expected)
        self.assertEqual(result['package_count'], 19 if valid else 0)
        self.assertTrue(all(value is False for key, value in result.items()
                            if key not in ('status', 'package_count')))

    def test_observed(self):
        self.check(True)

    def test_missing_provider(self):
        del self.data['packages']['openssl-provider-legacy']
        self.check()

    def test_parent_drift(self):
        self.data['packages']['libc6']['sha256'] = '0' * 64
        self.check()

    def test_parent_binding(self):
        self.data['parent_sha256'] = '0' * 64
        self.check()

    def test_bad_pin(self):
        self.check(pin='0' * 64)

    def test_version_constraint(self):
        self.data['packages']['gcc-14-base']['version'] = '1.0'
        self.check()

    def test_predepends_missing(self):
        self.data['packages']['libc6']['pre_depends'] = 'missing-package'
        self.check()

    def test_unsupported_alternatives(self):
        self.data['packages']['libc6']['depends'] += ' | unknown'
        self.check()

    def test_provider_path(self):
        self.data['provider_elf']['path'] = '../legacy.so'
        self.check()

    def test_provider_missing_library(self):
        self.data['provider_elf']['needed'].append('unexpected.so')
        self.check()

    def test_unreachable(self):
        self.data['packages']['libgcc-s1']['depends'] = 'libc6 (>= 2.35)'
        self.check()

    def test_authority_flags(self):
        for flag in graph.HELD:
            with self.subTest(flag=flag):
                self.data[flag] = True
                self.check()
                self.data[flag] = False

    def test_dpkg_unavailable(self):
        with patch.object(graph.subprocess, 'run', side_effect=FileNotFoundError):
            self.check()
