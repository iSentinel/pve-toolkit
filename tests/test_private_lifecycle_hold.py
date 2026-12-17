"""Check which packages may run their maintainer scripts.

The five standard packages are no longer held and must not carry the old
refusal. The optional QA package keeps it until QA is qualified.
"""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
STANDARD = sorted((ROOT / 'source/pve9').iterdir())
# Optional add-ons keep refusing installation: QA and the private UPS build.
ADDONS = sorted((ROOT / 'addons').glob('*/*'))
SCRIPTS = ('preinst', 'postinst', 'prerm', 'postrm')
GUARD = '# PRIVATE CHECKPOINT LIFECYCLE HOLD'


def scripts(package: Path) -> list[Path]:
    """Return the maintainer scripts that a package ships."""
    return [package / 'DEBIAN' / name for name in SCRIPTS
            if (package / 'DEBIAN' / name).exists()]


class PackageLifecycleTests(unittest.TestCase):
    """Read the scripts as text; never run them."""

    def test_five_standard_packages(self):
        self.assertEqual(len(STANDARD), 5)

    def test_standard_scripts_have_no_refusal(self):
        for package in STANDARD:
            for path in scripts(package):
                with self.subTest(path=path):
                    text = path.read_text()
                    self.assertNotIn(GUARD, text)
                    self.assertNotIn('exit 2', text.splitlines()[:4])
                    self.assertTrue(path.stat().st_mode & 0o111)

    def test_addon_scripts_keep_refusal(self):
        for package in ADDONS:
            for path in scripts(package):
                with self.subTest(path=path):
                    lines = path.read_text().splitlines()
                    self.assertEqual(lines[1], GUARD)
                    offset = 3 if path.name == 'postrm' else 2
                    self.assertEqual(lines[offset + 1], 'exit 2')

    def test_core_no_legacy_storage_loader(self):
        path = next((ROOT / 'source').rglob('API2/PVEToolkit.pm'))
        self.assertNotIn('require PVE::API2::Storage::PVEToolkitNvmfScan', path.read_text())

    def test_direct_legacy_registration_removed(self):
        self.assertFalse(list((ROOT / 'source').rglob('PVEToolkitNvmfScan.pm')))
