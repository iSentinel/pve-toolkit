"""Offline coverage for bounded native storage observations."""
import json
import subprocess
import unittest
from unittest.mock import patch

from tools.storage_node_observation import observe, read_list


class NodeObservationTests(unittest.TestCase):
    """Separate storage status from compatibility and mutation admission."""

    @staticmethod
    def fake_routes(**overrides):
        """Return a default cluster fixture with injectable per-route failures."""
        routes = {'/storage': [{'storage': 'test', 'type': 'custom-kind',
                                'password': 'private'}],
                  '/nodes': [{'node': 'node-a', 'status': 'online'},
                             {'node': 'node-b', 'status': 'online'}],
                  '/nodes/node-a/storage': [{'storage': 'test', 'type': 'custom-kind',
                                             'active': 1, 'enabled': 1}],
                  '/nodes/node-b/storage': [{'storage': 'test', 'type': 'custom-kind',
                                             'active': 0, 'enabled': 1}]}
        routes.update(overrides)
        return lambda route: routes[route]

    def test_custom_backend_mixed_status(self):
        with patch('tools.storage_node_observation.read_list', side_effect=self.fake_routes()):
            result = observe('test')
        self.assertEqual([row['state'] for row in result['nodes']], ['active', 'inactive'])
        self.assertTrue(result['complete'])
        self.assertFalse(result['compatibility_verified'])
        self.assertFalse(result['apply_allowed'])
        self.assertNotIn('private', json.dumps(result))

    def test_offline_node_not_contacted(self):
        routes = self.fake_routes(**{'/nodes': [{'node': 'node-a', 'status': 'offline'},
                                               {'node': 'node-b', 'status': 'unknown'}]})
        with patch('tools.storage_node_observation.read_list', side_effect=routes) as read:
            result = observe('test')
        self.assertEqual(read.call_count, 2)
        self.assertEqual([r['state'] for r in result['nodes']], ['node_offline', 'node_unknown'])
        self.assertFalse(result['complete'])

    def test_missing_not_absence(self):
        routes = self.fake_routes(**{'/nodes/node-b/storage': []})
        with patch('tools.storage_node_observation.read_list', side_effect=routes):
            result = observe('test')
        self.assertEqual(result['nodes'][1]['state'], 'not_observed')
        self.assertEqual(result['state'], 'partial')

    def test_type_mismatch(self):
        routes = self.fake_routes(**{'/nodes/node-b/storage': [{'storage': 'test', 'type': 'lvm'}]})
        with patch('tools.storage_node_observation.read_list', side_effect=routes):
            result = observe('test')
        self.assertEqual(result['nodes'][1]['state'], 'type_mismatch')
        self.assertFalse(result['complete'])

    def test_duplicate_node_rejected(self):
        routes = self.fake_routes(**{'/nodes': [{'node': 'node-a', 'status': 'online'}] * 2})
        with patch('tools.storage_node_observation.read_list', side_effect=routes) as read:
            result = observe('test')
        self.assertEqual(read.call_count, 2)
        self.assertEqual(result['state'], 'node_inventory_unavailable')

    def test_duplicate_storage_configuration_rejected(self):
        routes = self.fake_routes(**{'/storage': [{'storage': 'test', 'type': 'lvm'}] * 2})
        with patch('tools.storage_node_observation.read_list', side_effect=routes) as read:
            result = observe('test')
        self.assertEqual(read.call_count, 1)
        self.assertEqual(result['state'], 'invalid_response')

    def test_failure_preserves_independent_node(self):
        with patch('tools.storage_node_observation.read_list', side_effect=self.fake_routes(**{
                '/nodes/node-b/storage': None})):
            result = observe('test')
        self.assertEqual([r['state'] for r in result['nodes']], ['active', 'unavailable'])
        self.assertFalse(result['complete'])

    def test_invalid_identity_never_dispatches(self):
        with patch('tools.storage_node_observation.read_list') as read:
            with self.assertRaises(ValueError):
                observe('../bad')
            read.assert_not_called()

    def test_fixed_get_command(self):
        with patch('tools.storage_node_observation.capture_json', return_value=[]) as run:
            self.assertEqual(read_list('/nodes'), [])
        self.assertEqual(run.call_args.args[0], ['/usr/bin/pvesh', 'get', '/nodes',
                                                 '--output-format', 'json'])
        self.assertEqual(run.call_args.kwargs['timeout'], 15)

    def test_disabled_storage_not_active(self):
        routes = self.fake_routes(**{'/nodes/node-b/storage': [{'storage': 'test',
                         'type': 'custom-kind', 'enabled': 0, 'active': 1}]})
        with patch('tools.storage_node_observation.read_list', side_effect=routes):
            result = observe('test')
        self.assertEqual(result['nodes'][1]['state'], 'disabled')
        self.assertFalse(result['apply_allowed'])

    def test_invalid_flag_not_coerced(self):
        routes = self.fake_routes(**{'/nodes/node-b/storage': [{'storage': 'test',
                         'type': 'custom-kind', 'enabled': '0', 'active': 1}]})
        with patch('tools.storage_node_observation.read_list', side_effect=routes):
            result = observe('test')
        self.assertEqual(result['nodes'][1]['state'], 'invalid_response')

    def test_oversized_census_rejected(self):
        routes = self.fake_routes(**{'/nodes': [{'node': f'n{i}', 'status': 'online'}
                                               for i in range(33)]})
        with patch('tools.storage_node_observation.read_list', side_effect=routes) as read:
            result = observe('test')
        self.assertEqual(read.call_count, 2)
        self.assertFalse(result['complete'])
