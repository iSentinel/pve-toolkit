"""Exercise private listener ownership using disposable child processes."""
import os
import subprocess
import sys
from unittest.mock import patch

import unittest
import test_performance_listener_contract as fixture
import perf_inventory
import perf_listener
import perf_state


class OwnedChildTests(unittest.TestCase):
    """The prototype retains claims and never signals a saved PID."""

    setUp = fixture.ListenerContractTests.setUp
    reserve = fixture.ListenerContractTests.reserve

    def spawn_scope(self, state):
        """Use a non-networking local fixture."""
        return perf_listener.owned_listener_child(state['job'], self.owner,
                                                  [sys.executable, '-c', 'import time; time.sleep(20)'])

    def test_failed_association_reaps_owned_child(self):
        """A write failure after spawn still reaps the direct child."""
        state = self.reserve()
        children = []
        real_spawn = subprocess.Popen

        def spawn(*args, **kwargs):
            child = real_spawn(*args, **kwargs)
            children.append(child)
            return child

        with patch.object(perf_inventory, 'validate_endpoint_guard'), \
                patch.object(subprocess, 'Popen', side_effect=spawn), \
                patch.object(perf_listener, '_associate_listener_child', side_effect=OSError('write failed')):
            with self.assertRaisesRegex(OSError, 'write failed'):
                with self.spawn_scope(state):
                    self.fail('Unassociated child escaped the scope')
        self.assertEqual(len(children), 1)
        self.assertIsNotNone(children[0].returncode)
        with self.assertRaises(ChildProcessError):
            os.waitpid(children[0].pid, os.WNOHANG)
        self.assertEqual(
            perf_listener.load_listener_reservation(state['job'], self.owner)['status'],
            'claimed')

    def test_scope_exit_reaps_child_and_retains_association(self):
        """Normal scope exit and replay denial preserve evidence."""
        state = self.reserve()
        with patch.object(perf_inventory, 'validate_endpoint_guard'):
            with self.spawn_scope(state) as child:
                saved = perf_listener.load_listener_reservation(state['job'], self.owner)
                self.assertEqual(saved['child_pid'], child.pid)
                self.assertIsNone(child.returncode)
            self.assertIsNotNone(child.returncode)
            with patch.object(subprocess, 'Popen') as spawn:
                with self.assertRaisesRegex(ValueError, 'already claimed'):
                    with self.spawn_scope(state):
                        self.fail('Replay admitted')
                spawn.assert_not_called()
        self.assertEqual(perf_listener.load_listener_reservation(state['job'], self.owner), saved)

    def test_spawn_failure_retains_claim(self):
        """Failed process creation is not replay authority."""
        state = self.reserve()
        with patch.object(perf_inventory, 'validate_endpoint_guard'), \
                patch.object(subprocess, 'Popen', side_effect=OSError('spawn failed')):
            with self.assertRaisesRegex(OSError, 'spawn failed'):
                with self.spawn_scope(state):
                    self.fail('Spawn succeeded unexpectedly')
        self.assertEqual(
            perf_listener.load_listener_reservation(state['job'], self.owner)['status'],
            'claimed')

    def test_scope_exception_still_reaps_child(self):
        """An observation exception cannot leave the direct child running."""
        state = self.reserve()
        with patch.object(perf_inventory, 'validate_endpoint_guard'):
            with self.assertRaisesRegex(RuntimeError, 'fixture error'):
                with self.spawn_scope(state) as child:
                    raise RuntimeError('fixture error')
        self.assertIsNotNone(child.returncode)

    def test_aggregate_scan_budget_preserves_records(self):
        """Individually valid records cannot exceed the overall scan budget."""
        first = self.reserve(9876)
        second = self.reserve(9877)
        budget = perf_state.state_file(first['job']).stat().st_size + 10
        with patch.object(perf_listener, 'MAX_LISTENER_SCAN_BYTES', budget):
            with self.assertRaisesRegex(ValueError, 'limit|budget'):
                self.reserve(9878)
        self.assertEqual(perf_listener.load_listener_reservation(first['job'], self.owner), first)
        self.assertEqual(perf_listener.load_listener_reservation(second['job'], self.owner), second)
        self.assertEqual(len(list(self.root.glob('*.json'))), 2)

    def test_scan_deadline_fails_closed(self):
        """A cooperative deadline never admits an unchecked port."""
        first = self.reserve()
        with patch.object(perf_listener, 'MAX_LISTENER_SCAN_SECONDS', 0):
            with self.assertRaisesRegex(ValueError, 'deadline'):
                self.reserve(9877)
        self.assertEqual(perf_listener.load_listener_reservation(first['job'], self.owner), first)
        self.assertEqual(len(list(self.root.glob('*.json'))), 1)
