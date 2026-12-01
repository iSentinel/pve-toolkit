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
        return lambda route, **kwargs: routes[route]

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
        self.assertEqual(read.call_count, 4)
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

    def observe_transition(self, route, final):
        """Return one changed endpoint response, leaving other GETs intact."""
        default = self.fake_routes()
        responses = iter([default(route), final])

        def read(path, **kwargs):
            return next(responses) if path == route else default(path)

        with patch('tools.storage_node_observation.read_list', side_effect=read):
            return observe('test')

    def test_same_type_config_change_is_inconsistent(self):
        result = self.observe_transition('/storage', [
            {'storage': 'test', 'type': 'custom-kind', 'password': 'new-secret'}])
        self.assertEqual(result['state'], 'inconsistent')
        self.assertEqual(result['stability'], 'configuration_changed')
        self.assertFalse(result['complete'])
        self.assertFalse(result['apply_allowed'])
        self.assertNotIn('secret', json.dumps(result))
        self.assertNotIn('private', json.dumps(result))

    def test_config_reorder_is_corroborated(self):
        result = self.observe_transition('/storage', [
            {'password': 'private', 'type': 'custom-kind', 'storage': 'test'},
            {'storage': 'unrelated', 'type': 'dir'}])
        self.assertEqual(result['stability'], 'corroborated')
        self.assertTrue(result['complete'])

    def test_config_disappearance_or_bad_response_is_partial(self):
        for final, reason in [(None, 'configuration_unavailable'),
                              ([], 'configuration_not_observed'),
                              ([{'storage': 'test'}] * 2, 'configuration_unavailable')]:
            with self.subTest(final=final):
                result = self.observe_transition('/storage', final)
                self.assertEqual(result['stability'], reason)
                self.assertEqual(result['state'], 'partial')
                self.assertFalse(result['complete'])

    def test_membership_change_or_loss(self):
        for final, reason in [(None, 'membership_unavailable'),
                              ([{'node': 'node-a', 'status': 'online'}],
                               'membership_changed'),
                              ([{'node': 'node-a', 'status': 'online'},
                                {'node': 'node-b', 'status': 'offline'}],
                               'membership_changed')]:
            with self.subTest(reason=reason):
                result = self.observe_transition('/nodes', final)
                self.assertEqual(result['stability'], reason)
                self.assertFalse(result['complete'])

    def test_membership_reordering_is_corroborated(self):
        result = self.observe_transition('/nodes', [
            {'node': 'node-b', 'status': 'online'},
            {'node': 'node-a', 'status': 'online'}])
        self.assertEqual(result['stability'], 'corroborated')
        self.assertTrue(result['complete'])

    def test_config_value_type_change_is_not_equal(self):
        from tools.storage_node_observation import config_snapshot
        self.assertNotEqual(config_snapshot({'x': True}), config_snapshot({'x': 1}))
        self.assertNotEqual(config_snapshot({'x': 1}), config_snapshot({'x': 1.0}))
        self.assertIsNone(config_snapshot({'x': float('nan')}))

    def test_late_final_response_never_completes(self):
        now = [100.0]
        default = self.fake_routes()
        calls = []

        def read(route, *, timeout):
            calls.append((route, timeout))
            if route == '/storage' and len(calls) > 1:
                now[0] = 146.0
            return default(route)

        with patch('tools.storage_node_observation.time.monotonic',
                   side_effect=lambda: now[0]), patch(
                       'tools.storage_node_observation.read_list', side_effect=read):
            result = observe('test')
        self.assertEqual(result['state'], 'deadline_exceeded')
        self.assertFalse(result['complete'])
        self.assertTrue(all(0 < timeout <= 15 for _, timeout in calls))

    def test_expired_budget_prevents_queued_gets(self):
        from tools.storage_node_observation import collect_nodes
        nodes = {f'n{i}': 'online' for i in range(8)}
        with patch('tools.storage_node_observation.time.monotonic', return_value=46), patch(
                'tools.storage_node_observation.read_list') as read:
            result = collect_nodes(nodes, 'test', 'dir', 45)
        read.assert_not_called()
        self.assertTrue(all(row['state'] == 'deadline_exceeded' for row in result))

    def test_remaining_budget_passed_to_get(self):
        from tools.storage_node_observation import read_bounded
        with patch('tools.storage_node_observation.time.monotonic', return_value=42), patch(
                'tools.storage_node_observation.read_list', return_value=[]) as read:
            self.assertEqual(read_bounded('/nodes', 45), [])
        read.assert_called_once_with('/nodes', timeout=3)
