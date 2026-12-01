"""Check coherent local QA observation and legacy mutation refusal."""
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from test_qa_native_acquisition import admission, support


class AggregateStatusTests(unittest.TestCase):
    """Never infer lifecycle authority from an observed job status."""

    def test_single_scan_including_multiple_active_claims(self):
        rows = [
            {'job': 'a' * 32, 'status': 'done'},
            {'job': 'b' * 32, 'status': 'running'},
            {'job': 'c' * 32, 'status': 'queued'},
            {'job': 'd' * 32, 'status': 'starting',
             'kind': support.ARCHIVE_KIND},
        ]
        with patch.object(support, '_scan_jobs', return_value=rows) as scan, \
                patch.object(support, 'compatibility', return_value={}), \
                patch.object(admission, 'retained', return_value={}):
            result = support.status()
        scan.assert_called_once_with()
        self.assertEqual(result['latest']['job'], 'a' * 32)
        self.assertEqual(result['active']['job'], 'b' * 32)
        self.assertEqual(result['archive_active']['job'], 'd' * 32)
        self.assertEqual(result['active_claim_counts'], {
            support.QUALIFICATION_KIND: 2, support.ARCHIVE_KIND: 1})
        self.assertEqual(result['retained_job_count'], 4)
        self.assertTrue(result['multiple_active_claims'])
        self.assertFalse(result['lifecycle_verified'])
        self.assertTrue(result['removal_held'])
        self.assertNotIn('lifecycle_verified', rows[0])

    def test_empty_census_is_not_removal_authority(self):
        with patch.object(support, '_scan_jobs', return_value=[]) as scan, \
                patch.object(support, 'compatibility', return_value={}), \
                patch.object(admission, 'retained', return_value={}):
            result = support.status()
        scan.assert_called_once_with()
        self.assertIsNone(result['active'])
        self.assertIsNone(result['archive_active'])
        self.assertFalse(result['latest']['lifecycle_verified'])
        self.assertTrue(result['removal_held'])
        self.assertFalse(result['multiple_active_claims'])

    def test_invalid_census_never_projects_partial_status(self):
        with patch.object(support, '_scan_jobs', side_effect=RuntimeError), \
                patch.object(support, 'compatibility', return_value={}), \
                patch.object(admission, 'retained', return_value={}):
            with self.assertRaises(RuntimeError):
                support.status()

    def test_removal_refuses_without_any_observation(self):
        with patch.object(admission, 'retained') as retained, \
                patch.object(support, '_scan_jobs') as scan, \
                patch.object(support, 'job_lock') as lock, \
                patch.object(Path, 'open') as opened:
            for call in (support.removal_check,
                         lambda: admission.removal_guard(support)):
                with self.subTest(call=call), self.assertRaisesRegex(
                        RuntimeError, 'removal and upgrade are held'):
                    call()
            for operation in (retained, scan, lock, opened):
                operation.assert_not_called()


class DirectMutationBoundaryTests(unittest.TestCase):
    """Guard direct helper calls independently of compatibility checks."""

    def test_launch_and_registration_refuse_before_io(self):
        state, proc = {}, Mock()
        calls = [(support.start, ('', False, False, '')),
                 (support.reserve_start, ('a' * 32, '', '', {}, 'node')),
                 (support.launch_worker, ('a' * 32,)),
                 (support.launch_archive_worker, ('a' * 32,)),
                 (support.start_cluster_archive, ('[]',)),
                 (support.register_worker, (state, proc)),
                 (support.bind_runner, (state, proc)),
                 (admission.start, (support, '', '', False, False, '')),
                 (admission.reset, (support, 'RESET'))]
        with patch.object(support.subprocess, 'Popen') as spawn, \
                patch.object(support, 'require_compatible') as compatible, \
                patch.object(admission, 'inspect') as inspect, \
                patch.object(Path, 'mkdir') as mkdir:
            for call, args in calls:
                with self.subTest(call=call.__name__), self.assertRaisesRegex(
                        RuntimeError, 'held'):
                    call(*args)
            for operation in (spawn, compatible, inspect, mkdir):
                operation.assert_not_called()
        self.assertEqual(state, {})
        self.assertEqual(proc.mock_calls, [])

    def test_write_and_signal_helpers_refuse_before_io(self):
        calls = [(support.atomic_write, (Path('/unused'), {})),
                 (support.job_lock, ()),
                 (support.log_event, ('action', 'message')),
                 (support.rotate_log, ()),
                 (support.write_cluster_summary, ([], {})),
                 (support.terminate_process_group, ({'pid': 99},)),
                 (support.terminate_job_processes, ({'pid': 99},))]
        with patch.object(Path, 'open') as opened, \
                patch.object(Path, 'mkdir') as mkdir, \
                patch.object(support.os, 'killpg') as kill, \
                patch.object(support, 'process_matches') as matches:
            for call, args in calls:
                with self.subTest(call=call.__name__), self.assertRaisesRegex(
                        RuntimeError, 'held'):
                    call(*args)
            for operation in (opened, mkdir, kill, matches):
                operation.assert_not_called()
