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
        'devpath': PATH + 'p1', 'parent': PATH, 'type': 'partition'}], []] * 2)
    def test_local_partition_observation(self, read):
        report = device.observe('pve01', PATH)
        self.assertTrue(report['complete'])
        self.assertEqual(report['local']['usage'], 'in_use_reported')
        self.assertEqual(report['local']['child_partitions'], 1)
        self.assertTrue(report['local']['gpt'])
        self.assertIsNone(report['local']['mounted'])
        self.assertEqual(report['san']['state'], 'not_observed')
        self.assertNotIn('private', json.dumps(report))

    @patch.object(device, 'read_rows', side_effect=[[], [SAN]] * 2)
    def test_cached_san_unused_never_authorizes(self, read):
        report = device.observe('pve01', PATH)
        self.assertEqual(report['san']['cached_usage'], 'unused')
        self.assertEqual(report['san']['paths-active'], 2)
        for key in ('apply_allowed', 'identity_verified', 'signatures_clear_verified',
                    'ownership_verified', 'exclusive_access_verified', 'live_preflight_verified'):
            self.assertIs(report[key], False)

    @patch.object(device, 'read_rows', side_effect=[[LOCAL], [SAN]] * 2)
    def test_overlap_is_explicit(self, read):
        report = device.observe('pve01', PATH)
        self.assertTrue(report['overlap'])
        self.assertFalse(report['identity_verified'])

    @patch.object(device, 'read_rows', side_effect=[None, [SAN]] * 2)
    def test_partial_independent_observation(self, read):
        report = device.observe('pve01', PATH)
        self.assertFalse(report['complete'])
        self.assertTrue(report['device_observed'])
        self.assertEqual(report['local']['state'], 'unavailable')
        self.assertEqual(report['san']['state'], 'observed')

    @patch.object(device, 'read_rows', side_effect=[[], []] * 2)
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

    def test_changed_reference_wwid_is_held(self):
        with patch.object(device, 'read_rows', side_effect=[
                [], [{**SAN, 'wwid': 'private-before'}],
                [], [{**SAN, 'wwid': 'private-after'}]]):
            report = device.observe('pve01', PATH)
        self.assertFalse(report['complete'])
        self.assertEqual(report['stability']['san'], 'changed')
        self.assertNotIn('private-', json.dumps(report))

    def test_changed_children_are_held(self):
        with patch.object(device, 'read_rows', side_effect=[
                [LOCAL], [], [LOCAL, {'devpath': PATH + 'p1', 'parent': PATH}], []]):
            report = device.observe('pve01', PATH)
        self.assertFalse(report['complete'])
        self.assertEqual(report['stability']['local'], 'changed')

    def test_final_read_unavailable_is_held(self):
        with patch.object(device, 'read_rows', side_effect=[[LOCAL], [SAN], None, [SAN]]):
            report = device.observe('pve01', PATH)
        self.assertFalse(report['complete'])
        self.assertEqual(report['stability']['local'], 'unavailable')

    def test_overlap_capacity_disagreement(self):
        with patch.object(device, 'read_rows', side_effect=[
                [{**LOCAL, 'size': 4096}], [{**SAN, 'size': 8192}]] * 2):
            report = device.observe('pve01', PATH)
        self.assertEqual(report['reported_size_agreement'], 'mismatch')
        self.assertFalse(report['complete'])
        self.assertFalse(report['identity_verified'])

    def test_deadline_skips_remaining_requests(self):
        now = [10.0]

        def expire(*args, **kwargs):
            now[0] += 46
            return [LOCAL]

        with patch.object(device.time, 'monotonic', side_effect=lambda: now[0]), \
                patch.object(device, 'read_rows', side_effect=expire) as read:
            report = device.observe('pve01', PATH)
        self.assertEqual(read.call_count, 1)
        self.assertEqual(read.call_args.kwargs['timeout'], 15)
        self.assertTrue(report['deadline_exceeded'])
        self.assertFalse(report['complete'])

    def test_path_states_are_redacted(self):
        paths = [{'device': 'nvme83', 'state': 'live', 'ana-state': 'optimized'},
                 {'device': 'nvme84', 'state': 'live', 'ana-state': 'inaccessible'},
                 {'device': 'nvme85', 'state': 'private-unknown'}]
        report = device.path_observation({'path-list': paths}, 3)
        self.assertEqual(report, {'state': 'observed', 'listed': 3,
                                 'reported_active': 1, 'adverse': 1, 'unknown': 1})
        self.assertNotIn('nvme8', json.dumps(report))
        self.assertNotIn('private', json.dumps(report))

    def test_invalid_path_lists(self):
        entry = {'device': '/dev/sda', 'state': 'active'}
        for paths in ([entry, entry], [None], [dict(entry, state=True)],
                      [dict(entry, **{'ana-state': []})], [dict(entry, device='/etc/passwd')]):
            with self.subTest(paths=paths):
                self.assertEqual(device.path_observation({'path-list': paths}, 2),
                                 {'state': 'invalid_response'})
        self.assertEqual(device.path_observation({'path-list': [entry]}, 2)['state'],
                         'count_mismatch')

    def test_path_change_with_same_counts_is_held(self):
        before = {**SAN, 'path-list': [{'device': 'nvme1', 'state': 'live'},
                                       {'device': 'nvme2', 'state': 'live'}]}
        after = {**before, 'path-list': [before['path-list'][0],
                                       {'device': 'nvme3', 'state': 'live'}]}
        with patch.object(device, 'read_rows', side_effect=[[], [before], [], [after]]):
            report = device.observe('pve01', PATH)
        self.assertFalse(report['complete'])
        self.assertEqual(report['stability']['san'], 'changed')

    def test_visibility_does_not_assert_absence_or_acl(self):
        for local, san, initial, expected in (
                (None, [SAN], 'unavailable', 'observed'),
                ([], [], 'not_observed', 'not_observed'),
                ([LOCAL], [SAN], 'observed', 'observed'),
                ([LOCAL, LOCAL], [], 'invalid_response', 'not_observed')):
            with self.subTest(initial=initial, expected=expected), patch.object(
                    device, 'read_rows', side_effect=[local, san] * 2):
                report = device.observe('pve01', PATH)
                visibility = report['visibility']
                self.assertFalse(visibility['acl_verified'])
                self.assertFalse(visibility['inventory_visibility_verified'])
                self.assertEqual(visibility['guest_usage_visibility'],
                                 'acl_dependent_unverified')
                for section, state in (('local', initial), ('san', expected)):
                    self.assertEqual(visibility['endpoints'][section], {
                        'initial': state, 'final': state, 'absence_verified': False})
                self.assertFalse(report['apply_allowed'])
