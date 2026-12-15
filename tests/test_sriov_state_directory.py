"""The SR-IOV state folder exists before any SR-IOV code needs it.

On a lab node /var/lib/pve-toolkit-sriov was never created, so
pve-toolkit-sriov-restore failed at boot with "Job parent directory
unavailable". The package now creates the folder on install, and both
services ask systemd to create it when it is missing.
"""
from pathlib import Path
import unittest

PACKAGE = Path(__file__).resolve().parents[1] / 'source/pve9/pve-toolkit-sriov'
UNITS = PACKAGE / 'usr/lib/systemd/system'
STATE = '/var/lib/pve-toolkit-sriov'


class StateDirectoryTests(unittest.TestCase):
    """Both creation paths for the SR-IOV state folder are in place."""

    def test_code_uses_the_folder(self):
        """The job code keeps its files below the state folder."""
        jobs = (PACKAGE / 'usr/lib/python3/dist-packages/pve_toolkit_sriov'
                / 'jobs.py').read_text()
        self.assertIn(f'Path("{STATE}/jobs")', jobs)

    def test_postinst_creates_the_folder(self):
        """Install creates the folder root-only, before the services start."""
        text = (PACKAGE / 'DEBIAN/postinst').read_text()
        line = f'install -d -m 0700 -o root -g root {STATE}'
        self.assertIn(line, text)
        self.assertLess(text.index(line), text.index('pvetk_enable'))

    def test_services_create_a_missing_folder(self):
        """systemd recreates the folder, for example after a manual delete."""
        for name in ('pve-toolkit-sriov-restore.service',
                     'pve-toolkit-sriovd.service'):
            with self.subTest(unit=name):
                lines = (UNITS / name).read_text().splitlines()
                self.assertIn('StateDirectory=pve-toolkit-sriov', lines)
                self.assertIn('StateDirectoryMode=0700', lines)


if __name__ == '__main__':
    unittest.main()
