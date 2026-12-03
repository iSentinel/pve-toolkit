"""Exercise synthetic acquisition without touching any actual cgroup."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import qa_native_acquisition as acquisition


class AcquisitionTests(unittest.TestCase):
    """Require fixed diagnostics and no native authority for any result."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.leaf = self.root / 'fixture'
        self.leaf.mkdir()
        for name, value in acquisition.CONTROL_BYTES.items():
            (self.leaf / name).write_bytes(value if value is not None else b'')
        self.fd = os.open(self.root, acquisition.DIR_FLAGS)
        self.addCleanup(os.close, self.fd)

    def check(self, state='invalid-or-changed-held', scope='fixture',
              pin=None):
        pin = acquisition.scope_pin(self.leaf.stat()) if pin is None else pin
        result = acquisition.review(self.fd, scope, pin)
        self.assertEqual(result['state'], state)
        self.assertTrue(all(v is False for k, v in result.items()
                            if k.endswith(('_allowed', '_verified'))))
        self.assertNotIn(str(self.root), str(result))

    def test_matching(self):
        self.check('synthetic-observations-match-held')

    def test_wrong_pin(self):
        self.check(pin='0' * 64)

    def test_scope_names(self):
        for name in ('..', '../fixture', '/fixture', 'fixture/sub', '', True):
            with self.subTest(name=name):
                self.check(scope=name)

    def test_wrong_controls(self):
        for name, raw in acquisition.CONTROL_BYTES.items():
            if raw is not None:
                with self.subTest(name=name):
                    (self.leaf / name).write_bytes(raw + b'x')
                    self.check()
                    (self.leaf / name).write_bytes(raw)

    def test_missing_control(self):
        (self.leaf / 'cgroup.kill').unlink()
        self.check()

    def test_child(self):
        (self.leaf / 'child').mkdir()
        self.check()

    def test_aliases(self):
        target = self.leaf / 'pids.max'
        for kind in ('symlink', 'hardlink', 'fifo'):
            with self.subTest(kind=kind):
                alias = self.leaf / 'alias'
                if kind == 'symlink':
                    alias.symlink_to(target)
                elif kind == 'hardlink':
                    os.link(target, alias)
                else:
                    os.mkfifo(alias)
                self.check()
                alias.unlink()

    def test_bounds(self):
        (self.leaf / 'pids.max').write_bytes(b'x' * 4097)
        self.check()
        (self.leaf / 'pids.max').write_bytes(b'16\n')
        with patch.object(acquisition, 'MAX_ENTRIES', 10):
            self.check()

    def test_scope_replacement(self):
        pin = acquisition.scope_pin(self.leaf.stat())
        self.leaf.rename(self.root / 'old')
        self.leaf.symlink_to(self.root / 'old', target_is_directory=True)
        self.check(pin=pin)

    def test_changed_between_samples(self):
        sample = acquisition._sample

        def changed(fd):
            result = sample(fd)
            (self.leaf / 'extra').write_bytes(b'changed')
            return result

        with patch.object(acquisition, '_sample', side_effect=changed):
            self.check()

    def test_read_failure(self):
        with patch.object(acquisition, '_read', side_effect=OSError('canary')):
            self.check()
