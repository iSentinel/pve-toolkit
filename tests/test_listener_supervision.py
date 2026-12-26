"""Test the private lease supervisor using local non-networking children."""
import os
import sys
import time
import unittest
from unittest.mock import patch

import test_performance_listener_contract as fixture
import perf_inventory
import perf_listener
import perf_process
import perf_state


class ListenerSupervisorTests(unittest.TestCase):
    """Supervision retains the reservation and never admits measurements."""

    setUp = fixture.ListenerContractTests.setUp
    reserve = fixture.ListenerContractTests.reserve

    def test_short_lease_terminates_child(self):
        """A real child that outlives the lease is terminated and reaped."""
        with patch.object(perf_listener, 'SERVER_LIFETIME', 1), \
                patch.object(perf_inventory, 'validate_endpoint_guard'):
            state = self.reserve()
            start = time.monotonic()
            report = perf_listener.supervise_owned_listener(
                state['job'], self.owner,
                [sys.executable, '-c', 'import time; time.sleep(20)'])
            self.assertLess(time.monotonic() - start, 5)
            self.assertEqual(report['outcome'], 'lease-unavailable-or-expired')
            self.assertLess(report['leader_exit_code'], 0)
            self.assertFalse(report['measurement_allowed'])
            self.assertFalse(report['reservation_released'])
            saved = perf_state._read_state_record(state['job'])
            self.assertEqual(saved['status'], 'associated')
            with self.assertRaises(ChildProcessError):
                os.waitpid(saved['child_pid'], os.WNOHANG)

    def test_leader_exit_is_observed_not_measurement_success(self):
        """An exit code is reported but no benchmark success is asserted."""
        state = self.reserve()
        with patch.object(perf_inventory, 'validate_endpoint_guard'):
            report = perf_listener.supervise_owned_listener(
                state['job'], self.owner,
                [sys.executable, '-c', 'import time,sys; time.sleep(0.2); sys.exit(7)'])
        self.assertEqual(report['outcome'], 'leader-exited')
        self.assertEqual(report['leader_exit_code'], 7)
        self.assertFalse(report['reservation_released'])
        self.assertFalse(report['measurement_allowed'])

    def test_lease_observation_loss_stops_waiting(self):
        """An unavailable boot clock or identity does not extend a lease."""
        state = self.reserve()
        with patch.object(perf_listener, '_require_listener_lease', side_effect=OSError('fixture')), \
                patch.object(perf_process, '_leader_exited') as exited:
            self.assertEqual(perf_listener._wait_listener_lease(None, state, -1, (b'', ())),
                             'lease-unavailable-or-expired')
            exited.assert_not_called()

    def test_cleanup_uncertainty_is_not_a_returned_result(self):
        """A cleanup exception propagates; no successful report or release."""
        state = self.reserve()
        original = perf_process._terminate_process_group

        def terminate(proc):
            original(proc)
            raise perf_process.ProcessCleanupUncertain('fixture uncertainty')

        with patch.object(perf_inventory, 'validate_endpoint_guard'), \
                patch.object(perf_listener, '_wait_listener_lease', return_value='fixture'), \
                patch.object(perf_process, '_terminate_process_group', side_effect=terminate):
            with self.assertRaises(perf_process.ProcessCleanupUncertain):
                perf_listener.supervise_owned_listener(
                    state['job'], self.owner,
                    [sys.executable, '-c', 'import time; time.sleep(20)'])
        self.assertEqual(perf_state._read_state_record(state['job'])['status'], 'associated')

    def test_association_replacement_stops_and_reaps_owned_child(self):
        """Same bytes on a different inode cannot extend the lease."""
        state = self.reserve()
        path = perf_state.state_file(state['job'])
        original = perf_process._leader_exited
        replaced = False

        def observe(proc):
            nonlocal replaced
            if not replaced and perf_state._read_state_record(state['job'])['status'] == 'associated':
                replacement = self.root / 'replacement'
                replacement.write_bytes(path.read_bytes())
                replacement.chmod(0o600)
                replacement.replace(path)
                replaced = True
            return original(proc)

        with patch.object(perf_inventory, 'validate_endpoint_guard'), \
                patch.object(perf_process, '_leader_exited', side_effect=observe):
            report = perf_listener.supervise_owned_listener(
                state['job'], self.owner,
                [sys.executable, '-c', 'import time; time.sleep(20)'])
        self.assertTrue(replaced)
        self.assertEqual(report['outcome'], 'association-unavailable-or-changed')
        self.assertLess(report['leader_exit_code'], 0)
        self.assertFalse(report['reservation_released'])
        saved = perf_state._read_state_record(state['job'])
        with self.assertRaises(ChildProcessError):
            os.waitpid(saved['child_pid'], os.WNOHANG)

    def test_missing_association_stops_before_leader_observation(self):
        """A removed association cannot authorize continuing observation."""
        state = self.reserve()
        with patch.object(perf_inventory, 'validate_endpoint_guard'):
            with perf_listener._owned_listener_association(
                    state['job'], self.owner,
                    [sys.executable, '-c', 'import time; time.sleep(20)']) as scope:
                proc, associated, fd, snapshot = scope
                perf_state.state_file(state['job']).unlink()
                with patch.object(perf_process, '_leader_exited') as exited:
                    self.assertEqual(perf_listener._wait_listener_lease(proc, associated, fd, snapshot),
                                     'association-unavailable-or-changed')
                    exited.assert_not_called()
            self.assertIsNotNone(proc.returncode)
        self.assertFalse(perf_state.state_file(state['job']).exists())
