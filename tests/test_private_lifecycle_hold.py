"""Verify the explicit private package and storage API admission boundary."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = sorted((ROOT / 'source/pve9').iterdir())
PACKAGES += sorted((ROOT / 'addons').glob('*/*'))


class PrivateLifecycleHoldTests(unittest.TestCase):
    """Check guard ordering without executing any maintainer body."""

    def test_all_packages_have_preinst_guard(self):
        for package in PACKAGES:
            path = package / 'DEBIAN/preinst'
            self.assertTrue(path.is_file())
            self.assertTrue(path.stat().st_mode & 0o111)
            self.assertIn('PRIVATE CHECKPOINT LIFECYCLE HOLD', path.read_text().splitlines()[1])

    def test_every_lifecycle_script_starts_with_guard(self):
        for package in PACKAGES:
            for name in ('preinst', 'postinst', 'prerm', 'postrm'):
                path = package / 'DEBIAN' / name
                if not path.exists():
                    continue
                lines = path.read_text().splitlines()
                self.assertEqual(lines[1], '# PRIVATE CHECKPOINT LIFECYCLE HOLD')
                offset = 3 if name == 'postrm' else 2
                self.assertTrue(lines[offset].startswith('printf '))
                self.assertEqual(lines[offset + 1], 'exit 2')
                if name == 'postrm':
                    self.assertEqual(lines[2], '[ "${1:-}" = abort-install ] && exit 0')

    def test_core_no_legacy_storage_loader(self):
        path = next((ROOT / 'source').rglob('API2/PVEToolkit.pm'))
        self.assertNotIn('require PVE::API2::Storage::PVEToolkitNvmfScan', path.read_text())

    def test_direct_legacy_registration_removed(self):
        self.assertFalse(list((ROOT / 'source').rglob('PVEToolkitNvmfScan.pm')))
