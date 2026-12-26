"""Exercise the Performance process runner with disposable local children."""
import ctypes
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'source/pve9/pve-toolkit-core/usr/share/pve-toolkit'))

import perf_jobs  # noqa: E402
import perf_process  # noqa: E402
import perf_state  # noqa: E402


@unittest.skipUnless(sys.platform.startswith('linux'), 'Linux process groups required')
class ProcessRunnerTests(unittest.TestCase):
    """Verify bounded capture and original-group lifecycle without network IO."""

    def test_normal_return_preserves_output_and_exit_code(self):
        """Normal output and leader exit code survive cleanup."""
        result = perf_process.run([sys.executable, '-c',
                                   'import sys; print("out"); print("err", file=sys.stderr); sys.exit(7)'], 3)
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (7, 'out\n', 'err\n'))

    def test_output_limit_stops_command(self):
        """Oversized output is rejected, not retained or truncated as success."""
        with patch.object(perf_process, 'MAX_COMMAND_OUTPUT', 4096), \
                self.assertRaisesRegex(RuntimeError, 'output exceeded'):
            perf_process.run([sys.executable, '-c',
                              'import os,time; os.write(1,b"x"*8192); time.sleep(4)'], 3)

    def test_cancellation_after_streams_close(self):
        """Cancellation remains observable even if the child closes both pipes."""
        with tempfile.TemporaryDirectory() as tmp:
            ready, cancel = Path(tmp) / 'ready', Path(tmp) / 'cancel'
            code = ('import os,sys,time; from pathlib import Path; '
                    'os.close(1); os.close(2); Path(sys.argv[1]).touch(); time.sleep(5)')
            def request_cancel():
                for _ in range(200):
                    if ready.exists():
                        cancel.touch()
                        return
                    time.sleep(0.01)
            worker = threading.Thread(target=request_cancel)
            worker.start()
            started = time.monotonic()
            try:
                with self.assertRaises(perf_state.BenchmarkCancelled):
                    perf_process.run([sys.executable, '-c', code, str(ready)], 4, cancel)
            finally:
                worker.join(timeout=3)
            self.assertTrue(ready.exists())
            self.assertLess(time.monotonic() - started, 3)

    def _descendant_probe(self, closes_streams: bool) -> None:
        """Reap our orphaned fixture as subreaper; never signal an arbitrary PID."""
        libc = ctypes.CDLL(None, use_errno=True)
        previous = ctypes.c_int()
        if libc.prctl(37, ctypes.byref(previous), 0, 0, 0) != 0:
            self.skipTest('Cannot query Linux child subreaper')
        if libc.prctl(36, 1, 0, 0, 0) != 0:
            self.skipTest('Cannot enable fixture child subreaper')
        with tempfile.TemporaryDirectory() as tmp:
            pidfile = Path(tmp) / 'child'
            code = ('import os,signal,time,sys\nfrom pathlib import Path\n'
                    'p=Path(sys.argv[1])\nif os.fork()==0:\n'
                    ' signal.signal(signal.SIGTERM,signal.SIG_IGN)\n'
                    ' if sys.argv[2]=="yes": os.close(1); os.close(2)\n'
                    ' p.write_text(str(os.getpid()))\n time.sleep(10)\n os._exit(0)\n'
                    'while not p.exists(): time.sleep(.01)\nos._exit(0)\n')
            pid = None
            reaped = False
            try:
                args = [sys.executable, '-c', code, str(pidfile), 'yes' if closes_streams else 'no']
                if closes_streams:
                    self.assertEqual(perf_process.run(args, 5).returncode, 0)
                else:
                    with self.assertRaises(subprocess.TimeoutExpired):
                        perf_process.run(args, 3)
                pid = int(pidfile.read_text())
                for _ in range(100):
                    ended, status = os.waitpid(pid, os.WNOHANG)
                    if ended:
                        reaped = True
                        self.assertEqual(os.WTERMSIG(status), signal.SIGKILL)
                        break
                    time.sleep(0.01)
                self.assertTrue(reaped, 'Original-group descendant survived cleanup')
            finally:
                if pid is None and pidfile.exists():
                    pid = int(pidfile.read_text())
                if pid is not None and not reaped:
                    try:
                        ended, _ = os.waitpid(pid, os.WNOHANG)
                        if not ended:
                            os.kill(pid, signal.SIGKILL)
                            os.waitpid(pid, 0)
                    except ChildProcessError:
                        pass
                libc.prctl(36, previous.value, 0, 0, 0)

    def test_exited_leader_descendant_retains_pipe(self):
        """A TERM-ignoring same-group descendant cannot prevent timeout cleanup."""
        self._descendant_probe(False)

    def test_exited_leader_descendant_closed_pipes(self):
        """Normal return also signals residual members of the original group."""
        self._descendant_probe(True)

    def test_cleanup_uncertainty_is_not_cancellation(self):
        """Unverified cleanup produces an explicitly unknown outcome."""
        with patch.object(perf_jobs, '_execute_background_job',
                          side_effect=perf_process.ProcessCleanupUncertain('fixture')):
            report = perf_jobs.terminal_state({'status': 'running'})
        self.assertEqual(report['status'], 'error')
        self.assertEqual(report['operation_outcome'], 'unknown')
        self.assertEqual(report['cleanup'], 'unverified')

    def test_late_cancel_with_exited_leader_is_unknown_even_if_drained(self):
        """An exited leader is not proof the observed cancel preceded completion."""
        for streams in ({}, {'stdout': object()}):
            with self.subTest(streams=bool(streams)):
                selector = MagicMock()
                selector.__enter__.return_value.get_map.return_value = streams
                with patch.object(selectors, 'DefaultSelector', return_value=selector), \
                        patch.object(os, 'set_blocking'), \
                        patch.object(perf_state, '_execution_cancel_requested', return_value=True), \
                        patch.object(perf_process, '_leader_exited', return_value=True):
                    with self.assertRaises(perf_state.ExecutionStateUncertain):
                        perf_process._capture_command(MagicMock(), [], 1, time.monotonic() + 1, None)
