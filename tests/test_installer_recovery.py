"""Check the installer's dpkg inventory and interrupted-install recovery.

Every dpkg call is replaced by fixed text; nothing on the host is read.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / 'installer/standard/install.py'
MANIFEST = json.loads((ROOT / 'installer/standard/manifest.json').read_text())
CORE = 'pve-toolkit-core'
HALF = 'install ok half-configured'
OK = 'install ok installed'


def load():
    """Load install.py by its path."""
    spec = importlib.util.spec_from_file_location('suite_install', INSTALLER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def query(lines, code=0):
    """Return a fake dpkg-query result with one row per line."""
    text = ''.join('\t'.join(row) + '\n' for row in lines)
    return subprocess.CompletedProcess([], code, text, '')


class InventoryTests(unittest.TestCase):
    """_dpkg_inventory() keeps every package instance and trusts no gaps."""

    def setUp(self):
        self.module = load()

    def inventory(self, lines, code=0):
        """Run _dpkg_inventory() on fixed dpkg-query output."""
        with patch.object(self.module.subprocess, 'run', return_value=query(lines, code)):
            return self.module._dpkg_inventory()

    def test_multiarch_instances_stay_apart(self):
        rows = self.inventory([('libx:amd64', OK, '1'), ('libx:i386', HALF, '1')])
        self.assertEqual(self.module._unfinished_inventory(rows), {'libx:i386': (HALF, '1')})

    def test_bad_inventory_is_refused(self):
        cases = ([[('libx', OK, '1'), ('libx', HALF, '1')], 0],
                 [[('libx', OK)], 0],
                 [[('', OK, '1')], 0],
                 [[('libx', OK, '1')], 1],
                 [[], 0],
                 [[('libx', 'install ok broken', '1')], 0],
                 [[('libx', 'install ok', '1')], 0],
                 [[('libx', OK, '')], 0])
        for lines, code in cases:
            with self.subTest(lines=lines, code=code):
                with self.assertRaises(RuntimeError):
                    self.inventory(lines, code)

    def test_not_installed_row_needs_no_version(self):
        rows = self.inventory([('libx', OK, '1'), ('liby', 'purge ok not-installed', '')])
        self.assertEqual(rows['liby'], ('purge ok not-installed', ''))

    def test_audit_names_keep_architecture(self):
        known = {'libx:i386', CORE}
        text = ('The following packages are only half configured:\n'
                ' libx:i386 x\n pve-toolkit-core y\n')
        self.assertEqual(self.module._audit_packages(text, known), known)


class RecoveryTests(unittest.TestCase):
    """Only an interrupted Suite run is resumed, and only Suite packages."""

    def setUp(self):
        self.module = load()
        self.broken = [('core', HALF, '0.1.0-1+pve9')]

    def recoverable(self, inventory):
        """Ask _recoverable_suite_state() about a half-configured Core."""
        unfinished = self.module._unfinished_inventory(inventory)
        with patch.object(self.module, '_version_can_repair', return_value=True):
            return self.module._recoverable_suite_state(
                MANIFEST, None, self.broken, unfinished, '', inventory)

    def test_suite_only_state_is_recoverable(self):
        self.assertTrue(self.recoverable({CORE: (HALF, '0.1.0-1+pve9'), 'libx:amd64': (OK, '1')}))

    def test_unfinished_foreign_instance_blocks_recovery(self):
        self.assertFalse(self.recoverable({CORE: (HALF, '0.1.0-1+pve9'),
                                           'libx:amd64': (OK, '1'),
                                           'libx:i386': (HALF, '1')}))

    def test_recovery_configures_only_suite_packages(self):
        paths = ['/x/pve-toolkit-core_0.1.0-1+pve9_all.deb',
                 '/x/pve-toolkit-vnvme_0.1.0-1+pve9_all.deb']
        self.assertEqual(self.module._recovery_commands(paths), [
            ['dpkg', '--unpack', *paths],
            ['dpkg', '--configure', CORE, 'pve-toolkit-vnvme']])

    def test_no_legacy_version_special_case(self):
        text = INSTALLER.read_text()
        for legacy in ('2.6.4', '--configure-a', "'--configure', '-a'"):
            self.assertNotIn(legacy, text)


def make_debs(folder: Path) -> dict[str, str]:
    """Write two small fake DEB files; return {path: SHA-256}."""
    packages = {}
    for name in ('pve-toolkit-core', 'pve-toolkit-vnvme'):
        path = folder / f'{name}_0.1.0-1+pve9_all.deb'
        path.write_bytes(name.encode())
        packages[str(path)] = hashlib.sha256(name.encode()).hexdigest()
    return packages


class ReceiptTests(unittest.TestCase):
    """The receipt records a run on disk before dpkg changes anything."""

    def setUp(self):
        self.module = load()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        state = self.root / 'state'
        for name, value in (('STATE_DIR', state), ('RECEIPT', state / 'receipt.json'),
                            ('INSTALLER_LOCK', self.root / 'installer.lock')):
            patcher = patch.object(self.module, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.packages = make_debs(self.root)

    def record(self, nonce='a' * 32):
        """Stage the fake DEBs and write a receipt for them."""
        staged = self.module._stage_packages(self.packages, nonce)
        self.module._write_receipt(self.packages, nonce,
                                   {CORE: (OK, '0.0.9'), 'libx': (OK, '1')})
        return staged

    def require(self, matrix):
        """Run _require_receipt() with a fixed package state."""
        with patch.object(self.module, 'package_matrix', return_value=matrix):
            self.module._require_receipt(self.module._load_receipt(), MANIFEST, self.packages)

    def test_receipt_and_copies_are_root_only(self):
        staged = self.record()
        self.assertEqual(self.module.STATE_DIR.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.module.RECEIPT.stat().st_mode & 0o777, 0o600)
        self.assertEqual(Path(staged[0]).stat().st_mode & 0o777, 0o600)
        receipt = self.module._load_receipt()
        self.assertEqual([row['package'] for row in receipt['packages']],
                         [CORE, 'pve-toolkit-vnvme'])
        self.assertEqual(receipt['pre_state'], {CORE: [OK, '0.0.9']})

    def test_file_swapped_after_verification_is_refused(self):
        Path(next(iter(self.packages))).write_bytes(b'swapped')
        with self.assertRaisesRegex(RuntimeError, 'changed after its checksum'):
            self.module._stage_packages(self.packages, 'b' * 32)

    def test_matching_receipt_allows_recovery(self):
        self.record()
        self.require([('core', HALF, '0.1.0-1+pve9'), ('sriov', 'not installed', '-')])

    def test_recovery_refused_without_matching_receipt(self):
        with self.assertRaisesRegex(RuntimeError, 'no installer receipt'):
            self.require([('core', HALF, '0.1.0-1+pve9')])
        self.record()
        for matrix in ([('core', HALF, '0.1.0-1+pve8')],
                       [('sriov', HALF, '0.1.0-1+pve9')]):
            with self.subTest(matrix=matrix):
                with self.assertRaisesRegex(RuntimeError, 'does not match'):
                    self.require(matrix)
        self.packages[next(iter(self.packages))] = '0' * 64
        with self.assertRaisesRegex(RuntimeError, 'does not match'):
            self.require([('core', HALF, '0.1.0-1+pve9')])

    def write_raw(self, data, mode=0o600):
        """Replace the receipt with the given text or JSON value."""
        self.module.STATE_DIR.mkdir(exist_ok=True)
        text = data if isinstance(data, str) else json.dumps(data)
        self.module.RECEIPT.write_text(text)
        self.module.RECEIPT.chmod(mode)

    def test_bad_receipts_stop_recovery(self):
        self.record()
        good = json.loads(self.module.RECEIPT.read_text())
        row = good['packages'][0]
        cases = {
            'not json': '{not json',
            'unknown schema': {**good, 'schema': 'pve-toolkit/installer-receipt/2'},
            'extra key': {**good, 'note': 'x'},
            'bad nonce': {**good, 'nonce': 'xyz'},
            'no packages': {**good, 'packages': []},
            'duplicate package': {**good, 'packages': [row, row]},
            'bad digest': {**good, 'packages': [{**row, 'sha256': 'abc'}]},
            'bad architecture': {**good, 'packages': [{**row, 'architecture': 'amd64'}]},
            'foreign package': {**good, 'packages': [{**row, 'package': 'openssh-server'}]},
            'missing field': {**good, 'packages': [{k: v for k, v in row.items()
                                                    if k != 'version'}]},
            'numeric version': {**good, 'packages': [{**row, 'version': 1}]},
            'bool timestamp': {**good, 'created_at': True},
            'infinite timestamp': json.dumps(good).replace(
                str(good['created_at']), 'Infinity'),
            'bad pre-state': {**good, 'pre_state': {CORE: ['broken', '1']}},
            'foreign pre-state': {**good, 'pre_state': {'openssh-server': [OK, '1']}},
            'duplicate key': json.dumps(good)[:-1] + ', "nonce": "' + 'e' * 32 + '"}',
            'huge timestamp': {**good, 'created_at': 10 ** 400},
            'negative timestamp': {**good, 'created_at': -1},
            'deep nesting': '[' * 20000 + ']' * 20000,
        }
        for name, data in cases.items():
            with self.subTest(name=name):
                self.write_raw(data)
                with self.assertRaisesRegex(RuntimeError, 'malformed|cannot read'):
                    self.module._load_receipt()

    def test_receipt_others_can_change_is_refused(self):
        self.record()
        self.module.RECEIPT.chmod(0o644)
        with self.assertRaisesRegex(RuntimeError, 'not a private regular file'):
            self.module._load_receipt()
        target = self.module.STATE_DIR / 'other.json'
        self.module.RECEIPT.rename(target)
        self.module.RECEIPT.symlink_to(target)
        with self.assertRaisesRegex(RuntimeError, 'not a private regular file'):
            self.module._load_receipt()

    def test_unsafe_state_folder_is_refused_before_any_change(self):
        outside = self.root / 'outside'
        outside.mkdir(mode=0o700)
        cases = {'link': lambda d: d.symlink_to(outside),
                 'file': lambda d: d.write_text('x'),
                 'open to others': lambda d: (d.mkdir(), d.chmod(0o755))}
        if os.geteuid() == 0:
            cases['other owner'] = lambda d: (d.mkdir(mode=0o700), os.chown(d, 1, 1))
        for name, make in cases.items():
            with self.subTest(name=name):
                state = self.module.STATE_DIR
                make(state)
                with self.assertRaisesRegex(RuntimeError, 'not a private folder'):
                    self.run_transaction(False)
                self.assertEqual(self.calls, [])
                self.assertEqual(list(outside.iterdir()), [])
                if state.is_symlink() or state.is_file():
                    state.unlink()
                else:
                    state.rmdir()

    def test_left_over_temp_link_is_not_followed(self):
        target = self.root / 'target.txt'
        target.write_text('keep')
        self.record()
        temporary = self.module.RECEIPT.with_suffix('.tmp')
        temporary.symlink_to(target)
        self.record('e' * 32)
        self.assertEqual(target.read_text(), 'keep')
        self.assertFalse(temporary.exists() or temporary.is_symlink())
        self.assertEqual(self.module._load_receipt()['nonce'], 'e' * 32)

    def test_receipt_with_second_link_is_refused(self):
        self.record()
        os.link(self.module.RECEIPT, self.module.STATE_DIR / 'second-link')
        with self.assertRaisesRegex(RuntimeError, 'not a private regular file'):
            self.module._load_receipt()

    def test_state_folder_is_synced_in_its_parent_on_retry(self):
        """A first run that failed to sync the parent is fixed by the next run."""
        with patch.object(self.module, '_fsync', side_effect=OSError('sync failed')):
            with self.assertRaises(OSError):
                self.module._stage_packages(self.packages, 'd' * 32)
        self.assertTrue(self.module.STATE_DIR.is_dir())
        synced = []
        with patch.object(self.module, '_fsync', side_effect=synced.append):
            self.module._stage_packages(self.packages, 'f' * 32)
        self.assertEqual(synced[0], self.module.STATE_DIR.parent)

    def test_sync_error_after_rename_stops_before_dpkg(self):
        real = self.module._fsync

        def fail_on_folder(path):
            if path == self.module.STATE_DIR and self.module.RECEIPT.exists():
                raise OSError('sync failed')
            real(path)
        with patch.object(self.module, '_fsync', side_effect=fail_on_folder):
            with self.assertRaisesRegex(OSError, 'sync failed'):
                self.run_transaction(False)
        self.assertEqual(self.calls, [])

    def test_power_loss_before_new_receipt_keeps_old_run(self):
        """If the new receipt never reaches disk, the old receipt and copies stay."""
        old = self.record()
        before = self.module.RECEIPT.read_bytes()
        with patch.object(self.module.os, 'replace', side_effect=OSError('power loss')):
            self.module._stage_packages(self.packages, 'c' * 32)
            with self.assertRaises(OSError):
                self.module._write_receipt(self.packages, 'c' * 32, {})
        self.assertEqual(self.module.RECEIPT.read_bytes(), before)
        self.assertTrue(Path(old[0]).is_file())

    def run_transaction(self, recovery, apt_error=None, metadata=None):
        """Run _run_transaction() with every host step replaced."""
        calls = []
        module = self.module

        def apt(*args):
            calls.append(('apt', module.RECEIPT.exists()))
            if apt_error:
                raise apt_error
        with patch.object(module, 'verified_packages', return_value=self.packages), \
                patch.object(module, 'verify_deb_metadata', side_effect=metadata), \
                patch.object(module, '_host_storage_preflight'), \
                patch.object(module, 'check_dpkg_state', return_value=recovery), \
                patch.object(module, '_dpkg_inventory', return_value={}), \
                patch.object(module, '_recover_interrupted_suite',
                             side_effect=lambda p: calls.append('recover')), \
                patch.object(module, '_apt_install', side_effect=apt):
            try:
                module._run_transaction(self.root, MANIFEST, ['virtual-nvme'], None)
            finally:
                self.calls = calls
        return calls

    def test_receipt_written_before_apt_and_removed_after(self):
        old = self.record()
        self.assertEqual(self.run_transaction(False), [('apt', True)])
        self.assertFalse(self.module.RECEIPT.exists())
        self.assertFalse(list(self.module.STATE_DIR.glob('staged-*')))
        self.assertFalse(Path(old[0]).exists())

    def test_failed_apt_keeps_receipt_and_copies(self):
        error = subprocess.CalledProcessError(100, 'apt-get')
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_transaction(False, error)
        self.assertTrue(self.module.RECEIPT.exists())
        self.assertEqual(len(list(self.module.STATE_DIR.glob('staged-*'))), 1)

    def test_staged_copy_metadata_is_checked_before_dpkg(self):
        def check(paths):
            if str(self.module.STATE_DIR) in paths[0]:
                raise ValueError('DEB control identity differs')
        with self.assertRaisesRegex(ValueError, 'control identity'):
            self.run_transaction(False, metadata=check)
        self.assertEqual(self.calls, [])

    def test_swapped_file_never_reaches_dpkg(self):
        self.record()
        Path(next(iter(self.packages))).write_bytes(b'swapped')
        with patch.object(self.module, 'package_matrix',
                          return_value=[('core', HALF, '0.1.0-1+pve9')]):
            with self.assertRaisesRegex(RuntimeError, 'changed after its checksum'):
                self.run_transaction(True)
        self.assertEqual(self.calls, [])

    def test_recovery_without_receipt_changes_nothing(self):
        with patch.object(self.module, 'package_matrix',
                          return_value=[('core', HALF, '0.1.0-1+pve9')]):
            with self.assertRaisesRegex(RuntimeError, 'no installer receipt'):
                self.run_transaction(True)
        self.assertEqual(self.calls, [])
        self.assertEqual(list(self.module.STATE_DIR.iterdir()), [])

    def test_second_installer_is_refused(self):
        with self.module._installer_lock():
            with self.assertRaisesRegex(RuntimeError, 'another PVE Toolkit installer'):
                with self.module._installer_lock():
                    pass


class ReinstallTests(unittest.TestCase):
    """APT keeps a package of an unchanged version unless told otherwise."""

    def setUp(self):
        self.module = load()
        self.version = self.module._candidate_package_versions(
            MANIFEST, [])['core'][1]

    def options(self, reinstall):
        return self.module.build_parser(MANIFEST).parse_args(
            ['--all', '--yes'] + (['--reinstall'] if reinstall else []))

    def test_reinstall_is_passed_to_apt_only_on_request(self):
        plain = self.module._apt_command(self.options(False), ['./a.deb'])
        forced = self.module._apt_command(self.options(True), ['./a.deb'])
        self.assertNotIn('--reinstall', plain)
        self.assertEqual(forced[-2:], ['--reinstall', './a.deb'])
        self.assertEqual(plain[-2:], ['-y', './a.deb'])

    def note(self, installed, reinstall):
        """Return what the installer prints for one installed version."""
        with patch.object(self.module, 'installed_package_version',
                          return_value=installed), \
                patch('builtins.print') as shown:
            self.module._note_same_version(MANIFEST, [],
                                           self.options(reinstall))
        return ' '.join(str(call.args[0]) for call in shown.call_args_list)

    def test_same_version_is_announced_with_the_remedy(self):
        text = self.note(self.version, reinstall=False)
        self.assertIn(CORE, text)
        self.assertIn('--reinstall', text)

    def test_no_note_for_other_version_absence_or_reinstall(self):
        self.assertEqual(self.note('0.0.1-1', reinstall=False), '')
        self.assertEqual(self.note(None, reinstall=False), '')
        self.assertEqual(self.note(self.version, reinstall=True), '')


if __name__ == '__main__':
    unittest.main()
