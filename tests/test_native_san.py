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

    @patch('tools.native_san.capture_json')
    def test_redacted_lun(self, run):
        run.return_value = [{'devpath': '/dev/private', 'wwid': 'secret-wwid',
                             'usage': 'unused', 'multipath': 'native',
                             'size': 4096, 'state': 'optimal', 'paths-total': 2,
                             'paths-active': 1, 'serial': 'secret-serial',
                             'path-list': [{'device': 'private', 'state': 'live',
                                            'address': 'secret-portal'}],
                             'extra': {'password': 'secret'}}]
        result = read_section('pve', 'luns')
        self.assertEqual(result['data'], [{'size': 4096, 'paths-total': 2,
                         'paths-active': 1, 'usage': 'unused', 'multipath': 'native',
                         'state': 'optimal', 'use-reported': False,
                         'path-count': 1}])
        self.assertNotIn('secret', json.dumps(result))

    @patch('tools.native_san.capture_json')
    def test_used_volume_is_not_shown_as_free(self, run):
        """PVE can call the disk of a guest "unused" and still name the guest."""
        base = {'devpath': '/dev/nvme2n1', 'wwid': 'private', 'usage': 'unused',
                'multipath': 'native'}
        for extra, used in (({}, False), ({'used-by-guest': 9902}, True),
                            ({'used-by-process': '1 (secret)'}, True),
                            ({'used-by-storage': 'secret'}, True)):
            with self.subTest(extra=extra):
                run.return_value = [base | extra]
                row = read_section('pve', 'luns')['data'][0]
                self.assertIs(row['use-reported'], used)
                self.assertNotIn('secret', json.dumps(row))

    @patch('tools.native_san.capture_json')
    def test_malformed_lun(self, run):
        base = {'devpath': '/dev/sda', 'wwid': 'private', 'usage': 'unused',
                'multipath': 'none'}
        for change in ({'wwid': ''}, {'usage': 'private'}, {'size': True},
                       {'size': -1}, {'size': 2**64}, {'paths-total': 1, 'paths-active': 2},
                       {'path-list': [{'device': 'private'}]}, {'transport': 2}):
            with self.subTest(change=change):
                run.return_value = [base | change]
                self.assertIsNone(read_section('pve', 'luns')['data'])

    @patch('tools.native_san.capture_json')
    def test_controllers(self, run):
        row = {'controller': 'nvme1', 'subsysnqn': 'private', 'portal': '',
               'transport': 'tcp', 'state': 'live', 'namespaces': 2}
        run.return_value = [row, row | {'controller': 'nvme2', 'state': 'secret'}]
        self.assertEqual(read_section('pve', 'nvmeof')['data'], [
            {'transport': 'tcp', 'state': 'live', 'namespaces': 2},
            {'transport': 'tcp', 'state': 'unknown', 'namespaces': 2}])
        for invalid in ([row, row], [row | {'controller': 'secret'}],
                        [row | {'namespaces': '2'}]):
            with self.subTest(invalid=invalid):
                run.return_value = invalid
                self.assertIsNone(read_section('pve', 'nvmeof')['data'])

    @patch('tools.native_san.capture_json')
    def test_iscsi_devices(self, run):
        row = {'target': 'private', 'portal': 'private', 'state': 'logged-in',
               'devices': [{'devpath': '/dev/private', 'lun': 0}], 'session-id': 1}
        run.return_value = [row]
        self.assertEqual(read_section('pve', 'iscsi')['data'],
                         [{'state': 'logged-in', 'device-count': 1}])
        for change in ({'devices': None}, {'devices': [{'devpath': 'private', 'lun': True}]},
                       {'session-id': -1}, {'state': 'private'}):
            with self.subTest(change=change):
                run.return_value = [row | change]
                self.assertIsNone(read_section('pve', 'iscsi')['data'])

    @patch('tools.native_san.capture_json')
    def test_multipath(self, run):
        run.return_value = [{'wwid': 'private', 'alias': 'private'}]
        self.assertEqual(read_section('pve', 'multipath')['data'], [{'configured': True}])
        run.return_value *= 2
        self.assertIsNone(read_section('pve', 'multipath')['data'])

    @patch('tools.native_san.capture_json')
    def test_optional_status_fields_and_redaction(self, run):
        for section, fields in [('nvme_status', {'error': 'private'}),
                                ('iscsi_status', {'initiator-alias': 'private'})]:
            with self.subTest(section=section):
                run.return_value = {'supported': 0, **fields}
                self.assertEqual(read_section('pve', section)['data'], {'supported': False})
                run.return_value = {'supported': 1}
                self.assertEqual(read_section('pve', section)['data'], {'supported': True})
                run.return_value.update({key: 1 for key in fields})
                self.assertIsNone(read_section('pve', section)['data'])

    @patch('tools.native_san.time.monotonic')
    @patch('tools.native_san.capture_json')
    def test_shared_budget(self, run, clock):
        now = [0.0]
        clock.side_effect = lambda: now[0]

        def response(command, *, timeout):
            now[0] += 14 if timeout == 15 else timeout + 1
            return {'supported': 1} if command[2].endswith('/status') else []

        run.side_effect = response
        report = inventory('pve')
        self.assertEqual([c.kwargs['timeout'] for c in run.call_args_list], [15, 15, 15, 3])
        self.assertFalse(report['complete'])
        self.assertIsNone(report['sections']['iscsi']['data'])
        self.assertIsNone(report['sections']['multipath']['data'])
        for key in ('ownership_verified', 'identity_verified',
                    'exclusive_access_verified', 'apply_allowed'):
            self.assertIs(report[key], False)
