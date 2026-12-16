"""The SR-IOV state folder is trusted only when it matches its marker.

On a lab node /var/lib/pve-toolkit-sriov was never created, so
pve-toolkit-sriov-restore failed at boot. The package now creates the
folder on a clean first install only, together with a marker outside
the folder. Every other case (legacy upgrade, lost or replaced folder,
retained data without a marker) blocks restore and new jobs until an
administrator reviews the node and adopts the state explicitly.
"""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_sriov_retired_diagnostics import jobs
from pve_toolkit_sriov import ctl, state_init

PACKAGE = Path(__file__).resolve().parents[1] / 'source/pve9/pve-toolkit-sriov'
POSTINST = PACKAGE / 'DEBIAN/postinst'
# Real paths, saved before any test replaces them.
REAL_MARKER = state_init.MARKER
REAL_STATE = state_init.STATE_ROOT


class Layout(unittest.TestCase):
    """Point the state checks at a disposable node layout."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.state = base / 'var-lib-pve-toolkit-sriov'
        self.marker = base / 'etc-pve-toolkit' / 'sriov-state.json'
        self.config = base / 'etc-pve-toolkit-sriov'
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        for name, value in (('STATE_ROOT', self.state),
                            ('MARKER', self.marker),
                            ('CONFIG_DIR', self.config)):
            stack.enter_context(patch.object(state_init, name, value))


class StateMarkerTests(Layout):
    """Classify and set up the state folder."""

    def state_name(self) -> str:
        """Return the current classification."""
        return state_init.observe()['state']

    def test_clean_first_install_creates_folder_and_marker(self):
        report = state_init.initialize()
        self.assertEqual(report['state'], 'initialized')
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o700)
        data = json.loads(self.marker.read_text())
        self.assertEqual(data['method'], 'first-install')
        self.assertEqual((self.state / 'state-id').read_text().strip(),
                         data['state_id'])

    def test_reinstall_changes_nothing(self):
        state_init.initialize()
        before = self.marker.read_bytes()
        self.assertEqual(state_init.initialize()['state'], 'initialized')
        self.assertEqual(self.marker.read_bytes(), before)

    def test_legacy_upgrade_with_settings_needs_review(self):
        """Old releases left settings but never set up the folder."""
        (self.config / 'adapters').mkdir(parents=True)
        report = state_init.initialize()
        self.assertEqual(report['state'], 'review')
        self.assertIn('guidance', report)
        self.assertFalse(self.state.exists())
        self.assertFalse(self.marker.exists())

    def test_legacy_folder_without_marker_needs_review(self):
        (self.state / 'jobs').mkdir(parents=True, mode=0o700)
        self.state.chmod(0o700)
        self.assertEqual(state_init.initialize()['state'], 'review')
        self.assertFalse(self.marker.exists())

    def test_interrupted_first_install_is_finished(self):
        """Only the identifier file was written before the stop."""
        self.state.mkdir(mode=0o700)
        (self.state / 'state-id').write_text('0' * 32 + '\n')
        self.assertEqual(state_init.initialize()['state'], 'initialized')

    def test_deleted_folder_blocks_after_reinstall(self):
        """Losing receipts must not be hidden by a reinstall or reboot."""
        state_init.initialize()
        (self.state / 'state-id').unlink()
        self.state.rmdir()
        self.assertEqual(state_init.initialize()['state'], 'review')
        self.assertFalse(self.state.exists())
        with self.assertRaises(state_init.StateReviewError):
            state_init.require_initialized()

    def test_replaced_folder_blocks(self):
        state_init.initialize()
        (self.state / 'state-id').write_text('f' * 32 + '\n')
        self.assertEqual(self.state_name(), 'review')

    def test_purge_and_reinstall_keep_retained_state(self):
        """Purge keeps both the folder and the marker, so they still match."""
        state_init.initialize()
        (self.state / 'jobs').mkdir(mode=0o700)
        self.assertEqual(state_init.initialize()['state'], 'initialized')
        state_init.require_initialized()

    def test_adopt_records_review(self):
        (self.config / 'adapters').mkdir(parents=True)
        report = state_init.adopt()
        self.assertEqual(report['state'], 'initialized')
        data = json.loads(self.marker.read_text())
        self.assertEqual(data['method'], 'adopted')

    def test_broken_marker_needs_review(self):
        state_init.initialize()
        self.marker.write_text('{}')
        self.assertEqual(self.state_name(), 'review')

    def test_unsafe_folders_stop_the_install(self):
        """A link, a file or a folder writable by others is never used."""
        target = self.state.parent / 'elsewhere'
        target.mkdir()
        for make in (lambda: self.state.symlink_to(target),
                     lambda: self.state.write_text(''),
                     lambda: (self.state.mkdir(), self.state.chmod(0o777))):
            with self.subTest(make=make):
                make()
                with self.assertRaises(state_init.StateReviewError):
                    state_init.initialize()
                with self.assertRaises(state_init.StateReviewError):
                    state_init.adopt()
                self.assertFalse(self.marker.exists())
                if self.state.is_dir() and not self.state.is_symlink():
                    self.state.rmdir()
                else:
                    self.state.unlink()


class StateGateTests(Layout):
    """Restore admission and the command line use the same check."""

    def test_admission_refuses_untrusted_folder(self):
        self.state.mkdir(mode=0o700)
        with patch.object(jobs, 'JOB_DIR', self.state / 'jobs'), \
                patch.object(jobs.writer_lock, 'require_default_lock_held'), \
                patch.object(jobs.writer_lock, 'require_clear_publication'):
            with self.assertRaisesRegex(RuntimeError, 'needs review'):
                jobs.require_root_local_admission()

    def test_adopt_requires_confirm(self):
        args = ctl.build_parser().parse_args(['state', '--adopt'])
        with self.assertRaisesRegex(ValueError, '--confirm'):
            ctl._state_cli(args)
        self.assertFalse(self.marker.exists())

    def test_report_is_read_only(self):
        args = ctl.build_parser().parse_args(['state'])
        self.assertFalse(ctl._needs_root(args))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ctl._state_cli(args)['state'], 'clean')
        self.assertFalse(self.state.exists())

    def test_postinst_initializes_before_services(self):
        text = POSTINST.read_text()
        self.assertLess(text.index('pve-toolkit-sriovctl state --initialize'),
                        text.index('pvetk_enable'))

    def test_marker_lives_outside_backed_up_settings(self):
        """SR-IOV backup restore replaces /etc/pve-toolkit-sriov only."""
        from pve_toolkit_sriov import backups
        self.assertNotIn(backups.CONFIG_DIR, REAL_MARKER.parents)
        self.assertNotIn(REAL_STATE, REAL_MARKER.parents)


if __name__ == '__main__':
    unittest.main()
