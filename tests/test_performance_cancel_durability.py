"""Qualify durable cancellation intent in private temporary state only."""
import os
import stat
import time
import unittest
from unittest.mock import patch

import test_performance_state_boundary as fixture

PERF = fixture.PERF


class CancellationDurabilityTests(unittest.TestCase):
    """Cancellation acknowledgement requires both file and directory sync."""

    setUp = fixture.PerformancePollingBoundary.setUp
    write = fixture.PerformancePollingBoundary.write

    def test_sync_order_and_retry(self):
        """An idempotent retry syncs both objects without rewriting intent."""
        self.write()
        calls = []
        real_sync = os.fsync

        def sync(fd):
            calls.append('directory' if stat.S_ISDIR(os.fstat(fd).st_mode)
                         else 'file')
            real_sync(fd)

        with patch.object(PERF.os, 'fsync', side_effect=sync):
            PERF.cancel_job(self.job, self.owner)
            before = PERF.cancel_file(self.job).read_bytes()
            PERF.cancel_job(self.job, self.owner)
        self.assertEqual(calls, ['file', 'directory'] * 2)
        self.assertEqual(PERF.cancel_file(self.job).read_bytes(), before)

    def test_uncertain_sync_preserves_intent(self):
        """A failed sync cannot acknowledge cancellation or retract intent."""
        self.write()
        for directory_failure in (False, True):
            marker = PERF.cancel_file(self.job)
            marker.unlink(missing_ok=True)
            real_sync = os.fsync

            def sync(fd):
                if stat.S_ISDIR(os.fstat(fd).st_mode) == directory_failure:
                    raise OSError('injected sync failure')
                real_sync(fd)

            with patch.object(PERF.os, 'fsync', side_effect=sync):
                with self.assertRaises(PERF.StateDurabilityUncertain):
                    PERF.cancel_job(self.job, self.owner)
            self.assertTrue(PERF._cancel_requested(self.job))
            before = marker.read_bytes()
            self.assertEqual(PERF.cancel_job(self.job, self.owner)['status'],
                             'cancelling')
            self.assertEqual(marker.read_bytes(), before)

    def test_invalid_marker_blocks_worker(self):
        """A dangling marker is not permission to start a queued operation."""
        self.write(expires=int(time.time()) + 60)
        marker = PERF.cancel_file(self.job)
        marker.symlink_to(self.root / 'missing')
        with patch.object(PERF, '_execute_background_job') as execute:
            result = PERF.run_job_worker(self.job, self.owner)
        execute.assert_not_called()
        self.assertEqual(result['status'], 'cancelled')
        self.assertTrue(marker.is_symlink())

    def test_terminal_cancel_retains_intent(self):
        """A queued cancellation is retained instead of silently unlinked."""
        self.write(expires=int(time.time()) + 60)
        PERF.cancel_job(self.job, self.owner)
        marker = PERF.cancel_file(self.job)
        before = marker.read_bytes()
        with patch.object(PERF, '_execute_background_job') as execute:
            result = PERF.run_job_worker(self.job, self.owner)
        execute.assert_not_called()
        self.assertEqual(result['status'], 'cancelled')
        self.assertEqual(marker.read_bytes(), before)

    def test_fifo_marker_refused_without_blocking(self):
        """Never open a malformed FIFO as an existing cancellation record."""
        self.write()
        marker = PERF.cancel_file(self.job)
        os.mkfifo(marker, 0o600)
        with self.assertRaisesRegex(ValueError, 'Unsafe cancellation marker'):
            PERF.cancel_job(self.job, self.owner)
