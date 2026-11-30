"""Test native lab preflight without contacting any PVE host."""
import unittest
from unittest.mock import patch

from tools import vnvme_lab_preflight as preflight


def census():
    """Return a synthetic healthy three-node cluster census."""
    return [{'type': 'cluster', 'quorate': 1, 'nodes': 3}, *[
        {'type': 'node', 'name': f'node{i}', 'online': 1,
         'ip': '192.0.2.1'} for i in range(3)]]


def assess(rows=None, version=None, native=None, mount='read-write-reported'):
    """Evaluate synthetic inputs with otherwise valid prerequisites."""
    return preflight.assess(version if version is not None else {'version': '9.3.1'},
                            rows if rows is not None else census(),
                            native if native is not None else {'mounted': 1, 'quorate': 1},
                            {'mount': mount})


class LabPreflightTests(unittest.TestCase):
    """Prerequisite observation must never grant fault or write authority."""

    def test_healthy_claims_are_still_held(self):
        report = assess()
        self.assertTrue(report['prerequisites_observed'])
        self.assertEqual(report['cluster']['node_count'], 3)
        self.assertNotIn('node0', str(report))
        self.assertNotIn('192.0.2.1', str(report))
        for key, value in report.items():
            if key.endswith(('_verified', '_allowed')):
                self.assertIs(value, False, key)

    def test_single_node(self):
        report = assess(rows=census()[1:2])
        self.assertIn('three-node-census-not-observed', report['issues'])
        self.assertFalse(report['prerequisites_observed'])

    def test_invalid_cluster_rows(self):
        rows = census()
        for invalid in ([], {}, rows + [rows[1]], rows + [rows[0]],
                        [dict(rows[0], nodes=4), *rows[1:]],
                        [dict(rows[0], quorate='1'), *rows[1:]],
                        [rows[0], dict(rows[1], online=1.0), *rows[2:]],
                        [rows[0], dict(rows[1], name='../node'), *rows[2:]],
                        [*rows, {'type': 'unknown'}]):
            with self.subTest(invalid=invalid):
                self.assertIsNone(preflight.cluster_summary(invalid))

    def test_offline_and_quorum_loss(self):
        rows = census()
        rows[0]['quorate'] = 0
        rows[1]['online'] = 0
        report = assess(rows=rows, native={'mounted': 1, 'quorate': 0})
        self.assertIn('cluster-quorum-not-observed', report['issues'])
        self.assertIn('all-nodes-online-not-observed', report['issues'])
        self.assertIn('native-mount-quorum-not-observed', report['issues'])

    def test_bad_version_and_readonly_cgroup(self):
        for version in ('9.2.1', '9.30', '10.0', '9.3.1\n', 9.3):
            with self.subTest(version=version):
                report = assess(version={'version': version}, mount='read-only')
                self.assertFalse(report['pve_9_3_observed'])
                self.assertIn('writable-cgroup-not-observed', report['issues'])

    def test_unavailable_native_commands(self):
        with patch.object(preflight, 'capture_json', side_effect=OSError):
            self.assertIsNone(preflight.capture('cluster'))
        report = preflight.assess(None, None, None, {})
        self.assertFalse(report['prerequisites_observed'])
        self.assertFalse(report['fault_tests_allowed'])

    def test_native_flags_strict(self):
        for native in ({}, {'mounted': '1', 'quorate': 1},
                       {'mounted': 1, 'quorate': 1, 'extra': 1}):
            with self.subTest(native=native):
                self.assertIsNone(preflight.quorum_summary(native))

    def test_fixed_read_only_commands(self):
        with patch.object(preflight, 'capture_json', return_value={}) as capture:
            preflight.capture('cluster')
        capture.assert_called_once_with(preflight.COMMANDS['cluster'], timeout=10,
                                        limit=256 * 1024)
        self.assertEqual(preflight.COMMANDS['cluster'][1:3], ['get', '/cluster/status'])
