"""Synthetic multi-node SAN identity evidence; no native device access."""
import json
import threading
import time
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
                             side_effect=lambda node, _, **kwargs: local if node == 'a' else remote):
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

    def changed_report(self, final_nodes=None, final_local=None, middle=None):
        """Inject different observations without depending on thread ordering."""
        nodes = [{'node': 'a', 'status': 'online'}, {'node': 'b', 'status': 'online'}]
        final_nodes = nodes if final_nodes is None else final_nodes
        local = iter([[ROW], [ROW] if middle is None else middle,
                      [ROW] if final_local is None else final_local])
        with patch.object(san.cluster, 'read_list', side_effect=[nodes, final_nodes]), \
                patch.object(san.device, 'read_rows', side_effect=lambda node, _, **kw:
                             next(local) if node == 'a' else [ROW]):
            return san.observe('a', PATH)

    def test_membership_change_withholds_match(self):
        for final in ([{'node': 'a', 'status': 'online'}],
                      [{'node': 'a', 'status': 'online'},
                       {'node': 'b', 'status': 'offline'}],
                      [{'node': 'a', 'status': 'online'},
                       {'node': 'c', 'status': 'online'}]):
            with self.subTest(final=final):
                result = self.changed_report(final_nodes=final)
                self.assertEqual(result['state'], 'inconsistent')
                self.assertEqual(result['stability'], 'membership_changed')
                self.assertFalse(result['complete'])

    def test_membership_order_not_change(self):
        result = self.changed_report(final_nodes=[{'node': 'b', 'status': 'online'},
                                                  {'node': 'a', 'status': 'online'}])
        self.assertEqual(result['state'], 'matching_reports')
        self.assertEqual(result['stability'], 'corroborated')

    def test_missing_final_membership(self):
        result = self.changed_report(final_nodes=[])
        self.assertEqual(result['stability'], 'membership_unavailable')
        self.assertFalse(result['complete'])

    def test_reference_changes_withhold_match(self):
        for final in ([], [{**ROW, 'devpath': '/dev/sdb'}],
                      [{**ROW, 'size': 8192}], [{**ROW, 'wwid': 'other',
                                                'by-id': '/dev/disk/by-id/scsi-other'}],
                      [{**ROW, 'by-id': f'/dev/disk/by-id/nvme-{KEY}'}]):
            with self.subTest(final=final):
                result = self.changed_report(final_local=final)
                self.assertEqual(result['stability'], 'reference_changed')
                self.assertFalse(result['complete'])
                self.assertNotIn(KEY, json.dumps(result))

    def test_invalid_final_reference(self):
        result = self.changed_report(final_local=[ROW, ROW])
        self.assertEqual(result['stability'], 'reference_unavailable')
        self.assertFalse(result['complete'])

    def test_reference_path_changes_during_fanout(self):
        result = self.changed_report(middle=[{**ROW, 'devpath': '/dev/sdb'}])
        self.assertEqual(result['nodes'][0]['state'], 'reference_path_changed')
        self.assertFalse(result['complete'])

    def test_request_budget_caps_and_skips(self):
        with patch.object(san.device, 'read_rows', return_value=[ROW]) as read:
            self.assertEqual(san.read_san('a', time.monotonic() + 60), [ROW])
            self.assertEqual(read.call_args.kwargs['timeout'], 15)
            self.assertEqual(san.read_san('a', time.monotonic() + 2), [ROW])
            self.assertGreater(read.call_args.kwargs['timeout'], 0)
            self.assertLessEqual(read.call_args.kwargs['timeout'], 2)
            self.assertIsNone(san.read_san('a', time.monotonic() - 1))
            self.assertEqual(read.call_count, 2)

    def test_late_corroboration_is_not_complete(self):
        nodes = [{'node': 'a', 'status': 'online'}]
        expired = threading.Event()

        def read_rows(*args, **kwargs):
            if read.call_count == 3:
                expired.set()
            return [ROW]

        with patch.object(san.cluster, 'read_list', return_value=nodes), \
                patch.object(san.device, 'read_rows', side_effect=read_rows) as read, \
                patch.object(san, 'request_budget', side_effect=lambda _: 0 if expired.is_set() else 1):
            result = san.observe('a', PATH)
        self.assertEqual(result['state'], 'deadline_exceeded')
        self.assertFalse(result['complete'])

    def test_queued_workers_do_not_dispatch_after_deadline(self):
        expired = threading.Event()
        barrier = threading.Barrier(4, action=expired.set, timeout=5)

        def read_rows(*args, **kwargs):
            barrier.wait()
            return [ROW]

        nodes = {f'n{i}': 'online' for i in range(8)}
        with patch.object(san.device, 'read_rows', side_effect=read_rows) as read, \
                patch.object(san, 'request_budget', side_effect=lambda _: 0 if expired.is_set() else 1):
            result = san.collect(nodes, 'n0', PATH, (KEY, 4096), 1)
        self.assertEqual(read.call_count, 4)
        self.assertEqual(len(result), 8)
        self.assertTrue(all(row['state'] == 'deadline_exceeded' for row in result))
