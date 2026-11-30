"""Exercise competing name publication and retained snapshot checks."""
import json
import os
import unittest
from unittest.mock import patch

import test_timesync_state_contract as fixture

TASK = fixture.TASK


class RecordStability(unittest.TestCase):
    """Use real disposable filesystem operations and mocked native tasks."""

    setUp = fixture.TimeSyncStateContract.setUp
    execute = fixture.TimeSyncStateContract.execute

    def record_path(self):
        """Return the isolated result filename."""
        return self.root / (fixture.TASK_ID + '.json')

    def replace_same_bytes(self):
        """Replace the pathname with a new owned inode of equal content."""
        path = self.record_path()
        replacement = self.root / 'replacement'
        replacement.write_bytes(path.read_bytes())
        replacement.chmod(0o600)
        replacement.replace(path)

    def test_competitor_appears_before_link(self):
        """A competing publication is not overwritten or dispatched."""
        real_link = os.link

        def link(*args, **kwargs):
            self.record_path().write_bytes(b'foreign')
            self.record_path().chmod(0o600)
            return real_link(*args, **kwargs)

        with patch.object(TASK.os, 'link', side_effect=link), self.assertRaises(ValueError):
            self.execute()
        self.assertEqual(self.record_path().read_bytes(), b'foreign')
        self.assertEqual(list(self.root.iterdir()), [self.record_path()])
        self.app.dispatch_task.assert_not_called()

    def test_replaced_pending_cannot_finish(self):
        """A byte-identical replacement does not inherit worker ownership."""
        def dispatch(*args):
            self.replace_same_bytes()
            return 200, {'data': {}}

        self.app.dispatch_task.side_effect = dispatch
        with self.assertRaises(ValueError):
            self.execute()
        self.assertEqual(json.loads(self.record_path().read_bytes())['state'], 'pending')
        self.app.dispatch_task.assert_called_once()

    def test_replaced_result_during_native_observation(self):
        """Do not release stale results after a native task observation."""
        self.execute()

        def native(row):
            self.replace_same_bytes()
            return 'stopped-ok'

        self.native.side_effect = native
        with self.assertRaises(TASK.ApiError) as error:
            TASK.get_result(self.app, fixture.TASK_ID, fixture.USER, self.upid)
        self.assertEqual(error.exception.status, 409)

    def test_revoked_acl_during_native_observation(self):
        """Recheck permissions after native status before delivery."""
        self.execute()

        def native(row):
            self.acl.return_value = False
            return 'stopped-ok'

        self.native.side_effect = native
        with self.assertRaises(TASK.ApiError) as error:
            TASK.get_result(self.app, fixture.TASK_ID, fixture.USER, self.upid)
        self.assertEqual(error.exception.status, 403)

    def test_directory_replaced_after_dispatch(self):
        """Do not complete against a replacement namespace."""
        def dispatch(*args):
            old = self.parent / 'old'
            self.root.rename(old)
            self.root.mkdir(mode=0o700)
            path = self.record_path()
            path.write_bytes((old / path.name).read_bytes())
            path.chmod(0o600)
            return 200, {'data': {}}

        self.app.dispatch_task.side_effect = dispatch
        with self.assertRaises(ValueError):
            self.execute()
        self.assertEqual(json.loads(self.record_path().read_bytes())['state'], 'pending')

    def test_path_changed_during_read(self):
        """Reject a pathname no longer matching the opened descriptor."""
        self.execute()
        real_stat = os.stat

        def stat_path(path, *args, **kwargs):
            if path == self.record_path().name and kwargs.get('dir_fd') is not None:
                self.replace_same_bytes()
            return real_stat(path, *args, **kwargs)

        with patch.object(TASK.os, 'stat', side_effect=stat_path):
            with self.assertRaises(TASK.ApiError) as error:
                TASK.get_result(self.app, fixture.TASK_ID, fixture.USER, self.upid)
        self.assertEqual(error.exception.status, 404)
        self.native.assert_not_called()

    def test_pending_capacity_reserves_maximum(self):
        """Tiny pending records still reserve a full terminal result budget."""
        self.root.mkdir(mode=0o700)
        path = self.root / ('b' * 64 + '.json')
        row = {'schema': TASK.SCHEMA, 'task_id': 'b' * 64, 'node': 'pve01',
               'userid': fixture.USER.userid, 'vmid': '', 'action': 'host.inspect',
               'upid': fixture.native_upid(), 'created_at': 1, 'state': 'pending'}
        path.write_text(json.dumps(row))
        path.chmod(0o600)
        with patch.object(TASK, 'MAX_RETAINED_BYTES', 2 * TASK.MAX_BYTES - 1):
            with self.assertRaises(ValueError):
                self.execute()
        self.app.dispatch_task.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [path])
        with patch.object(TASK, 'MAX_RETAINED_BYTES', 2 * TASK.MAX_BYTES):
            self.execute()
        self.app.dispatch_task.assert_called_once()

    def test_unknown_capacity_refuses_without_pruning(self):
        """An unrecognized file is preserved and admission fails closed."""
        self.root.mkdir(mode=0o700)
        unknown = self.root / '.result-interrupted'
        unknown.write_bytes(b'unknown')
        with self.assertRaises(ValueError):
            self.execute()
        self.app.dispatch_task.assert_not_called()
        self.assertEqual(unknown.read_bytes(), b'unknown')

    def test_capacity_deadline_refuses(self):
        """An exhausted cooperative scan budget never admits dispatch."""
        with patch.object(TASK, 'INVENTORY_SECONDS', 0):
            with self.assertRaises(ValueError):
                self.execute()
        self.app.dispatch_task.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])
