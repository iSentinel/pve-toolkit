"""Verify retired filesystem maintenance cannot be reached from the candidate."""
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / 'source/pve9/pve-toolkit-core/usr/share'
sys.path.insert(0, str(ROOT / 'source/pve9/pve-toolkit-core/usr/share/pve-toolkit'))

import perf_inventory  # noqa: E402
import perf_iperf  # noqa: E402
import perf_jobs  # noqa: E402
import perf_perftest  # noqa: E402
import perf_process  # noqa: E402
import perf_state  # noqa: E402
import perf_storage  # noqa: E402
import performance  # noqa: E402

# The real folder; the tests below use another one.
LEGACY_STATE_DIR = perf_state.LEGACY_STATE_DIR


class PerformanceStateBoundary(unittest.TestCase):
    """Exercise generic analysis and retired CLI/API boundaries offline."""

    def test_old_commands_are_not_registered(self):
        """Argument parsing refuses both retired operations before dispatch."""
        for command in ('disk-cleanup-preview', 'disk-cleanup-apply'):
            with self.subTest(command=command), self.assertRaises(SystemExit) as err:
                performance.build_parser().parse_args([command])
            self.assertEqual(err.exception.code, 2)
        self.assertFalse(hasattr(perf_storage, 'disk_cleanup_preview'))
        self.assertFalse(hasattr(perf_storage, 'disk_cleanup_apply'))

    def test_api_and_capabilities_are_retired(self):
        """No API registration or granted capability for old cleanup."""
        source = (CORE / 'perl5/PVE/API2/PVEToolkit.pm').read_text()
        for token in ('performance-disk-cleanup', 'cleanup_preview', 'cleanup_apply'):
            self.assertNotIn(token, source)

    def test_analysis_is_generic_and_preserves_files(self):
        """Scan only the selected fixture and report generic capacity."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            record = root / 'fixture-record.json'
            record.write_bytes(b'fixture')
            with patch.object(perf_storage, '_filesystem_capacity', return_value={'percent': 90}):
                report = perf_storage.do_disk_usage(str(root), 2, 5)
            self.assertEqual(record.read_bytes(), b'fixture')
            self.assertEqual(report['files'], [{
                'path': str(record), 'bytes': 7,
                'allocated': record.stat().st_blocks * 512}])
            self.assertEqual(report['findings'][0]['severity'], 'warning')
            self.assertNotIn('pve_toolkit', report)
            self.assertNotIn('integration_temps', report)

    def test_capacity_thresholds(self):
        """Retain capacity warnings independently of retention logic."""
        self.assertEqual(perf_storage._disk_findings({'percent': 84}), [])
        self.assertEqual(perf_storage._disk_findings({'percent': 85})[0]['severity'], 'warning')
        self.assertEqual(perf_storage._disk_findings({'percent': 95})[0]['severity'], 'critical')


class PerformancePollingBoundary(unittest.TestCase):
    """Exercise polling and capacity using isolated records, never processes."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'state'
        self.root.mkdir(mode=0o700)
        self.addCleanup(patch.stopall)
        patch.object(perf_state, 'STATE_DIR', self.root).start()
        self.job = 'a' * 32
        self.owner = 'qa@pve!test'
        patch.object(perf_state, 'LEGACY_STATE_DIR', Path(self.temp.name) / 'old').start()
        self.record = self.root / (self.job + '.json')
        self.node = socket.gethostname().split('.')[0]

    def write(self, **changes):
        """Build a private valid fixture with optional changed fields."""
        import json
        row = {'schema': perf_state.JOB_SCHEMA, 'owner': self.owner, 'job': self.job,
               'node': self.node, 'kind': 'pveperf',
               'status': 'queued', 'created': 10, 'ok': True}
        self.record.write_text(json.dumps({**row, **changes}))
        self.record.chmod(0o600)
        return self.record.read_bytes()

    def test_stale_queue_poll_preserves_record(self):
        """A late start observation must not overwrite worker-owned state."""
        original = self.write()
        report = perf_jobs.job_status(self.job, self.owner)
        self.assertEqual(report['persisted_status'], 'queued')
        self.assertTrue(report['observation_only'])
        self.assertIn('outcome unknown', report['error'])
        self.assertEqual(self.record.read_bytes(), original)

    def test_missing_process_is_only_observation(self):
        """A PID mismatch must not persist a terminal transition."""
        original = self.write(status='running', pid=123, identity={'boot_id': 'old'})
        with patch.object(perf_jobs, '_job_process_alive', return_value=False):
            report = perf_jobs.job_status(self.job, self.owner)
        self.assertTrue(report['observation_only'])
        self.assertEqual(report['persisted_status'], 'running')
        self.assertEqual(self.record.read_bytes(), original)

    def test_capacity_preserves_unknown_entries(self):
        """Refuse before spawning and never prune unknown state files."""
        old = self.root / 'unrecognized'
        old.write_bytes(b'preserve')
        with patch.object(perf_state, 'MAX_STATE_ENTRIES', 5), \
                patch.object(perf_jobs, '_validate_background_job'), \
                patch.object(subprocess, 'Popen') as spawn:
            with self.assertRaises(ValueError):
                perf_jobs.start_background_job('pveperf', {'path': '/'}, self.owner)
            spawn.assert_not_called()
        self.assertEqual(old.read_bytes(), b'preserve')

    def test_wrong_job_or_node_rejected(self):
        """A record from a different job or node is not accepted."""
        for changes in ({'job': 'b' * 32}, {'node': 'other'}, {'kind': 'unknown'}):
            self.write(**changes)
            with self.assertRaises(ValueError):
                perf_state.load_state(self.job, self.owner)

    def test_unsafe_and_oversized_state_rejected(self):
        """Reject symbolic links, broad file permissions, and bad JSON."""
        self.write()
        self.record.chmod(0o644)
        with self.assertRaises(ValueError):
            perf_state.load_state(self.job, self.owner)
        self.record.chmod(0o600)
        for raw in ('{"a":1,"a":2}', '{"a":1e999}', ' ' * 101):
            self.record.write_text(raw)
            with patch.object(perf_state, 'MAX_STATE_BYTES', 100), self.assertRaises(ValueError):
                perf_state.load_state(self.job, self.owner)
        self.record.unlink()
        outside = Path(self.temp.name) / 'outside'
        outside.write_text('{}')
        self.record.symlink_to(outside)
        with self.assertRaises(OSError):
            perf_state.load_state(self.job, self.owner)

    def test_unsafe_directory_and_absent_get(self):
        """GET does not create the directory, and symlink roots are refused."""
        self.root.rmdir()
        with self.assertRaises(OSError):
            perf_jobs.job_status(self.job, self.owner)
        self.assertFalse(self.root.exists())
        outside = Path(self.temp.name) / 'outside'
        outside.mkdir(mode=0o700)
        self.root.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(OSError):
            perf_state.require_state_capacity()
        self.assertEqual(list(outside.iterdir()), [])

    def test_wrong_owner_and_old_schema_are_refused(self):
        """A different token or unversioned job cannot be observed or cancelled."""
        original = self.write()
        for principal in ('qa@pve', 'qa@pve!other', 'root@pam'):
            with self.assertRaises(ValueError):
                perf_jobs.job_status(self.job, principal)
            with self.assertRaises(ValueError):
                perf_jobs.cancel_job(self.job, principal)
        self.assertEqual(self.record.read_bytes(), original)
        self.assertFalse(perf_state.cancel_file(self.job).exists())
        self.write(schema=None)
        with self.assertRaises(ValueError):
            perf_state.load_state(self.job, self.owner)

    def test_legacy_namespace_refuses_new_work(self):
        """Even an empty or dangling legacy path is not silently adopted."""
        perf_state.LEGACY_STATE_DIR.symlink_to(self.root / 'missing')
        with patch.object(subprocess, 'Popen') as spawn:
            with self.assertRaisesRegex(ValueError, 'Old performance job records'):
                perf_jobs.start_background_job('pveperf', {'path': '/'}, self.owner)
            spawn.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_package_does_not_make_the_folder_that_blocks_jobs(self):
        """The installation removes an empty old folder and keeps records."""
        scripts = ROOT / 'source/pve9/pve-toolkit-core/DEBIAN'
        old = str(LEGACY_STATE_DIR)
        lines = [line for line in (scripts / 'postinst').read_text().splitlines()
                 if re.search(re.escape(old) + r'(?!-)', line)]
        self.assertEqual(len(lines), 1)
        folder = self.root.parent / 'records'
        for names in ([], ['job.json']):
            folder.mkdir()
            for name in names:
                (folder / name).touch()
            subprocess.run(['sh', '-ec', lines[0].replace(old, str(folder))], check=True)
            self.assertEqual(folder.exists(), bool(names))
        purge = (scripts / 'postrm').read_text()
        self.assertIn(old + ' ', purge)
        self.assertIn(old + '-v1 ', purge)

    def test_start_reserves_owner_before_worker_dispatch(self):
        """New worker receives the exact owner and pre-existing reservation."""
        def observe(command, **kwargs):
            self.assertEqual(command[1:4], ['--owner', self.owner, 'job-worker'])
            job = command[-1]
            state = perf_state.load_state(job, self.owner)
            self.assertEqual(state['status'], 'queued')
        with patch.object(perf_jobs, '_validate_background_job'), \
                patch.object(subprocess, 'Popen', side_effect=observe):
            report = perf_jobs.start_background_job('pveperf', {'path': '/'}, self.owner)
        self.assertNotIn('owner', report)
        self.assertEqual(report['schema'], perf_state.JOB_SCHEMA)

    def test_worker_claim_is_single_use(self):
        """A second worker cannot claim an already running record."""
        self.write(expires=int(time.time()) + 60)
        with patch.object(perf_process, 'process_identity', return_value={'boot_id': 'test'}):
            self.assertEqual(perf_jobs.claim_worker(self.job, self.owner)['status'], 'running')
            with self.assertRaises(ValueError):
                perf_jobs.claim_worker(self.job, self.owner)

    def test_expired_worker_reservation_not_replayed(self):
        """Expiration preserves evidence rather than starting a delayed job."""
        original = self.write(expires=1)
        with self.assertRaisesRegex(ValueError, 'expired'):
            perf_jobs.claim_worker(self.job, self.owner)
        self.assertEqual(self.record.read_bytes(), original)

    def test_cancellation_marker_is_private_and_idempotent(self):
        """Cancel twice without changing existing marker; reject symlinks."""
        self.write()
        marker = perf_state.cancel_file(self.job)
        marker.symlink_to(self.record)
        with self.assertRaises(ValueError):
            perf_jobs.cancel_job(self.job, self.owner)
        marker.unlink()
        perf_jobs.cancel_job(self.job, self.owner)
        before = marker.read_bytes()
        perf_jobs.cancel_job(self.job, self.owner)
        self.assertEqual(marker.read_bytes(), before)
        self.assertEqual(marker.stat().st_mode & 0o777, 0o600)

    def test_dispatch_requires_privilege_and_holds_listeners(self):
        """No direct benchmark or listener bypass of the new job boundary."""
        parser = performance.build_parser()
        status = parser.parse_args(['--owner', self.owner, 'job-status', '--job', self.job])
        with patch.object(os, 'geteuid', return_value=1000), \
                self.assertRaises(ValueError):
            performance.dispatch(status)
        with patch.object(os, 'geteuid', return_value=0), \
                patch.object(subprocess, 'Popen') as spawn:
            for command in (['iperf-server', '--bind', '127.0.0.1'],
                            ['iperf-stop', '--job', self.job], ['pveperf']):
                with self.assertRaisesRegex(ValueError, 'held'):
                    performance.dispatch(parser.parse_args(['--owner', self.owner, *command]))
            spawn.assert_not_called()

    def test_network_start_routes_and_dispatch_are_held(self):
        """Old client-only API and CLI cannot submit work."""
        source = (CORE / 'perl5/PVE/API2/PVEToolkit.pm').read_text()
        for route in ('iperf-run', 'rdma-run'):
            self.assertNotIn("path=>'performance-" + route + "'", source)
        commands = [
            ['iperf-client-start', '--server', '127.0.0.1', '--bind', '127.0.0.1'],
            ['rdma-client-start', '--server', '127.0.0.1', '--bind', '127.0.0.1',
             '--test', 'write_bw', '--device', 'fixture', '--ib-port', '1'],
        ]
        with patch.object(os, 'geteuid', return_value=0), \
                patch.object(subprocess, 'Popen') as spawn:
            for command in commands:
                args = performance.build_parser().parse_args(['--owner', self.owner, *command])
                with self.assertRaisesRegex(ValueError, 'held'):
                    performance.dispatch(args)
                with self.assertRaisesRegex(ValueError, 'held'):
                    performance.dispatch_job(args, self.owner)
            spawn.assert_not_called()

    def test_network_reservation_and_retained_worker_cannot_execute(self):
        """Hold both new work and previously queued network jobs."""
        for kind in ('iperf3-client', 'rdma-client'):
            with patch.object(perf_inventory, 'validate_endpoint_guard') as guard, \
                    patch.object(subprocess, 'Popen') as spawn:
                with self.assertRaisesRegex(ValueError, 'held'):
                    perf_jobs.start_background_job(kind, {'endpoint_guard': {}}, self.owner)
                guard.assert_not_called()
                spawn.assert_not_called()
            self.write(kind=kind, expires=int(time.time()) + 60)
            with patch.object(perf_iperf, 'run_client') as tcp, \
                    patch.object(perf_perftest, 'run_rdma_client') as rdma:
                report = perf_jobs.run_job_worker(self.job, self.owner)
                self.assertEqual(report['status'], 'error')
                self.assertIn('held', report['error'])
                tcp.assert_not_called()
                rdma.assert_not_called()
            self.assertEqual(perf_state.load_state(self.job, self.owner)['kind'], kind)

    def test_api_passes_authenticated_principal_and_current_acl(self):
        """No owner is supplied by an API parameter; status retains current ACL."""
        source = (CORE / 'perl5/PVE/API2/PVEToolkit.pm').read_text()
        helper = source.split('sub _perf {', 1)[1].split('\n}', 1)[0]
        self.assertIn('PVE::RPCEnvironment::get()->get_user()', helper)
        self.assertIn("[$PERF, '--owner', $actor, @$args]", helper)
        status = source.split("path=>'performance-job-status'", 1)[1]
        self.assertIn("['Sys.Modify']", status.split('parameters=>', 1)[0])

    def test_disk_scan_start_matches_status_authority(self):
        """Avoid creating jobs for users unable to observe their results."""
        source = (CORE / 'perl5/PVE/API2/PVEToolkit.pm').read_text()
        route = source.split("path=>'performance-disk-usage'", 1)[1]
        self.assertIn("['Sys.Audit','Sys.Modify']", route.split('parameters=>', 1)[0])
        self.assertIn('disk_scan => ($audit && $modify)', source)
        self.assertIn('job_status => $modify', source)
        self.assertIn('paired_benchmark => JSON::PP::false', source)

    def test_result_retention_failure_does_not_replay(self):
        """An oversized or nonfinite result is not a successful retained result."""
        for data in ({'raw': 'x' * 3000}, {'metric': float('nan')}):
            self.write(expires=int(time.time()) + 60)
            with patch.object(perf_state, 'MAX_STATE_BYTES', 1500), \
                    patch.object(perf_process, 'process_identity', return_value={'boot_id': 'test'}), \
                    patch.object(perf_jobs, '_execute_background_job', return_value=data) as execute:
                report = perf_jobs.run_job_worker(self.job, self.owner)
                self.assertEqual(report['status'], 'error')
                self.assertEqual(report['operation_outcome'], 'returned')
                self.assertEqual(report['result_retention'], 'unavailable')
                self.assertNotIn('result', report)
                with self.assertRaises(ValueError):
                    perf_jobs.run_job_worker(self.job, self.owner)
                execute.assert_called_once()

    def test_worker_error_text_is_bounded(self):
        """Bound UTF-8 error bytes, including multibyte output."""
        self.write(expires=int(time.time()) + 60)
        with patch.object(perf_process, 'process_identity', return_value={'boot_id': 'test'}), \
                patch.object(perf_jobs, '_execute_background_job', side_effect=RuntimeError('é' * 10000)):
            report = perf_jobs.run_job_worker(self.job, self.owner)
        self.assertEqual(report['status'], 'error')
        self.assertLessEqual(len(report['error'].encode()), perf_jobs.MAX_ERROR_BYTES)
        self.assertTrue(report['error'].endswith('[truncated]'))

    def test_write_failure_leaves_claim_and_no_replay(self):
        """A failed terminal write retains running evidence, not a fake success."""
        self.write(expires=int(time.time()) + 60)
        real_write = perf_state.write_state
        def write(job, state, **kwargs):
            if state['status'] != 'running':
                raise OSError('fixture terminal write failure')
            return real_write(job, state, **kwargs)
        with patch.object(perf_process, 'process_identity', return_value={'boot_id': 'test'}), \
                patch.object(perf_jobs, '_execute_background_job', return_value={'ok': True}) as execute, \
                patch.object(perf_state, 'write_state', side_effect=write):
            with self.assertRaises(OSError):
                perf_jobs.run_job_worker(self.job, self.owner)
            self.assertEqual(perf_state.load_state(self.job, self.owner)['status'], 'running')
            with self.assertRaises(ValueError):
                perf_jobs.run_job_worker(self.job, self.owner)
            execute.assert_called_once()

    def test_benchmark_result_has_no_output_side_files(self):
        """Use mocked command output; the result is the only retained projection."""
        proc = subprocess.CompletedProcess([], 0, 'CPU BOGOMIPS: 10\n', '')
        with patch.object(perf_process, 'run', return_value=proc):
            result = perf_storage.do_pveperf(str(self.root), self.job)
        self.assertEqual(result['raw'], proc.stdout)
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertFalse(hasattr(perf_jobs, '_capture_job_output'))

    def test_general_support_has_no_performance_history_reader(self):
        """Do not transfer a legacy or fresh job namespace into broad support."""
        source = (CORE / 'pve-toolkit/suite_support.py').read_text()
        for token in ('PERFORMANCE_ROOT', 'write_performance_diagnostics',
                      '/var/tmp/pve-toolkit-performance'):
            self.assertNotIn(token, source)
