"""Test the isolated Time Sync result namespace without host or guest commands."""
import importlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
MODULES = ROOT / ('source/pve9/pve-toolkit-timesync/usr/lib/python3/dist-packages')
sys.path.insert(0, str(MODULES))
TASK = importlib.import_module('pve_toolkit_timesync.task_runner')
TASK_ID = 'a' * 64
USER = TASK.AuthUser('operator@pam!test')


def native_upid(vmid='', node='pve01', user=USER.userid):
    return f'UPID:{node}:00000001:00000002:00000003:{TASK.WORKER_TYPE}:{vmid}:{user}:'


class TimeSyncStateContract(unittest.TestCase):
    """Verify new schema, fresh reservation and fail-closed read behavior."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.parent = Path(self.temp.name)
        self.root = self.parent / 'results-v1'
        self.addCleanup(patch.stopall)
        patch.object(TASK, 'TASK_ROOT', self.root).start()
        self.app = Mock(node='pve01')
        self.app.dispatch_task.return_value = (200, {'data': {'status': 'ok'}})
        patch.object(TASK, 'ApiApplication', return_value=self.app).start()
        self.acl = patch.object(TASK, 'authorize', return_value=True).start()
        self.native = patch.object(TASK, 'native_status', return_value='stopped-ok').start()
        self.vm_acl = patch.object(TASK, 'authorize_vm', return_value=True).start()

    def execute(self, action='host.inspect', vmid=''):
        """Run a mocked task through the real result store."""
        self.upid = native_upid(vmid)
        return TASK.execute(action, vmid, {}, USER.userid, TASK_ID, self.upid)

    def test_new_record_and_legacy_isolation(self):
        """Do not read, overwrite or remove any record in the old namespace."""
        old = self.parent / 'task-results'
        old.mkdir()
        legacy = old / (TASK_ID + '.json')
        legacy.write_text('{"legacy":true}')
        self.assertEqual(self.execute(), TASK.get_result(self.app, TASK_ID, USER, self.upid))
        row = json.loads((self.root / (TASK_ID + '.json')).read_text())
        self.assertEqual(row['schema'], TASK.SCHEMA)
        self.assertEqual(row['node'], 'pve01')
        self.assertEqual(row['state'], 'complete')
        self.assertEqual(legacy.read_text(), '{"legacy":true}')

    def test_duplicate_reservation_refuses_before_dispatch(self):
        """A repeated identifier must not rerun a possibly mutating command."""
        self.execute()
        with self.assertRaises(ValueError):
            self.execute()
        self.app.dispatch_task.assert_called_once()

    def test_wrong_node_owner_and_revoked_permissions(self):
        """Require exact scope, full token identity and current ACL."""
        self.execute('vm.inspect', '101')
        for app, user, status in ((Mock(node='other'), USER, 404),
                                   (self.app, TASK.AuthUser('operator@pam'), 403)):
            with self.assertRaises(TASK.ApiError) as exc:
                TASK.get_result(app, TASK_ID, user, self.upid)
            self.assertEqual(exc.exception.status, status)
        self.vm_acl.return_value = False
        with self.assertRaises(TASK.ApiError) as exc:
            TASK.get_result(self.app, TASK_ID, USER, self.upid)
        self.assertEqual(exc.exception.status, 403)

    def test_symlink_root_refuses_before_dispatch(self):
        """Never adopt another directory via a symbolic link."""
        old = self.parent / 'other'
        old.mkdir(mode=0o700)
        self.root.symlink_to(old, target_is_directory=True)
        with self.assertRaises(OSError):
            self.execute()
        self.app.dispatch_task.assert_not_called()
        self.assertEqual(list(old.iterdir()), [])

    def test_bad_records_are_not_returned(self):
        """Reject unknown schema, duplicate fields, overflow, oversized and links."""
        self.execute()
        path = self.root / (TASK_ID + '.json')
        for data in ('{}', '{"schema":1,"schema":2}', '{"number":1e999}',
                     ' ' * (TASK.MAX_BYTES + 1)):
            path.write_text(data)
            with self.assertRaises(TASK.ApiError) as exc:
                TASK.get_result(self.app, TASK_ID, USER, self.upid)
            self.assertEqual(exc.exception.status, 404)
        path.unlink()
        target = self.parent / 'outside'
        target.write_text('{}')
        path.symlink_to(target)
        with self.assertRaises(TASK.ApiError):
            TASK.get_result(self.app, TASK_ID, USER, self.upid)

    def test_capacity_refuses_without_pruning(self):
        """A full namespace blocks before executing and preserves all files."""
        self.root.mkdir(mode=0o700)
        existing = self.root / 'unrecognized'
        existing.write_text('preserve')
        with patch.object(TASK, 'MAX_RECORDS', 1), self.assertRaises(ValueError):
            self.execute()
        self.app.dispatch_task.assert_not_called()
        self.assertEqual(existing.read_text(), 'preserve')

    def test_failure_is_not_a_successful_result(self):
        """Failure records omit exception details and cannot be exported."""
        self.app.dispatch_task.side_effect = RuntimeError('private diagnostic')
        with self.assertRaises(RuntimeError):
            self.execute()
        path = self.root / (TASK_ID + '.json')
        self.assertNotIn('private diagnostic', path.read_text())
        with self.assertRaises(TASK.ApiError) as exc:
            TASK.get_result(self.app, TASK_ID, USER, self.upid)
        self.assertEqual(exc.exception.status, 409)

    def test_node_inspection_rechecks_vm_scope(self):
        """Revoked guest visibility removes only the corresponding row."""
        self.app.dispatch_task.return_value = (200, {'data': [{'vmid': 101}, {'vmid': 102}]})
        self.execute('node.inspect')
        self.vm_acl.side_effect = lambda user, vmid, write: vmid == 102
        self.assertEqual(TASK.get_result(self.app, TASK_ID, USER, self.upid), {'data': [{'vmid': 102}]})

    def test_result_write_failure_preserves_reservation(self):
        """Do not retry execution after an oversized successful response."""
        self.app.dispatch_task.return_value = (200, {'data': 'x' * TASK.MAX_BYTES})
        with self.assertRaises(ValueError):
            self.execute()
        path = self.root / (TASK_ID + '.json')
        self.assertEqual(json.loads(path.read_text())['state'], 'pending')
        with self.assertRaises(ValueError):
            self.execute()
        self.app.dispatch_task.assert_called_once()
