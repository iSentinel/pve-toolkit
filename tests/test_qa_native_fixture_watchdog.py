"""Review native source candidates and exercise the local outer watchdog."""
import ast
import hashlib
import subprocess
import unittest
from unittest.mock import Mock, patch

import qa_native_fixture_draft as fixture
import qa_outer_watchdog as watchdog


class NativeFixtureWatchdogTests(unittest.TestCase):
    """No descendant, cgroup, native runner or lab workload is launched."""

    def test_source_closure(self):
        self.assertEqual(set(fixture.SOURCES), {'detached-descendant',
                         'inherited-pipe-holder', 'resource-limit'})
        inventory = fixture.inventory()
        for name, raw in fixture.SOURCES.items():
            with self.subTest(name=name):
                self.assertLess(len(raw), 4096)
                ast.parse(raw)
                compile(raw, '<review-only>', 'exec')
                self.assertEqual(inventory['cases'][name], {
                    'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()})
        self.assertFalse(inventory['execution_allowed'])
        self.assertFalse(inventory['containment_verified'])

    def test_phase_deadlines(self):
        for now, cleanup, expected in ((100, False, 110), (270, False, 275),
                                       (275, True, 280), (279, True, 280)):
            with self.subTest(now=now, cleanup=cleanup):
                self.assertEqual(watchdog.phase_deadline(100, now, cleanup),
                                 expected)

    def test_expired_budget(self):
        for now, cleanup in ((275, False), (280, False), (280, True)):
            with self.subTest(now=now), self.assertRaises(TimeoutError):
                watchdog.phase_deadline(100, now, cleanup)

    def test_invalid_clock(self):
        for start, now, cleanup in ((100, 99, False), (True, 100, False),
                                   (0, float('nan'), False), (0, 1, 1)):
            with self.subTest(start=start, now=now), self.assertRaises(ValueError):
                watchdog.phase_deadline(start, now, cleanup)

    def test_real_fixed_children(self):
        for case in watchdog.FIXTURES:
            with self.subTest(case=case):
                result = watchdog.exercise(case)
                self.assertTrue(result['fixture_pass'], result)
                self.assertTrue(result['direct_child_reaped'])
                self.assertFalse(result['hard_deadline_verified'])
                self.assertFalse(result['execution_allowed'])

    def test_unknown_case_refuses_before_spawn(self):
        with patch.object(watchdog.subprocess, 'Popen') as spawn:
            for case in ('resource-limit', 'detached-descendant', [], None):
                with self.subTest(case=case), self.assertRaises(ValueError):
                    watchdog.exercise(case)
            spawn.assert_not_called()

    def test_late_success_not_accepted(self):
        proc = Mock()
        proc.wait.return_value = 0
        with patch.object(watchdog.time, 'monotonic', side_effect=[1, 3]):
            with self.assertRaises(TimeoutError):
                watchdog._wait(proc, 2)

    def test_unknown_cleanup_not_pass(self):
        proc = Mock()
        proc.poll.return_value = None
        proc.wait.side_effect = subprocess.TimeoutExpired('fixed', 1)
        with patch.object(watchdog.subprocess, 'Popen', return_value=proc):
            row = watchdog.exercise('stall')
        self.assertFalse(row['fixture_pass'])
        self.assertFalse(row['direct_child_reaped'])
        proc.kill.assert_called_once()

    def test_spawn_error_redacted(self):
        with patch.object(watchdog.subprocess, 'Popen',
                          side_effect=OSError('canary')):
            row = watchdog.exercise('complete')
        self.assertFalse(row['fixture_pass'])
        self.assertNotIn('canary', str(row))
