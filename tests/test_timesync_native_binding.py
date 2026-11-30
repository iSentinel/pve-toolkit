"""Offline qualification of native worker and result identity correlation."""
import json
import unittest
from unittest.mock import patch

import test_timesync_state_contract as fixture

TASK = fixture.TASK
APP = TASK.ApiApplication


class NativeTaskBinding(unittest.TestCase):
    """Require exact UPID scope before dispatch and result retrieval."""

    setUp = fixture.TimeSyncStateContract.setUp
    execute = fixture.TimeSyncStateContract.execute

    def test_scope_mismatch_prevents_dispatch(self):
        valid = fixture.native_upid('101')
        for invalid in (None, valid.replace('pve01', 'other'),
                        valid.replace('!test', '!other'),
                        valid.replace(':101:', ':102:'),
                        valid.replace(TASK.WORKER_TYPE, 'oldtype'),
                        valid.replace('00000001', '00000000'), valid + '\n'):
            with self.subTest(upid=invalid), self.assertRaises(ValueError):
                TASK.execute('vm.inspect', '101', {}, fixture.USER.userid,
                             fixture.TASK_ID, invalid)
        self.app.dispatch_task.assert_not_called()
        self.assertFalse(self.root.exists())

    def test_exact_native_result(self):
        self.execute('vm.inspect', '101')
        row = json.loads((self.root / (fixture.TASK_ID + '.json')).read_text())
        self.assertEqual(row['upid'], self.upid)
        with self.assertRaises(TASK.ApiError) as exc:
            TASK.get_result(self.app, fixture.TASK_ID, fixture.USER,
                            self.upid.replace('00000001', '00000004'))
        self.assertEqual(exc.exception.status, 404)
        self.assertEqual(TASK.get_result(self.app, fixture.TASK_ID, fixture.USER,
                                         self.upid), {'data': {'status': 'ok'}})

    def test_old_schema_not_adopted_or_replayed(self):
        self.execute()
        path = self.root / (fixture.TASK_ID + '.json')
        row = json.loads(path.read_text())
        row['schema'] = 'pve-toolkit/timesync-task/1'
        del row['upid']
        path.write_text(json.dumps(row))
        with self.assertRaises(TASK.ApiError):
            TASK.get_result(self.app, fixture.TASK_ID, fixture.USER, self.upid)
        with self.assertRaises(ValueError):
            self.execute()
        self.app.dispatch_task.assert_called_once()
        self.assertEqual(json.loads(path.read_text()), row)

    def test_api_requires_exact_binding_query(self):
        self.execute()
        route = '/tasks/' + fixture.TASK_ID
        for query in ({}, {'upid': []}, {'upid': [self.upid, self.upid]},
                      {'upid': [self.upid], 'extra': ['x']}):
            with self.assertRaises(TASK.ApiError):
                APP._dispatch_local(self.app, 'GET', route, {}, query, fixture.USER)
        self.assertEqual(APP._dispatch_local(self.app, 'GET', route, {},
                         {'upid': [self.upid]}, fixture.USER),
                         (200, {'data': {'status': 'ok'}}))

    def test_native_parser_accepts_nine_digit_start_ticks(self):
        upid = fixture.native_upid().replace('00000002', '100000002')
        TASK.validate_upid(upid, 'pve01', fixture.USER.userid, '')

    def test_worker_callback_passes_native_upid(self):
        file = fixture.ROOT / ('source/pve9/pve-toolkit-timesync/usr/share/'
                              'pve-toolkit/optional-api/TimeSyncTasks.pm')
        text = file.read_text()
        self.assertIn("fork_worker('pvetoolkittimesync'", text)
        self.assertIn('my ($worker_upid) = @_;', text)
        self.assertIn("'--upid', $worker_upid", text)
