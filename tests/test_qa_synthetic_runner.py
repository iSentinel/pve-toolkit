"""Exercise fixed direct children and held process observations locally."""
import hashlib
import subprocess
import unittest
from unittest.mock import patch

from tools import qa_synthetic_runner as runner
from test_qa_runner_result_contract import inputs as result_inputs
from test_qa_runner_result_contract import runner as result_contract
from qa_disposable_contract import canonical, decode, digest


class SyntheticRunnerTests(unittest.TestCase):
    """Real children, no native commands, resource mutations or descendants."""

    def test_all_fixed_fixtures(self):
        """Independent output/exit expectations and held authority."""
        for case in runner.CASES:
            with self.subTest(case=case):
                row = runner.exercise(case)
                self.assertTrue(row['fixture_pass'], row)
                self.assertTrue(row['direct_child_reaped'])
                self.assertTrue(row['direct_child_identity_match'])
                for key, value in row.items():
                    if key.endswith(('_verified', '_allowed')):
                        self.assertIs(value, False)
                for stream in ('stdout', 'stderr'):
                    self.assertLessEqual(row[stream + '_bytes'], runner.MAX_STREAM)
                    if not row['capture_complete']:
                        self.assertIsNone(row[stream + '_sha256'])
                self.assertNotIn('fixture-out', str(row))
                self.assertNotIn('boot_id', row)
                self.assertNotIn('pid', row)

    def test_stream_contract_compatibility(self):
        """Compare the real captured digests with the existing I2B helper."""
        row = runner.exercise('normal')
        self.assertTrue(row['fixture_pass'])
        expected = result_contract._output(b'fixture-out', b'fixture-err')
        self.assertEqual({key: row[key] for key in expected}, expected)
        self.assertEqual(runner.MAX_STREAM, result_contract.MAX_STREAM)

    def test_held_result_composition(self):
        """Actual fixture output matches I2B, but is never a live PASS."""
        row = runner.exercise('normal')
        self.assertTrue(row['fixture_pass'])
        args = result_inputs()
        evidence = args['evidence']
        fields = {key: row[key] for key in result_contract.OUTPUT}
        report = canonical(dict(decode(evidence['report']), **fields,
                                live_pass=False))
        exit_raw = canonical(dict(decode(evidence['initial_exit']), **fields))
        evidence.update(stdout=b'fixture-out', stderr=b'fixture-err',
                        report=report, final_report=report,
                        report_sha256=digest(report), initial_exit=exit_raw,
                        final_exit=exit_raw)
        reviewed = result_contract.review(**args)
        self.assertEqual(reviewed['state'], 'runner-adverse-held')
        self.assertFalse(reviewed['live_pass_verified'])
        self.assertFalse(reviewed['resource_release_allowed'])

    def test_dual_exact_limit(self):
        """Both streams can independently reach exactly four MiB."""
        row = runner.exercise('dual-limit')
        self.assertTrue(row['fixture_pass'])
        for name, value in (('stdout', b'o'), ('stderr', b'e')):
            self.assertEqual(row[name + '_bytes'], 4194304)
            self.assertEqual(row[name + '_sha256'],
                             hashlib.sha256(value * 4194304).hexdigest())

    def test_overflow_stops_live_child(self):
        """Overflow fixtures remain alive until the bounded parent stops them."""
        for _ in range(5):
            for stream in ('stdout', 'stderr'):
                with self.subTest(stream=stream):
                    row = runner.exercise(stream + '-overflow')
                    self.assertTrue(row['fixture_pass'], row)
                    self.assertEqual(row['exit_code'], -9)
                    self.assertFalse(row['capture_complete'])
                    self.assertIsNone(row[stream + '_sha256'])

    def test_changed_identity_refuses_release(self):
        """A changed second observation never releases the blocked child."""
        with patch.object(runner, '_identity', side_effect=[(1,), (2,)]):
            row = runner.exercise('normal')
        self.assertEqual(row['state'], 'unavailable')
        self.assertTrue(row['direct_child_reaped'])
        self.assertFalse(row['direct_child_identity_match'])
        self.assertFalse(row['fixture_pass'])
        self.assertEqual(row['stdout_bytes'], 0)

    def test_invalid_fixture_no_launch(self):
        """No arbitrary commands or user-supplied paths enter Popen."""
        with patch.object(runner.subprocess, 'Popen') as launch:
            for case in ('/bin/sh', '', None, ['normal']):
                with self.subTest(case=case), self.assertRaises(ValueError):
                    runner.exercise(case)
            launch.assert_not_called()

    def test_spawn_failure_redacted(self):
        """Unavailable interpreter is not an expected timeout or success."""
        with patch.object(runner.subprocess, 'Popen', side_effect=OSError('secret')):
            row = runner.exercise('timeout')
        self.assertFalse(row['fixture_pass'])
        self.assertFalse(row['direct_child_reaped'])
        self.assertNotIn('secret', str(row))

    def test_stat_parser(self):
        """Field 22 is stable with a tricky process comm; refuse malformed rows."""
        raw = b'42 (a) b) S 12 ' + b'0 ' * 17 + b'123 0\n'
        self.assertEqual(runner._stat_identity(raw, 42), (12, 123))
        for bad in (b'', raw.replace(b'S 12', b'Z 12'),
                    raw.replace(b'123', b'0'), raw.replace(b'42 (', b'43 ('),
                    raw.replace(b'S 12', b'??? 12')):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                runner._stat_identity(bad, 42)

    def test_no_false_fixture_pass(self):
        """State labels and expected byte counts alone are insufficient."""
        streams = {name: runner.Stream() for name in ('stdout', 'stderr')}
        streams['stdout'].append(b'wrong')
        self.assertFalse(runner._fixture_pass('timeout', 'timeout', streams, -9))
        streams['stdout'] = runner.Stream()
        streams['stdout'].append(b'ready')
        self.assertFalse(runner._fixture_pass('timeout', 'timeout', streams, 0))
        row = runner._report('timeout', 'timeout', streams, False, -9, True)
        self.assertFalse(row['fixture_pass'])
        self.assertIsNone(row['exit_code'])

    def test_cli_help(self):
        """The fixed-fixture CLI keeps help available without execution."""
        proc = subprocess.run([runner.sys.executable, runner.__file__, '--help'],
                              capture_output=True, timeout=5, check=True)
        self.assertIn(b'dual-limit', proc.stdout)
