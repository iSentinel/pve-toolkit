"""Verify retention preflight remains bounded, private and read-only."""
import json
import unittest
from unittest.mock import patch

import test_timesync_state_contract as fixture

TASK = fixture.TASK


class RetentionInventory(unittest.TestCase):
    """Exercise the current private namespace with synthetic records only."""

    setUp = fixture.TimeSyncStateContract.setUp

    def put(self, digit, state, **extra):
        task_id = digit * 64
        row = {'schema': TASK.SCHEMA, 'task_id': task_id, 'node': 'pve01',
               'userid': fixture.USER.userid, 'vmid': '', 'action': 'host.inspect',
               'upid': fixture.native_upid(), 'created_at': 1, 'state': state, **extra}
        self.root.mkdir(mode=0o700, exist_ok=True)
        path = self.root / (task_id + '.json')
        path.write_text(json.dumps(row))
        path.chmod(0o600)
        return path

    def test_absent_namespace_not_created(self):
        report = TASK.retention_inventory('pve01')
        self.assertEqual(report['namespace'], 'absent')
        self.assertFalse(report['scan_complete'])
        self.assertIsNone(report['quota_reached'])
        self.assertFalse(self.root.exists())

    def test_aggregate_only_and_no_mutation(self):
        paths = [self.put('a', 'pending'), self.put('b', 'complete', result={'private': 'secret'}),
                 self.put('c', 'failed', error='Task failed'), self.put('d', 'invalid')]
        before = {p: p.read_bytes() for p in paths}
        report = TASK.retention_inventory('pve01')
        self.assertEqual(report['counts'], {'pending': 1, 'complete': 1, 'failed': 1,
                                           'malformed': 1, 'unavailable': 0,
                                           'unrecognized': 0, 'budget-exhausted': 0})
        self.assertTrue(report['scan_complete'])
        self.assertFalse(report['observation_complete'])
        self.assertFalse(report['quota_reached'])
        self.assertFalse(report['retention_allowed'])
        self.assertFalse(report['replay_allowed'])
        self.assertNotIn('secret', json.dumps(report))
        self.assertNotIn(fixture.USER.userid, json.dumps(report))
        self.assertEqual(before, {p: p.read_bytes() for p in paths})
        self.native.assert_not_called()
        self.app.dispatch_task.assert_not_called()

    def test_entry_limit_and_unrecognized_records(self):
        self.root.mkdir(mode=0o700)
        for i in range(3):
            (self.root / f'unknown-{i}').touch()
        with patch.object(TASK, 'MAX_RECORDS', 2):
            report = TASK.retention_inventory('pve01')
        self.assertEqual(report['entries_observed'], 2)
        self.assertEqual(report['counts']['unrecognized'], 2)
        self.assertTrue(report['quota_reached'])
        self.assertEqual(report['reason'], 'entry-limit')
        self.assertEqual(len(list(self.root.iterdir())), 3)

    def test_aggregate_byte_budget(self):
        self.put('a', 'complete', result={'private': 'x' * 1000})
        with patch.object(TASK, 'MAX_INVENTORY_BYTES', 64):
            report = TASK.retention_inventory('pve01')
        self.assertEqual(report['read_bytes'], 64)
        self.assertEqual(report['reason'], 'byte-budget')
        self.assertFalse(report['scan_complete'])
        self.assertEqual(report['counts']['budget-exhausted'], 1)

    def test_deadline_stops_scan(self):
        self.put('a', 'pending')
        with patch.object(TASK, 'INVENTORY_SECONDS', 0):
            report = TASK.retention_inventory('pve01')
        self.assertEqual(report['entries_observed'], 0)
        self.assertEqual(report['reason'], 'deadline')
        self.assertFalse(report['scan_complete'])

    def test_symlink_not_followed_and_unsafe_directory(self):
        path = self.put('a', 'pending')
        (self.root / ('b' * 64 + '.json')).symlink_to(path)
        report = TASK.retention_inventory('pve01')
        self.assertEqual(report['counts']['unavailable'], 1)
        self.assertEqual(report['counts']['pending'], 1)
        self.root.chmod(0o755)
        report = TASK.retention_inventory('pve01')
        self.assertEqual(report['namespace'], 'unavailable')
        self.assertFalse(report['scan_complete'])

    def test_valid_full_inventory(self):
        self.put('a', 'pending')
        self.put('b', 'complete', result={})
        with patch.object(TASK, 'MAX_RECORDS', 2):
            report = TASK.retention_inventory('pve01')
        self.assertTrue(report['observation_complete'])
        self.assertTrue(report['quota_reached'])
        self.assertFalse(report['retention_allowed'])
