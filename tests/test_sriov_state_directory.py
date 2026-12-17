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
import os
from pathlib import Path
import subprocess
import sys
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
ID = '0123456789abcdef' * 2


class Crash(Exception):
    """Stands for a power loss right after a durable step."""


@contextlib.contextmanager
def crash_after(count: int):
    """Let `count` durable steps finish, then stop at the next one.

    Each folder creation, file write and record removal counts as a step.
    The step itself completes before the stop, like a crash after fsync.
    """
    done = [0]

    def wrap(function):
        def step(*args, **kwargs):
            if done[0] == count:
                raise Crash()
            function(*args, **kwargs)
            done[0] += 1
        return step

    with patch.object(state_init, 'atomic_write',
                      wrap(state_init.atomic_write)), \
            patch.object(state_init, '_make_dir',
                         wrap(state_init._make_dir)), \
            patch.object(state_init, '_drop_pending',
                         wrap(state_init._drop_pending)):
        yield


class Layout(unittest.TestCase):
    """Point the state checks at a disposable node layout."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.state = base / 'var-lib-pve-toolkit-sriov'
        self.marker = base / 'etc-pve-toolkit' / 'sriov-state.json'
        self.config = base / 'etc-pve-toolkit-sriov'
        self.pending = self.marker.with_name('sriov-state.pending')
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

    def write_pending(self, method: str = 'first-install') -> None:
        """Leave the record of an unfinished setup run."""
        self.marker.parent.mkdir(exist_ok=True)
        self.pending.write_text(json.dumps({
            'schema': state_init.PENDING_SCHEMA, 'state_id': ID,
            'method': method}))
        self.pending.chmod(0o600)

    def test_damaged_record_is_never_replaced(self):
        """A broken record needs review even when no folder exists."""
        self.marker.parent.mkdir()
        for make in (lambda: self.pending.write_text('{}'),
                     lambda: self.pending.write_text(ID),
                     lambda: os.mkfifo(self.pending, 0o600),
                     lambda: (self.write_pending(),
                              self.pending.chmod(0o666))):
            with self.subTest(make=make):
                make()
                self.assertEqual(state_init.initialize()['state'], 'review')
                self.assertFalse(self.state.exists())
                self.pending.unlink()

    def test_interrupted_adoption_is_not_finished_by_install(self):
        """Only the administrator may finish an adoption."""
        self.write_pending('adopted')
        self.assertEqual(state_init.initialize()['state'], 'review')
        self.assertFalse(self.marker.exists())
        self.assertEqual(state_init.adopt()['state'], 'initialized')
        data = json.loads(self.marker.read_text())
        self.assertEqual((data['state_id'], data['method']), (ID, 'adopted'))

    def reset_layout(self) -> None:
        """Remove every piece of state so the next case starts fresh."""
        for path in (self.marker, self.pending, self.state / 'state-id'):
            path.unlink(missing_ok=True)
        for folder in (self.state, self.marker.parent):
            if folder.exists():
                folder.rmdir()

    def pending_id(self) -> str | None:
        """Return the identifier kept in the pending record, if any."""
        if not self.pending.exists():
            return None
        return json.loads(self.pending.read_text())['state_id']

    def test_crash_at_every_step_keeps_the_first_identifier(self):
        """Stop at one step boundary up to three times, then finish.

        Every boundary is tried on a fresh layout. The identifier that
        first reached the pending record must be the one that ends up in
        the marker and in the folder.
        """
        for boundary in range(6):
            with self.subTest(boundary=boundary):
                self.reset_layout()
                self.assertFalse(self.marker.parent.exists())
                first = None
                for _ in range(3):
                    # A resumed run skips finished steps, so it may now
                    # end before this boundary; that counts as finished.
                    try:
                        with crash_after(boundary):
                            state_init.initialize()
                    except Crash:
                        pass
                    first = first or self.pending_id()
                    self.assertNotEqual(self.state_name(), 'review')
                    # While a record exists it keeps the first identifier.
                    self.assertIn(self.pending_id(), (None, first))
                state_init.initialize()
                data = json.loads(self.marker.read_text())
                self.assertEqual(
                    (self.state / 'state-id').read_text().strip(),
                    data['state_id'])
                if first:
                    self.assertEqual(data['state_id'], first)
                self.assertEqual(self.state_name(), 'initialized')
                self.assertFalse(self.pending.exists())

    def test_leftover_record_of_other_kind_is_kept(self):
        """Same identifier but another kind of setup needs review."""
        for marker_kind, record_kind in (('first-install', 'adopted'),
                                         ('adopted', 'first-install')):
            with self.subTest(marker=marker_kind, record=record_kind):
                self.reset_layout()
                if marker_kind == 'adopted':
                    state_init.adopt()
                else:
                    state_init.initialize()
                data = json.loads(self.marker.read_text())
                self.write_pending(record_kind)
                record = json.loads(self.pending.read_text())
                record['state_id'] = data['state_id']
                self.pending.write_text(json.dumps(record))
                self.assertEqual(state_init.initialize()['state'], 'review')
                self.assertTrue(self.pending.exists())

    def test_interrupted_first_install_is_finished(self):
        """The record proves this package started the folder."""
        for files in ({}, {'state-id': ID + '\n'}):
            with self.subTest(files=files):
                self.write_pending()
                self.state.mkdir(mode=0o700)
                for name, text in files.items():
                    (self.state / name).write_text(text)
                self.assertEqual(state_init.initialize()['state'],
                                 'initialized')
                self.assertFalse(self.pending.exists())
                for path in (self.marker, self.state / 'state-id'):
                    path.unlink()
                self.state.rmdir()

    def test_record_before_folder_is_finished(self):
        self.write_pending()
        self.assertEqual(state_init.initialize()['state'], 'initialized')

    def test_empty_folder_without_marker_needs_review(self):
        """Missing settings do not prove that no receipts were lost."""
        self.state.mkdir(mode=0o700)
        self.assertEqual(state_init.initialize()['state'], 'review')
        self.assertFalse(self.marker.exists())

    def test_lone_identifier_without_record_needs_review(self):
        self.state.mkdir(mode=0o700)
        (self.state / 'state-id').write_text(ID + '\n')
        self.assertEqual(state_init.initialize()['state'], 'review')

    def test_record_with_other_data_needs_review(self):
        self.write_pending()
        (self.state / 'jobs').mkdir(parents=True, mode=0o700)
        self.state.chmod(0o700)
        self.assertEqual(state_init.initialize()['state'], 'review')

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

    def test_identifiers_must_be_canonical(self):
        """Empty or odd identifiers never match, even when equal."""
        state_init.initialize()
        for value in ('', 'ABCDEF' * 5 + 'AB', 'x'):
            with self.subTest(value=value):
                data = json.loads(self.marker.read_text())
                data['state_id'] = value
                self.marker.write_text(json.dumps(data))
                (self.state / 'state-id').write_text(value)
                self.assertEqual(self.state_name(), 'review')

    def test_named_pipe_does_not_block(self):
        """A pipe in place of an evidence file is refused at once."""
        state_init.initialize()
        code = ('import sys; sys.path[:0] = sys.argv[1:2]\n'
                'from pathlib import Path\n'
                'from pve_toolkit_sriov import state_init as s\n'
                's.MARKER = Path(sys.argv[2]); s.CONFIG_DIR = Path(sys.argv[3])\n'
                'print(s.observe(Path(sys.argv[4]))["state"])\n')
        package = str(Path(state_init.__file__).parents[1])
        for path in (self.marker, self.state / 'state-id'):
            with self.subTest(path=path.name):
                saved = path.read_bytes()
                path.unlink()
                os.mkfifo(path, 0o600)
                result = subprocess.run(
                    [sys.executable, '-c', code, package, str(self.marker),
                     str(self.config), str(self.state)],
                    capture_output=True, text=True, timeout=10, check=False)
                self.assertEqual(result.stdout.strip(), 'review', result.stderr)
                path.unlink()
                path.write_bytes(saved)
                path.chmod(0o600)

    def test_writable_evidence_needs_review(self):
        state_init.initialize()
        for path in (self.marker, self.state / 'state-id'):
            with self.subTest(path=path.name):
                path.chmod(0o666)
                self.assertEqual(self.state_name(), 'review')
                path.chmod(0o600)

    def test_linked_marker_folder_needs_review(self):
        """The folder holding the marker may not be a link."""
        state_init.initialize()
        real = self.marker.parent.with_name('real-etc')
        self.marker.parent.rename(real)
        self.marker.parent.symlink_to(real)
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
