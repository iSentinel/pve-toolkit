"""Qualify Time Sync publication failures using mocked task dispatch."""
import json
import os
import stat
import unittest
from unittest.mock import patch

import test_timesync_state_contract as fixture

TASK = fixture.TASK


class TimeSyncResultDurability(unittest.TestCase):
    """No command dispatch before acknowledged reservation publication."""

    setUp = fixture.TimeSyncStateContract.setUp
    execute = fixture.TimeSyncStateContract.execute

    def test_order_and_success(self):
        """Both reservation and terminal publication sync the directory."""
        real_sync, real_replace, real_link = os.fsync, os.replace, os.link
        events = []

        def sync(fd):
            info = os.fstat(fd)
            if stat.S_ISDIR(info.st_mode):
                events.append('parent' if info.st_ino == self.parent.stat().st_ino
                              else 'directory')
            else:
                events.append('file')
            real_sync(fd)

        def replace(*args, **kwargs):
            events.append('rename')
            real_replace(*args, **kwargs)

        def link(*args, **kwargs):
            events.append('link')
            real_link(*args, **kwargs)

        self.app.dispatch_task.side_effect = lambda *args: (
            events.append('dispatch') or (200, {'data': {}}))
        with patch.object(TASK.os, 'fsync', side_effect=sync), \
                patch.object(TASK.os, 'replace', side_effect=replace), \
                patch.object(TASK.os, 'link', side_effect=link):
            self.execute()
        self.assertEqual(events, ['parent', 'file', 'link', 'directory',
                                  'dispatch', 'file', 'rename', 'directory'])

    def test_parent_and_file_failure_prevent_dispatch(self):
        """Neither failed root sync nor failed temporary file sync admits work."""
        real_sync = os.fsync
        for fail_directory in (True, False):
            def sync(fd):
                if stat.S_ISDIR(os.fstat(fd).st_mode) == fail_directory:
                    raise OSError('injected sync failure')
                real_sync(fd)
            with patch.object(TASK.os, 'fsync', side_effect=sync):
                with self.assertRaises(OSError):
                    self.execute()
            self.app.dispatch_task.assert_not_called()
            self.assertEqual(list(self.root.iterdir()), [])

    def test_uncertain_reservation_blocks_replay(self):
        """Visible pending evidence survives an unacknowledged reservation."""
        real_sync = os.fsync

        def sync(fd):
            if os.fstat(fd).st_ino == self.root.stat().st_ino:
                raise OSError('directory sync failure')
            real_sync(fd)

        with patch.object(TASK.os, 'fsync', side_effect=sync):
            with self.assertRaises(TASK.ResultDurabilityUncertain):
                self.execute()
        self.app.dispatch_task.assert_not_called()
        row = json.loads((self.root / (fixture.TASK_ID + '.json')).read_text())
        self.assertEqual(row['state'], 'pending')
        with self.assertRaises(ValueError):
            self.execute()
        self.app.dispatch_task.assert_not_called()

    def test_uncertain_terminal_publication_blocks_replay(self):
        """A visible terminal record does not authorize a second dispatch."""
        real_sync = os.fsync

        def sync(fd):
            if (self.app.dispatch_task.called and
                    os.fstat(fd).st_ino == self.root.stat().st_ino):
                raise OSError('terminal directory sync failure')
            real_sync(fd)

        with patch.object(TASK.os, 'fsync', side_effect=sync):
            with self.assertRaises(TASK.ResultDurabilityUncertain):
                self.execute()
        row = json.loads((self.root / (fixture.TASK_ID + '.json')).read_text())
        self.assertEqual(row['state'], 'complete')
        with self.assertRaises(ValueError):
            self.execute()
        self.app.dispatch_task.assert_called_once()
