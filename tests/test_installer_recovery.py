"""Check the installer's dpkg inventory and interrupted-install recovery.

Every dpkg call is replaced by fixed text; nothing on the host is read.
"""
import importlib.util
import json
from pathlib import Path
import subprocess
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


if __name__ == '__main__':
    unittest.main()
