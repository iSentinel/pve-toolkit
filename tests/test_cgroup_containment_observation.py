"""Verify read-only cgroup admission evidence without touching control files."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    'cgroup_observer', Path(__file__).resolve().parents[1] /
    'tools/cgroup_containment_observation.py')
OBS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(OBS)


def mount(options='rw', super_options='rw'):
    """Construct the relevant mountinfo fields for a synthetic scope."""
    return (f'1 0 0:1 / /sys/fs/cgroup {options} - '
            f'cgroup2 cgroup {super_options}\n')


class CgroupObservationTests(unittest.TestCase):
    """No mount observation can authorize process execution or release."""

    def test_read_only_mount_options(self):
        """Both mount and superblock restrictions count."""
        self.assertEqual(OBS.mount_mode(mount('ro')), 'read-only')
        self.assertEqual(OBS.mount_mode(mount('rw', 'ro')), 'read-only')
        self.assertEqual(OBS.mount_mode(mount()), 'read-write-reported')

    def test_ambiguous_mount_refused(self):
        """A duplicate mount or malformed row is not reliable evidence."""
        self.assertEqual(OBS.mount_mode(mount() * 2), 'unavailable')
        with self.assertRaises(ValueError):
            OBS.mount_mode('broken row')

    def test_membership_classification(self):
        """Visible root and non-root do not prove a delegated scope."""
        self.assertEqual(OBS.membership_state('0::/\n'), 'visible-root')
        self.assertEqual(OBS.membership_state('0::/fixture\n'), 'non-root-reported')
        self.assertEqual(OBS.membership_state('0::/\n0::/fixture\n'), 'unavailable')

    def test_rw_observation_never_authorizes(self):
        """Even reported writable controls never approve execution."""
        with patch.object(OBS, 'bounded_text', side_effect=[mount(), '0::/test\n']), \
                patch.object(OBS.os, 'statvfs', return_value=SimpleNamespace(f_flag=0)), \
                patch.object(Path, 'is_file', return_value=True):
            report = OBS.observe()
        self.assertEqual(report['mount'], 'read-write-reported')
        self.assertTrue(all(report['controls'].values()))
        for name in ('delegation_verified', 'containment_verified',
                     'measurement_allowed', 'release_allowed'):
            self.assertIs(report[name], False)

    def test_unavailable_evidence(self):
        """Unreadable proc data cannot result in a positive claim."""
        with patch.object(OBS, 'bounded_text', side_effect=OSError('fixture')):
            report = OBS.observe()
        self.assertEqual(report['mount'], 'unavailable')
        self.assertFalse(report['containment_verified'])
