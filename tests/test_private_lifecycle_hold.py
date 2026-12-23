"""Check which packages may run their maintainer scripts.

The five standard packages and the optional UPS package are no longer
held and must not carry the old refusal. The optional QA package keeps
it until QA is qualified.
"""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
STANDARD = sorted((ROOT / 'source/pve9').iterdir())
# UPS may be installed on lab nodes; QA still refuses installation.
UPS = ROOT / 'addons/ups/pve-toolkit-ups'
ADDONS = sorted(path for path in (ROOT / 'addons').glob('*/*') if path != UPS)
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
        for package in [*STANDARD, UPS]:
            for path in scripts(package):
                with self.subTest(path=path):
                    text = path.read_text()
                    self.assertNotIn(GUARD, text)
                    self.assertNotIn('exit 2', text.splitlines()[:4])
                    self.assertTrue(path.stat().st_mode & 0o111)

    def test_qa_scripts_keep_refusal(self):
        names = [path.name for path in ADDONS]
        self.assertEqual(names, ['pve-toolkit-addon-qa'])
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
