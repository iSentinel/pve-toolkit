"""Offline tests for the verified PVE 9.3.1 SAN GET boundary."""
import json
import subprocess
import unittest
from unittest.mock import patch

from tools.native_san import ROUTES, inventory, read_section


class NativeSanTests(unittest.TestCase):
    """Check exact routes, shape validation and partial observations."""

    @staticmethod
    def result(data):
        """Simulate a successful JSON GET."""
        return data

    @patch('tools.native_san.capture_json')
    def test_read_only_command(self, run):
        run.return_value = self.result([])
        self.assertEqual(read_section('pve-01', 'luns')['state'], 'observed')
        self.assertEqual(run.call_args.args[0], ['/usr/bin/pvesh', 'get',
                         '/nodes/pve-01/san/luns', '--output-format', 'json'])
        self.assertEqual(run.call_args.kwargs['timeout'], 15)

    @patch('tools.native_san.capture_json')
    def test_exact_routes(self, run):
        expected = {
            'luns': '/nodes/pve/san/luns',
            'nvmeof': '/nodes/pve/san/nvmeof/controller',
            'nvme_status': '/nodes/pve/san/nvmeof/status',
            'iscsi': '/nodes/pve/san/iscsi/target',
            'iscsi_status': '/nodes/pve/san/iscsi/status',
            'multipath': '/cluster/multipath/wwid',
        }
        run.return_value = self.result([])
        for key, route in expected.items():
            read_section('pve', key)
            self.assertEqual(run.call_args.args[0][1:3], ['get', route])
        self.assertEqual(set(ROUTES), set(expected))

    @patch('tools.native_san.capture_json')
    def test_invalid_input(self, run):
        for node, section in [('a/b', 'luns'), ('pve', '../storage')]:
            with self.assertRaises(ValueError):
                read_section(node, section)
        run.assert_not_called()

    @patch('tools.native_san.capture_json')
    def test_partial(self, run):
        run.side_effect = [self.result([]),
                           ValueError('secret'),
                           self.result({'supported': 1, 'host-id': '',
                                        'host-nqn': ''}), self.result([]),
                           self.result({'supported': 1, 'initiator-name': ''}),
                           self.result([])]
        result = inventory('pve')
        self.assertFalse(result['complete'])
        self.assertFalse(result['ownership_verified'])
        self.assertEqual(result['sections']['luns']['data'], [])
        self.assertIsNone(result['sections']['nvmeof']['data'])
        self.assertEqual(result['sections']['iscsi']['state'], 'observed')
        self.assertNotIn('secret', str(result))

    @patch('tools.native_san.capture_json')
    def test_empty_inventory_not_ownership(self, run):
        run.side_effect = [self.result([]), self.result([]),
                           self.result({'supported': 1, 'host-id': '',
                                        'host-nqn': ''}), self.result([]),
                           self.result({'supported': 1, 'initiator-name': ''}),
                           self.result([])]
        result = inventory('pve')
        self.assertTrue(result['complete'])
        self.assertFalse(result['ownership_verified'])

    @patch('tools.native_san.capture_json')
    def test_bad_json(self, run):
        for value in [None, 42, {}, [1], [None]]:
            run.return_value = value
            self.assertEqual(read_section('pve', 'luns')['state'], 'unavailable')

    @patch('tools.native_san.capture_json')
    def test_status_shape(self, run):
        for value in ([], {}, {'supported': '1'}, {'supported': 2,
                       'host-id': '', 'host-nqn': ''}):
            run.return_value = self.result(value)
            self.assertEqual(read_section('pve', 'nvme_status')['state'],
                             'unavailable')
        run.return_value = self.result({'supported': 0, 'host-id': '',
                                        'host-nqn': ''})
        self.assertEqual(read_section('pve', 'nvme_status')['state'], 'observed')

    @patch('tools.native_san.capture_json', side_effect=OSError('missing'))
    def test_missing_binary(self, run):
        self.assertIsNone(read_section('pve', 'luns')['data'])

    @patch('tools.native_san.capture_json', side_effect=subprocess.TimeoutExpired([], 15))
    def test_timeout(self, run):
        self.assertEqual(read_section('pve', 'luns')['state'], 'unavailable')
