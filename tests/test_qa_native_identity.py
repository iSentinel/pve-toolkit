"""Test the held local identity and mount evidence boundary."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import qa_native_identity as identity


def mount(mid=12, options='ro', fs='cgroup2', super_options='rw',
          path='/sys/fs/cgroup'):
    """Return a small synthetic mountinfo record."""
    return (f'{mid} 1 0:2 / {path} {options} - {fs} none '
            f'{super_options}\n').encode()


class NativeIdentityTests(unittest.TestCase):
    """Matching self claims never authorize native operations."""

    def setUp(self):
        self.pins = {key: 'a' * 64 for key in identity.PINS}

    def check_held(self, result, state):
        """Require fixed diagnostics and all authority flags false."""
        self.assertEqual(result['state'], state)
        for key, value in result.items():
            if key.endswith(('_verified', '_allowed')):
                self.assertIs(value, False)
        self.assertNotIn('a' * 64, str(result))

    def test_mount_modes(self):
        for left, right, expected in (('ro', 'rw', 'read-only'),
                                      ('rw', 'ro', 'read-only'),
                                      ('rw', 'rw', 'rw-reported')):
            with self.subTest(left=left, right=right):
                self.assertEqual(identity._mount_claim(
                    mount(options=left, super_options=right), 12)[1], expected)

    def test_mount_refusals(self):
        for raw in (mount(mid=13), mount(fs='tmpfs'), mount()*2,
                    mount(path='/elsewhere'), mount(options='rw,ro'),
                    mount(options='relatime'), b'broken\n'):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    identity._mount_claim(raw, 12)

    def test_fdinfo(self):
        self.assertEqual(identity._mount_id(b'pos:\t0\nmnt_id:\t12\n'), 12)
        for raw in (b'', b'mnt_id: 0', b'mnt_id: 1\nmnt_id: bad',
                    b'mnt_id: 1\nmnt_id: 2', b'mnt_id: -2', b'mnt_id:\n12'):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    identity._mount_id(raw)

    def test_matching(self):
        with patch.object(identity, '_sample', return_value=(self.pins, 'read-only')):
            self.check_held(identity.review(self.pins), 'local-claims-match-held')

    def test_pin_changes(self):
        for key in identity.PINS:
            with self.subTest(key=key):
                changed = dict(self.pins, **{key: 'b' * 64})
                with patch.object(identity, '_sample', side_effect=[
                        (self.pins, 'read-only'), (changed, 'read-only')]):
                    self.check_held(identity.review(self.pins), 'mismatch-or-late-held')

    def test_stable_wrong_pin(self):
        changed = dict(self.pins, executable_sha256='b' * 64)
        with patch.object(identity, '_sample',
                          return_value=(changed, 'read-only')):
            self.check_held(identity.review(self.pins), 'mismatch-or-late-held')

    def test_mount_mode_drift(self):
        with patch.object(identity, '_sample', side_effect=[
                (self.pins, 'read-only'), (self.pins, 'rw-reported')]):
            self.check_held(identity.review(self.pins), 'mismatch-or-late-held')

    def test_missing_or_late(self):
        with patch.object(identity, '_sample', side_effect=OSError):
            self.check_held(identity.review(self.pins), 'unavailable-held')
        with patch.object(identity, '_sample', return_value=(self.pins, 'read-only')):
            with patch.object(identity.time, 'monotonic_ns', side_effect=[0, identity.MAX_SPAN+1]):
                self.check_held(identity.review(self.pins), 'mismatch-or-late-held')

    def test_invalid_pins_no_acquisition(self):
        with patch.object(identity, '_sample') as sample:
            self.check_held(identity.review({}), 'invalid-pins-held')
            sample.assert_not_called()

    def test_self_executable_hash(self):
        import hashlib
        with open('/proc/self/exe', 'rb') as stream:
            expected = hashlib.file_digest(stream, 'sha256').hexdigest()
        self.assertEqual(identity._executable(), expected)


if __name__ == '__main__':
    unittest.main()
