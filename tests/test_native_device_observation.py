"""Offline native device observation and conservative evidence checks."""
import json
import subprocess
import unittest
from unittest.mock import patch

from tools import native_device_observation as device

PATH = '/dev/nvme0n1'
LOCAL = {'devpath': PATH, 'used': 'partitions', 'gpt': 1, 'serial': 'private'}
SAN = {'devpath': PATH, 'usage': 'unused', 'state': 'optimal', 'paths-total': 2,
       'paths-active': 2, 'serial': 'private'}


class NativeDeviceObservationTests(unittest.TestCase):
    """No test accesses real device paths or native host APIs."""

    def test_exact_native_commands(self):
        self.assertEqual(device.command_for('pve01', 'local'), [
            '/usr/bin/pvesh', 'get', '/nodes/pve01/disks/list', '--output-format',
            'json', '--skipsmart', '1', '--include-partitions', '1'])
        self.assertEqual(device.command_for('pve01', 'san'), [
            '/usr/bin/pvesh', 'get', '/nodes/pve01/san/luns', '--output-format', 'json'])
        with self.assertRaises(ValueError):
            device.command_for('pve01', 'destroy')

    @patch.object(device, 'read_rows')
    def test_invalid_input_no_api(self, read):
        for node, path in (('pve/01', PATH), ('pve01', '/dev/../etc/passwd'),
                           ('pve01', '/etc/passwd'), ('pve01', '/dev/a//b'),
                           ('pve01', '/dev/a;rm')):
            with self.assertRaises(ValueError):
                device.observe(node, path)
        read.assert_not_called()

    @patch.object(device, 'read_rows', side_effect=[[LOCAL, {
        'devpath': PATH + 'p1', 'parent': PATH, 'type': 'partition'}], []])
    def test_local_partition_observation(self, read):
        report = device.observe('pve01', PATH)
        self.assertTrue(report['complete'])
        self.assertEqual(report['local']['usage'], 'in_use_reported')
        self.assertEqual(report['local']['child_partitions'], 1)
        self.assertTrue(report['local']['gpt'])
        self.assertIsNone(report['local']['mounted'])
        self.assertEqual(report['san']['state'], 'not_observed')
        self.assertNotIn('private', json.dumps(report))

    @patch.object(device, 'read_rows', side_effect=[[], [SAN]])
    def test_cached_san_unused_never_authorizes(self, read):
        report = device.observe('pve01', PATH)
        self.assertEqual(report['san']['cached_usage'], 'unused')
        self.assertEqual(report['san']['paths-active'], 2)
        for key in ('apply_allowed', 'identity_verified', 'signatures_clear_verified',
                    'ownership_verified', 'exclusive_access_verified', 'live_preflight_verified'):
            self.assertIs(report[key], False)

    @patch.object(device, 'read_rows', side_effect=[[LOCAL], [SAN]])
    def test_overlap_is_explicit(self, read):
        report = device.observe('pve01', PATH)
        self.assertTrue(report['overlap'])
        self.assertFalse(report['identity_verified'])

    @patch.object(device, 'read_rows', side_effect=[None, [SAN]])
    def test_partial_independent_observation(self, read):
        report = device.observe('pve01', PATH)
        self.assertFalse(report['complete'])
        self.assertTrue(report['device_observed'])
        self.assertEqual(report['local']['state'], 'unavailable')
        self.assertEqual(report['san']['state'], 'observed')

    @patch.object(device, 'read_rows', side_effect=[[], []])
    def test_empty_not_observed(self, read):
        report = device.observe('pve01', PATH)
        self.assertTrue(report['complete'])
        self.assertFalse(report['device_observed'])

    def test_invalid_and_duplicate_labels(self):
        for rows in ([LOCAL, LOCAL], [{'devpath': '/etc/passwd'}], [{}]):
            self.assertEqual(device.local_observation(rows, PATH)['state'], 'invalid_response')

    def test_unknown_fields_not_clear(self):
        report = device.local_observation([{'devpath': PATH, 'gpt': '0'}], PATH)
        self.assertEqual(report['usage'], 'unknown')
        self.assertIsNone(report['gpt'])
        report = device.san_observation([{'devpath': PATH, 'paths-active': True}], PATH)
        self.assertIsNone(report['paths-active'])
        self.assertEqual(report['cached_usage'], 'unknown')

    @patch.object(device, 'capture_json')
    def test_invalid_api_responses(self, run):
        for raw in ({}, None, [1], [{}] * (device.MAX_ROWS + 1)):
            run.return_value = raw
            self.assertIsNone(device.read_rows('pve01', 'local'))
        run.side_effect = subprocess.TimeoutExpired([], 15)
        self.assertIsNone(device.read_rows('pve01', 'san'))

    @patch.object(device, 'capture_json')
    def test_read_success_and_timeout_contract(self, run):
        run.return_value = []
        self.assertEqual(device.read_rows('pve01', 'san'), [])
        self.assertEqual(run.call_args.args[0], device.command_for('pve01', 'san'))
        self.assertEqual(run.call_args.kwargs['timeout'], 15)
