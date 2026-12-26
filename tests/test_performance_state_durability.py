"""Qualify ordered state persistence and failure admission in local fixtures."""
import os
import stat
import subprocess
import unittest
from unittest.mock import patch

import test_performance_listener_contract as fixture
import perf_inventory
import perf_listener
import perf_state


class StateDurabilityTests(unittest.TestCase):
    """Inject filesystem sync errors without real device or power changes."""

    setUp = fixture.ListenerContractTests.setUp
    reserve = fixture.ListenerContractTests.reserve
    claim = fixture.ListenerContractTests.claim

    def test_sync_order(self):
        """The parent, record and containing directory are synced in order."""
        real_sync = os.fsync
        real_link = os.link
        calls = []

        def sync(fd):
            info = os.fstat(fd)
            if stat.S_ISDIR(info.st_mode):
                calls.append('directory' if info.st_ino == self.root.stat().st_ino else 'parent')
            else:
                calls.append('file')
            real_sync(fd)

        def link(*args, **kwargs):
            calls.append('link')
            real_link(*args, **kwargs)

        with patch.object(os, 'fsync', side_effect=sync), \
                patch.object(os, 'link', side_effect=link):
            self.reserve()
        self.assertEqual(calls, ['parent', 'parent', 'file', 'link', 'directory'])

    def test_parent_failure_refuses_reservation(self):
        """An uncertain root creation cannot admit a new reservation."""
        with patch.object(os, 'fsync', side_effect=OSError('parent sync')):
            with self.assertRaisesRegex(OSError, 'parent sync'):
                self.reserve()
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual(self.reserve()['status'], 'reserved')

    def test_file_failure_preserves_previous_record(self):
        """A pre-rename failure preserves the previous state and no temp file."""
        state = self.reserve()
        with patch.object(os, 'fsync', side_effect=OSError('file sync')):
            with self.assertRaisesRegex(OSError, 'file sync'):
                self.claim(state)
        self.assertEqual(perf_listener.load_listener_reservation(state['job'], self.owner), state)
        self.assertEqual(list(self.root.iterdir()), [perf_state.state_file(state['job'])])

    def test_post_rename_failure_retains_claim_without_spawn(self):
        """Never spawn or replay when the durable claim acknowledgement fails."""
        state = self.reserve()
        real_sync = os.fsync

        def sync(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError('directory sync')
            real_sync(fd)

        with patch.object(os, 'fsync', side_effect=sync), \
                patch.object(perf_inventory, 'validate_endpoint_guard'), \
                patch.object(subprocess, 'Popen') as spawn:
            with self.assertRaises(perf_state.StateDurabilityUncertain):
                with perf_listener.owned_listener_child(state['job'], self.owner, ['unused']):
                    self.fail('Undurable claim admitted')
            spawn.assert_not_called()
        saved = perf_listener.load_listener_reservation(state['job'], self.owner)
        self.assertEqual(saved['status'], 'claimed')
        with self.assertRaisesRegex(ValueError, 'already claimed'):
            self.claim(state)
        self.assertEqual(perf_listener.load_listener_reservation(state['job'], self.owner), saved)
