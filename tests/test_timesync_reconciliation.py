"""Offline native status correlation and bounded command observation."""
import json
import subprocess
import sys
import unittest
from unittest.mock import patch

import test_timesync_state_contract as fixture
from pve_toolkit_timesync import system

TASK = fixture.TASK


class ResultReconciliation(unittest.TestCase):
    """Check terminal task evidence independently of the browser."""

    setUp = fixture.TimeSyncStateContract.setUp
    execute = fixture.TimeSyncStateContract.execute

    def test_result_requires_native_success(self):
        self.execute()
        path = self.root / (fixture.TASK_ID + '.json')
        before = path.read_bytes()
        for observed in ('running', 'stopped-other', 'unavailable'):
            self.native.return_value = observed
            with self.assertRaises(TASK.ApiError) as exc:
                TASK.get_result(self.app, fixture.TASK_ID, fixture.USER, self.upid)
            self.assertEqual(exc.exception.status, 409)
        self.native.return_value = 'stopped-ok'
        self.assertEqual(TASK.get_result(self.app, fixture.TASK_ID, fixture.USER,
                                         self.upid), {'data': {'status': 'ok'}})
        self.assertEqual(path.read_bytes(), before)
        self.app.dispatch_task.assert_called_once()

    def test_unauthorized_request_never_queries_native_status(self):
        self.execute()
        with self.assertRaises(TASK.ApiError):
            TASK.get_result(self.app, fixture.TASK_ID, TASK.AuthUser('other@pam'), self.upid)
        self.native.assert_not_called()
        with self.assertRaises(TASK.ApiError):
            TASK.get_result(self.app, fixture.TASK_ID, fixture.USER, self.upid + 'x')
        self.native.assert_not_called()

    def test_reconciliation_never_allows_retention_or_replay(self):
        for state in ('pending', 'failed', 'complete'):
            report = TASK.reconcile_result({'state': state})
            self.assertEqual(report['result_available'], state == 'complete')
            self.assertFalse(report['retention_allowed'])
            self.assertFalse(report['replay_allowed'])


class NativeObservation(unittest.TestCase):
    """Exercise actual strict parser and bounded subprocess capture."""

    def setUp(self):
        self.upid = fixture.native_upid('101')
        self.row = {'upid': self.upid}
        self.data = {'upid': self.upid, 'node': 'pve01', 'pid': 1, 'pstart': 2,
                     'starttime': 3, 'type': TASK.WORKER_TYPE, 'id': '101',
                     'user': 'operator@pam', 'tokenid': 'test',
                     'status': 'stopped', 'exitstatus': 'OK'}

    def observe(self, data):
        with patch.object(TASK, 'capture_observation', return_value=json.dumps(data).encode()) as capture:
            result = TASK.native_status(self.row)
        capture.assert_called_once_with(['/usr/bin/pvesh', 'get',
                                         f'/nodes/pve01/tasks/{self.upid}/status',
                                         '--output-format', 'json'])
        return result

    def test_matching_status_and_normalized_token(self):
        self.assertEqual(self.observe(self.data), 'stopped-ok')
        self.assertEqual(self.observe({**self.data, 'status': 'running'}), 'running')
        self.assertEqual(self.observe({**self.data, 'exitstatus': 'WARNINGS: 1'}), 'stopped-other')
        self.assertEqual(self.observe({**self.data, 'exitstatus': None}), 'unavailable')

    def test_native_owner_must_match_exact_token(self):
        for change in ({'user': 'other@pam'}, {'tokenid': 'other'}, {'tokenid': None},
                       {'tokenid': True}, {'user': 'operator@pam!test'}):
            with self.subTest(change=change):
                self.assertEqual(self.observe({**self.data, **change}), 'unavailable')
        missing = {key: value for key, value in self.data.items() if key != 'tokenid'}
        self.assertEqual(self.observe(missing), 'unavailable')
        self.assertEqual(self.observe({**missing, 'user': 'operator@pam!test'}), 'stopped-ok')

    def test_native_non_token_owner(self):
        self.upid = fixture.native_upid('101', user='operator@pam')
        self.row = {'upid': self.upid}
        data = {key: value for key, value in self.data.items() if key != 'tokenid'}
        data['upid'] = self.upid
        self.assertEqual(self.observe(data), 'stopped-ok')
        self.assertEqual(self.observe({**data, 'tokenid': 'test'}), 'unavailable')
        self.assertEqual(self.observe({**data, 'user': 'other@pam'}), 'unavailable')

    def test_mismatch_or_invalid_shape(self):
        for field in ('upid', 'node', 'pid', 'pstart', 'starttime', 'type', 'id'):
            with self.subTest(field=field):
                self.assertEqual(self.observe({**self.data, field: 'wrong'}), 'unavailable')
        self.assertEqual(self.observe({**self.data, 'pid': True}), 'unavailable')
        self.assertEqual(self.observe([]), 'unavailable')

    def test_invalid_json_or_capture_failure(self):
        for raw in (b'{"a":1,"a":2}', b'\xff', b'{"n":1e999}'):
            with patch.object(TASK, 'capture_observation', return_value=raw):
                self.assertEqual(TASK.native_status(self.row), 'unavailable')
        for error in (TimeoutError(), subprocess.TimeoutExpired('pvesh', 1), system.CommandError()):
            with patch.object(TASK, 'capture_observation', side_effect=error):
                self.assertEqual(TASK.native_status(self.row), 'unavailable')

    def test_real_capture_success_and_limits(self):
        def cmd(code):
            return [sys.executable, '-c', code]
        self.assertEqual(system.capture_observation(cmd('print("ok")')), b'ok\n')
        with self.assertRaises(ValueError):
            system.capture_observation(cmd('print("x" * 10000)'), limit=128)
        with self.assertRaises((TimeoutError, subprocess.TimeoutExpired)):
            system.capture_observation(cmd('import time; time.sleep(10)'), timeout=0.1)
        with self.assertRaises(system.CommandError):
            system.capture_observation(cmd('raise SystemExit(1)'))
