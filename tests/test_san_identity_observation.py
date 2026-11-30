"""Synthetic multi-node SAN identity evidence; no native device access."""
import json
import unittest
from unittest.mock import patch

from tools import san_identity_observation as san

PATH = '/dev/sda'
KEY = '3600-private-example'
ROW = {'devpath': PATH, 'wwid': KEY, 'size': 4096,
       'by-id': f'/dev/disk/by-id/scsi-{KEY}'}


class SanIdentityTests(unittest.TestCase):
    """Check exact native identifiers, independent failures and refusal."""

    def report(self, remote, statuses=None, local=None):
        nodes = statuses or [{'node': 'a', 'status': 'online'},
                             {'node': 'b', 'status': 'online'}]
        local = [ROW] if local is None else local
        with patch.object(san.cluster, 'read_list', return_value=nodes), \
                patch.object(san.device, 'read_rows',
                             side_effect=lambda node, _: local if node == 'a' else remote):
            return san.observe('a', PATH)

    def test_different_paths_match(self):
        result = self.report([{**ROW, 'devpath': '/dev/mapper/mpatha',
                               'by-id': f'/dev/disk/by-id/dm-uuid-mpath-{KEY}'}])
        self.assertEqual(result['state'], 'matching_reports')
        self.assertTrue(result['complete'])
        for key in ('identity_verified', 'ownership_verified',
                    'exclusive_access_verified', 'apply_allowed'):
            self.assertFalse(result[key])
        self.assertNotIn(KEY, json.dumps(result))

    def test_same_path_different_wwid_not_match(self):
        result = self.report([{**ROW, 'wwid': 'different'}])
        self.assertEqual(result['nodes'][1]['state'], 'not_observed')

    def test_size_mismatch(self):
        result = self.report([{**ROW, 'size': 8192}])
        self.assertEqual(result['nodes'][1]['state'], 'size_mismatch')
        self.assertFalse(result['complete'])

    def test_missing_by_id(self):
        result = self.report([{**ROW, 'by-id': None}])
        self.assertEqual(result['nodes'][1]['state'], 'identity_incomplete')

    def test_wrong_by_id(self):
        result = self.report([{**ROW, 'by-id': '/dev/disk/by-id/scsi-other'}])
        self.assertEqual(result['nodes'][1]['state'], 'identity_incomplete')

    def test_duplicate_wwid(self):
        result = self.report([ROW, {**ROW, 'devpath': '/dev/sdb'}])
        self.assertEqual(result['nodes'][1]['state'], 'invalid_response')

    def test_duplicate_devpath(self):
        result = self.report([ROW, {**ROW, 'wwid': 'other'}])
        self.assertEqual(result['nodes'][1]['state'], 'invalid_response')

    def test_offline_and_partial(self):
        result = self.report(None, [{'node': 'a', 'status': 'online'},
                                    {'node': 'b', 'status': 'offline'}])
        self.assertEqual(result['nodes'][1]['state'], 'node_offline')
        self.assertEqual(self.report(None)['nodes'][1]['state'], 'unavailable')

    def test_single_node_no_cluster_claim(self):
        result = self.report([], [{'node': 'a', 'status': 'online'}])
        self.assertEqual(result['state'], 'single_node_only')
        self.assertFalse(result['identity_verified'])

    def test_invalid_reference(self):
        result = self.report([ROW], local=[{**ROW, 'size': True}])
        self.assertEqual(result['state'], 'reference_identity_incomplete')
        self.assertEqual(result['nodes'], [])

    def test_invalid_input_no_requests(self):
        with patch.object(san.cluster, 'read_list') as read:
            with self.assertRaises(ValueError):
                san.observe('a/../b', PATH)
            read.assert_not_called()
