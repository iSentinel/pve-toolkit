"""Check that guests wait for the SR-IOV boot restore to finish.

These checks read the unit file only. Nothing is started or changed.
"""
import configparser
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UNIT = (ROOT / 'source/pve9/pve-toolkit-sriov/usr/lib/systemd/system'
        / 'pve-toolkit-sriov-restore.service')
# Native PVE units that start guests at boot: normal and HA-managed guests.
GUEST_STARTERS = {'pve-guests.service', 'pve-ha-lrm.service'}


def unit_values(section: str, key: str) -> set[str]:
    """Return all space separated values of one unit file setting."""
    parser = configparser.ConfigParser(strict=False, interpolation=None)
    parser.optionxform = str  # keep the systemd key names as written
    parser.read_string(UNIT.read_text())
    return set(parser.get(section, key, fallback='').split())


class SriovBootOrderTests(unittest.TestCase):
    """Guests start after restore ends; restore never waits for guests."""

    def test_guest_starters_wait_for_restore(self):
        self.assertLessEqual(GUEST_STARTERS, unit_values('Unit', 'Before'))

    def test_restore_does_not_wait_for_guest_starters(self):
        self.assertFalse(GUEST_STARTERS & unit_values('Unit', 'After'))

    def test_order_only_no_hard_dependency(self):
        # A failed restore must not stop unrelated guests from starting.
        for key in ('Requires', 'Requisite', 'BindsTo', 'RequiredBy'):
            for section in ('Unit', 'Install'):
                self.assertFalse(GUEST_STARTERS & unit_values(section, key))

    def test_oneshot_counts_as_finished_only_after_exit(self):
        self.assertEqual(unit_values('Service', 'Type'), {'oneshot'})
        self.assertEqual(unit_values('Service', 'RemainAfterExit'), {'yes'})

    def test_wait_is_bounded(self):
        (value,) = unit_values('Service', 'TimeoutStartSec')
        self.assertTrue(value.isdigit())
        self.assertTrue(0 < int(value) <= 900)

    def test_enabled_for_boot(self):
        self.assertEqual(unit_values('Install', 'WantedBy'), {'multi-user.target'})


if __name__ == '__main__':
    unittest.main()
