"""Test exact QA GET acquisition and held legacy mutation boundaries."""
import importlib
import sys
import time
import unittest
from unittest.mock import Mock, patch

from test_qa_migration_boundary import ROOT, SUPPORT as support

readiness = importlib.import_module('qa_readiness')
CORE = ROOT / 'source/pve9/pve-toolkit-core/usr/share/pve-toolkit'
with patch.object(sys, 'path', [str(CORE), *sys.path]):
    admission = importlib.import_module('qa_admission')

JOB = 'a' * 32


class NativeAcquisitionTests(unittest.TestCase):
    """No native PVE commands or mutations are executed by these tests."""

    def test_exact_get_routes(self):
        cases = [('/cluster/resources', ['--type', 'node'], b'[]'),
                 ('/cluster/status', None, b'[]'),
                 ('/nodes/pve/scan/pve-toolkit-qa-status', [], b'{}'),
                 ('/nodes/pve/scan/pve-toolkit-qa-run-status',
                  ['--job', JOB], b'{}')]
        for path, params, raw in cases:
            with self.subTest(path=path), patch.object(
                    readiness, '_capture_probe', return_value=raw) as capture:
                support.pvesh_json(path, params, timeout=20)
                argv, deadline, limit = capture.call_args.args
                self.assertEqual(argv, ['/usr/bin/pvesh', 'get', path,
                                        '--output-format', 'json', *(params or [])])
                self.assertLessEqual(deadline - time.monotonic(), 8)
                self.assertEqual(limit, 4 * 1024 * 1024)

    def test_denied_routes_never_spawn(self):
        cases = [('/cluster/resources', None),
                 ('/cluster/resources', ['--type', 'vm']),
                 ('/cluster/status', ['--output-format', 'yaml']),
                 ('/nodes/../scan/pve-toolkit-qa-status', None),
                 ('/nodes/pve/scan/pve-toolkit-qa-campaign-reset', None),
                 ('/nodes/pve/scan/pve-toolkit-qa-run-status', ['--job', 'bad']),
                 ('/nodes/pve/scan/pve-toolkit-qa-run-status',
                  ['--job', JOB, '--automation-summary', '1']),
                 ('/nodes/pve/scan/pve-toolkit-qa-status', ('--job', JOB)),
                 ('/cluster/status\n', None)]
        with patch.object(readiness, '_capture_probe') as capture:
            for path, params in cases:
                with self.subTest(path=path, params=params), self.assertRaises(ValueError):
                    support.pvesh_json(path, params)
            capture.assert_not_called()

    def test_invalid_timeout_never_spawn(self):
        with patch.object(readiness, '_capture_probe') as capture:
            for value in (True, 0, -1, float('nan'), float('inf'), 21, '8'):
                with self.subTest(value=value), self.assertRaises(ValueError):
                    support.pvesh_json('/cluster/status', timeout=value)
            capture.assert_not_called()

    def test_response_schema_and_redaction(self):
        for raw in (b'{}', b'null', b'[{"key":1,"key":2}]', b'[NaN]',
                    b'[1e999]', b'\xff', b'[' + b'0,' * 4096 + b'0]'):
            with self.subTest(raw=raw[:20]), patch.object(
                    readiness, '_capture_probe', return_value=raw):
                with self.assertRaisesRegex(RuntimeError, '^QA native observation unavailable or invalid$'):
                    support.pvesh_json('/cluster/status')
        with patch.object(readiness, '_capture_probe', side_effect=OSError('private')):
            with self.assertRaisesRegex(RuntimeError, '^QA native observation unavailable or invalid$'):
                support.pvesh_json('/cluster/status')

    def test_late_response_refused(self):
        with patch.object(readiness, '_capture_probe', return_value=b'[]'), \
                patch.object(readiness, '_remaining', side_effect=TimeoutError):
            with self.assertRaises(RuntimeError):
                support.pvesh_json('/cluster/status')

    def test_node_api_rejects_locator_and_failed_response(self):
        with patch.object(support, 'pvesh_json') as get:
            for node, endpoint in (('a/b', 'pve-toolkit-qa-status'),
                                   ('pve', 'other'), (None, 'pve-toolkit-qa-status')):
                with self.subTest(node=node, endpoint=endpoint), self.assertRaises(ValueError):
                    support.node_api(node, endpoint)
            get.assert_not_called()
        with patch.object(support, 'pvesh_json', return_value={'ok': False, 'error': 'secret'}):
            with self.assertRaisesRegex(RuntimeError, '^QA native observation unavailable or invalid$'):
                support.node_api('pve', 'pve-toolkit-qa-status')

    def test_cluster_census_strict(self):
        rows = [{'node': 'b', 'status': 'offline'},
                {'node': 'a', 'status': 'online', 'online': 1}]
        with patch.object(support, 'pvesh_json', return_value=rows):
            self.assertEqual(support.cluster_node_state(),
                             {'configured': ['a', 'b'], 'online': ['a']})
        for invalid in ([], rows + rows, [{'node': 'a', 'online': 1}],
                        [{'node': 'a', 'status': 'online', 'online': 0}],
                        [{'node': 'a', 'status': 'bad'}]):
            with self.subTest(rows=invalid), patch.object(
                    support, 'pvesh_json', return_value=invalid):
                with self.assertRaises(RuntimeError):
                    support.cluster_node_state()

    def test_archive_never_ready(self):
        with patch.object(support, 'cluster_node_state', return_value={
                'configured': ['a'], 'online': ['a']}):
            result = support.archive_readiness()
        self.assertFalse(result['ready'])
        self.assertIsNone(result['configured_nodes'])
        self.assertFalse(result['cluster_visibility_verified'])

    def test_mutation_boundaries_no_io(self):
        with patch.object(support.subprocess, 'Popen') as spawn, \
                patch.object(support, 'write_cluster_summary') as summary, \
                patch.object(support, 'cluster_node_state') as census:
            self.assertFalse(support.support_bundle('a')['ok'])
            self.assertFalse(support.build_cluster_archive('[]')['ok'])
            with self.assertRaisesRegex(RuntimeError, 'bridge is held'):
                admission.bridge(support, 'qa-reset', 'old')
            spawn.assert_not_called()
            summary.assert_not_called()
            census.assert_not_called()

    def test_admission_shared_budget(self):
        q = Mock()
        with self.assertRaises(RuntimeError):
            admission.api(q, 'a', 'pve-toolkit-qa-status', time.monotonic() - 1)
        q.node_api.assert_not_called()
        admission.api(q, 'a', 'pve-toolkit-qa-status', time.monotonic() + 2)
        self.assertLessEqual(q.node_api.call_args.kwargs['timeout'], 2)

    def test_unbound_runner_does_not_read_or_wait(self):
        proc, out, err = Mock(), Mock(), Mock()
        with patch.object(support.Path, 'read_text') as read, \
                patch.object(support.Path, 'stat') as stat:
            self.assertEqual(support.runner_result(proc, out, err, 0),
                             (1, {}, 'QA runner result acquisition is held'))
            self.assertEqual(proc.mock_calls, [])
            self.assertEqual(out.mock_calls, [])
            self.assertEqual(err.mock_calls, [])
            read.assert_not_called()
            stat.assert_not_called()

    def test_held_runner_never_starts_or_deletes_progress(self):
        state = {'job': JOB, 'status': 'running'}
        with patch.object(support.subprocess, 'Popen') as spawn, \
                patch.object(support, 'progress_path') as progress, \
                patch.object(support, 'persist_job') as persist:
            self.assertEqual(support.run_runner(state),
                             (1, {}, 'QA runner execution is held'))
            with self.assertRaisesRegex(RuntimeError, 'progress acquisition is held'):
                support.sync_runner_progress(state)
            spawn.assert_not_called()
            progress.assert_not_called()
            persist.assert_not_called()
        self.assertEqual(state, {'job': JOB, 'status': 'running'})

    def test_held_workers_do_not_open_or_rewrite_retained_jobs(self):
        with patch.object(support, 'job_lock') as lock, \
                patch.object(support, 'read_job') as read, \
                patch.object(support, 'persist_job') as persist:
            for worker in (support.worker, support.archive_worker):
                with self.subTest(worker=worker.__name__), self.assertRaises(RuntimeError):
                    worker(JOB)
            lock.assert_not_called()
            read.assert_not_called()
            persist.assert_not_called()
