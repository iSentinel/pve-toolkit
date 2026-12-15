"""The SR-IOV state folder exists before any SR-IOV code needs it.

On a lab node /var/lib/pve-toolkit-sriov was never created, so
pve-toolkit-sriov-restore failed at boot with "Job parent directory
unavailable". postinst now creates a missing folder. An existing folder
is kept as it is when it is safe, and the install stops when it is not,
so foreign or unsafe state is never taken over without a person.
"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

PACKAGE = Path(__file__).resolve().parents[1] / 'source/pve9/pve-toolkit-sriov'
POSTINST = PACKAGE / 'DEBIAN/postinst'
STATE = '/var/lib/pve-toolkit-sriov'


def state_block() -> str:
    """Return the postinst lines that handle the state folder."""
    text = POSTINST.read_text()
    start = text.index('SRIOV_STATE=')
    end = text.index('\nfi\n', start) + len('\nfi\n')
    return text[start:end]


class StateFolderTests(unittest.TestCase):
    """Run the postinst state folder lines against a test folder."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name) / 'pve-toolkit-sriov'

    def run_block(self) -> int:
        """Run the block with the test folder; return the exit code."""
        script = state_block().replace(STATE, str(self.state))
        result = subprocess.run(['sh', '-ec', script], capture_output=True,
                                text=True, check=False)
        return result.returncode

    def test_code_uses_the_folder(self):
        """The job code keeps its files below the state folder."""
        jobs = (PACKAGE / 'usr/lib/python3/dist-packages/pve_toolkit_sriov'
                / 'jobs.py').read_text()
        self.assertIn(f'Path("{STATE}/jobs")', jobs)

    def test_block_runs_before_the_services_are_enabled(self):
        text = POSTINST.read_text()
        self.assertLess(text.index('SRIOV_STATE='),
                        text.index('pvetk_enable'))

    @unittest.skipUnless(os.geteuid() == 0, 'creates a root-owned folder')
    def test_missing_folder_is_created_root_only(self):
        self.assertEqual(self.run_block(), 0)
        info = self.state.stat()
        self.assertEqual((info.st_uid, info.st_mode & 0o777), (0, 0o700))

    def test_existing_safe_folder_is_kept_unchanged(self):
        """Retained jobs and receipts stay, and the mode is not changed."""
        (self.state / 'jobs').mkdir(parents=True)
        receipt = self.state / 'jobs' / ('a' * 32 + '.json')
        receipt.write_text('{"state": "interrupted"}\n')
        self.state.chmod(0o750)
        if os.geteuid() != 0:
            self.skipTest('the folder must be owned by root')
        self.assertEqual(self.run_block(), 0)
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o750)
        self.assertEqual(receipt.read_text(), '{"state": "interrupted"}\n')

    def test_symlink_is_refused(self):
        target = self.state.parent / 'elsewhere'
        target.mkdir()
        self.state.symlink_to(target)
        self.assertEqual(self.run_block(), 1)
        self.assertTrue(self.state.is_symlink())

    def test_file_instead_of_folder_is_refused(self):
        self.state.write_text('')
        self.assertEqual(self.run_block(), 1)
        self.assertTrue(self.state.is_file())

    def test_folder_writable_by_others_is_refused(self):
        self.state.mkdir()
        self.state.chmod(0o777)
        self.assertEqual(self.run_block(), 1)
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o777)

    @unittest.skipUnless(os.geteuid() == 0, 'needs chown')
    def test_folder_of_another_user_is_refused(self):
        self.state.mkdir(mode=0o700)
        os.chown(self.state, 1000, 1000)
        self.assertEqual(self.run_block(), 1)
        self.assertEqual(self.state.stat().st_uid, 1000)


if __name__ == '__main__':
    unittest.main()
