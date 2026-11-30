"""Offline Virtual NVMe bounded command capture regression tests."""
import subprocess
import json
from contextlib import redirect_stdout
from io import StringIO
from types import SimpleNamespace
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / 'source/pve9/pve-toolkit-vnvme/usr/lib/pve-toolkit-vnvme/engine'
sys.path.insert(0, str(ENGINE))
from pve_toolkit_vnvme import client, cli, command_capture, qemu_compat  # noqa: E402


class CommandCaptureTests(unittest.TestCase):
    """Run disposable Python fixtures, never native VM commands."""

    def test_dual_stream_and_exit_code(self):
        result = command_capture.run([sys.executable, '-c',
                                      'import sys; print("out"); print("err", file=sys.stderr); sys.exit(7)'],
                                     timeout=3)
        self.assertEqual((result.stdout, result.stderr, result.returncode),
                         ('out\n', 'err\n', 7))

    def test_combined_limit_without_newlines(self):
        code = 'import os; os.write(1,b"x"*3000); os.write(2,b"y"*3000)'
        with self.assertRaisesRegex(command_capture.CaptureError, 'output limit'):
            command_capture.run([sys.executable, '-c', code], timeout=3, limit=4096)

    def test_exact_limit(self):
        code = 'import os; os.write(1,b"x"*4096)'
        result = command_capture.run([sys.executable, '-c', code], timeout=3, limit=4096)
        self.assertEqual(len(result.stdout), 4096)

    def test_deadline_after_streams_close(self):
        start = time.monotonic()
        code = 'import os,time; os.close(1); os.close(2); time.sleep(10)'
        with self.assertRaisesRegex(command_capture.CaptureError, 'deadline'):
            command_capture.run([sys.executable, '-c', code], timeout=.25)
        self.assertLess(time.monotonic() - start, 2)

    def test_mutation_unknown_no_replay(self):
        with patch.object(client, 'run', side_effect=command_capture.CaptureError('limit')) as run:
            with self.assertRaisesRegex(client.VirtualNvmeError, 'outcome unknown; do not replay'):
                client.ProxmoxClient._run(['qm', 'set', '101', '--args', 'fixture'])
            run.assert_called_once()

    def test_read_only_failure_distinct(self):
        with patch.object(client, 'run', side_effect=command_capture.CleanupUncertain('fixture')):
            with self.assertRaisesRegex(client.VirtualNvmeError, 'Read-only.*cleanup unverified'):
                client.ProxmoxClient._run(['qm', 'status', '101'])

    def test_nonzero_mutation_unknown(self):
        with patch.object(client, 'run', return_value=subprocess.CompletedProcess([], 1, '', 'fixture')):
            with self.assertRaisesRegex(client.VirtualNvmeError, 'outcome unknown'):
                client.ProxmoxClient._run(['qm', 'set', '101'])

    def test_qemu_empty_failure_is_unavailable(self):
        qemu_compat.capabilities.cache_clear()
        self.addCleanup(qemu_compat.capabilities.cache_clear)
        with patch.object(qemu_compat.shutil, 'which', return_value='/fixture/qemu'), \
                patch.object(qemu_compat, 'run', side_effect=command_capture.CaptureError('limit')):
            self.assertFalse(qemu_compat.capabilities()['available'])


    def test_qemu_partial_probe_refused(self):
        qemu_compat.capabilities.cache_clear()
        self.addCleanup(qemu_compat.capabilities.cache_clear)
        responses = [(0, 'QEMU emulator version 10.0.2'), (0, 'mdts=1'), (127, '')]
        with patch.object(qemu_compat.shutil, 'which', return_value='/fixture/qemu'), \
                patch.object(qemu_compat, '_run', side_effect=responses):
            self.assertFalse(qemu_compat.capabilities()['available'])
            with self.assertRaisesRegex(client.VirtualNvmeError, 'unqualified'):
                qemu_compat.validate_options({})

    def test_cli_unknown_is_not_empty_changes(self):
        output = StringIO()
        args = SimpleNamespace(command='attach', vmid=101, dry_run=True)
        with (patch.object(cli, 'parser') as parser,
              patch.object(cli, 'ProxmoxClient'),
              patch.object(cli, 'log_event'),
              patch.object(cli, 'dispatch', side_effect=client.MutationOutcomeUnknown(cleanup_unverified=True)),
              redirect_stdout(output)):
            parser.return_value.parse_args.return_value = args
            self.assertEqual(cli.main(), 2)
        result = json.loads(output.getvalue())
        self.assertEqual(result['operation_outcome'], 'unknown')
        self.assertIsNone(result['changes'])
        self.assertFalse(result['replay_allowed'])
        self.assertEqual(result['cleanup'], 'unverified')


if __name__ == '__main__':
    unittest.main()
