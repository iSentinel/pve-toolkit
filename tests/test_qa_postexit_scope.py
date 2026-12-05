"""Test synthetic post-exit scope composition without native cgroup operations."""
import os
import unittest
from unittest.mock import patch

import qa_gate_phase as phase
import qa_native_acquisition as acquisition
import qa_postexit_scope as postexit
import test_qa_cgroup_fixture_acquisition as scope_fixtures
import test_qa_gate_phase as journal_fixtures


class PostexitTests(unittest.TestCase):
    """Require a held cleanup claim and the originally pinned synthetic leaf."""

    def setUp(self):
        self.journal = journal_fixtures.PhaseTests('test_ordered_readback')
        self.journal.setUp()
        self.addCleanup(self.journal.doCleanups)
        self.fixture = scope_fixtures.AcquisitionTests('test_matching')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.scope = self.fixture.leaf
        self.fd = os.open(self.scope, acquisition.DIR_FLAGS)
        self.addCleanup(os.close, self.fd)
        self.pin = acquisition.scope_pin(os.fstat(self.fd))
        self.binding = postexit.binding_pin(self.journal.payload, self.pin)

    def record(self, reaped=True):
        """Persist a fixed test cleanup claim."""
        self.journal.reserve()
        phase.record_cleanup(self.journal.store.fd, self.journal.name,
                             self.journal.payload, reaped)

    def check(self, state='invalid-or-changed-held', **overrides):
        """Require a narrow diagnostic and explicitly withheld authority."""
        args = dict(parent=self.fixture.fd, name='fixture', scope_fd=self.fd,
                    scope_pin=self.pin, expected_binding=self.binding)
        args.update(overrides)
        result = postexit.review(self.journal.store.fd, self.journal.name,
                                 self.journal.payload, **args)
        self.assertEqual(result['state'], state)
        for key, value in result.items():
            if key.endswith(('_allowed', '_verified', '_authenticated')):
                self.assertIs(value, False)
        self.assertNotIn(str(self.scope), str(result))

    def test_empty_scope(self):
        self.record()
        self.check('synthetic-empty-claims-match-held')

    def test_missing_cleanup(self):
        self.journal.reserve()
        self.check('cleanup-not-corroborated-held')

    def test_uncertain_cleanup(self):
        self.record(False)
        self.check('cleanup-not-corroborated-held')

    def test_binding_mismatch(self):
        self.record()
        for kwargs in ({'expected_binding': 'a' * 64}, {'scope_pin': 'b' * 64},
                       {'name': '../fixture'}):
            with self.subTest(kwargs=kwargs):
                self.check('binding-mismatch-held', **kwargs)

    def test_invalid_receipt_binding(self):
        for value in (b'', b'x' * 65537, None, True):
            with self.subTest(value_type=type(value)):
                with self.assertRaises(ValueError):
                    postexit.binding_pin(value, self.pin)

    def test_nonempty_or_conflicting_controls(self):
        self.record()
        for name, value in (('cgroup.events', b'populated 1\nfrozen 0\n'),
                            ('cgroup.procs', b'42\n'), ('pids.current', b'1\n'),
                            ('cgroup.events', b'populated 0\nfrozen 1\n')):
            with self.subTest(name=name, value=value):
                path = self.scope / name
                old = path.read_bytes()
                path.write_bytes(value)
                self.check()
                path.write_bytes(old)

    def test_changed_scope(self):
        self.record()
        self.scope.rename(self.fixture.root / 'old')
        self.scope.mkdir()
        self.check()

    def test_wrong_descriptor(self):
        self.record()
        self.check(scope_fd=self.fixture.fd)

    def test_child_scope(self):
        self.record()
        (self.scope / 'descendant').mkdir()
        self.check()

    def test_late_observation(self):
        self.record()
        with patch.object(postexit.time, 'monotonic', side_effect=[0, 6]):
            self.check()

    def test_drift_between_samples(self):
        self.record()
        sample = postexit._sample

        def change(*args):
            """Make a control inconsistent between observations."""
            result = sample(*args)
            (self.scope / 'cgroup.procs').write_bytes(b'42\n')
            return result

        with patch.object(postexit, '_sample', side_effect=change):
            self.check()

    def test_cleanup_drift(self):
        self.record()
        sample = postexit._sample
        path = self.journal.store.root / phase._cleanup_leaf(self.journal.name)

        def change(*args):
            """Corrupt the earlier cleanup record after scope observation."""
            result = sample(*args)
            path.write_bytes(b'corrupt')
            return result

        with patch.object(postexit, '_sample', side_effect=change):
            self.check()
