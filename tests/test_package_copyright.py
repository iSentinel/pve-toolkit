"""Check the licence text and the copyright file of every package."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
LICENSE_ID = 'AGPL-3.0-or-later'
# The one packaged copy of the licence text; every package depends on Core.
CORE_LICENSE = 'usr/share/doc/pve-toolkit-core/AGPL-3'


def package_roots() -> list[Path]:
    """Return the source folder of every standard and optional package."""
    return [*sorted((ROOT / 'source/pve9').iterdir()),
            *sorted((ROOT / 'addons').glob('*/*'))]


class PackageCopyrightTests(unittest.TestCase):
    """Every package states the same licence and points to its full text."""

    def test_seven_packages_are_checked(self):
        self.assertEqual(len(package_roots()), 7)

    def test_every_package_has_a_copyright_file(self):
        for package in package_roots():
            with self.subTest(package=package.name):
                path = package / 'usr/share/doc' / package.name / 'copyright'
                text = path.read_text(encoding='utf-8')
                self.assertIn(f'\nLicense: {LICENSE_ID}\n', text)
                self.assertIn('\nCopyright: ', text)
                self.assertIn('/' + CORE_LICENSE, text)

    def test_every_package_depends_on_core(self):
        """The licence text is installed by Core, so Core must be there."""
        for package in package_roots():
            if package.name == 'pve-toolkit-core':
                continue
            with self.subTest(package=package.name):
                control = (package / 'DEBIAN/control').read_text(encoding='utf-8')
                depends = [line for line in control.splitlines()
                           if line.startswith('Depends:')]
                self.assertEqual(len(depends), 1)
                self.assertIn('pve-toolkit-core', depends[0])

    def test_packaged_licence_matches_the_repository_copy(self):
        packaged = ROOT / 'source/pve9/pve-toolkit-core' / CORE_LICENSE
        text = (ROOT / 'LICENSE').read_bytes()
        self.assertEqual(packaged.read_bytes(), text)
        self.assertTrue(text.lstrip().startswith(
            b'GNU AFFERO GENERAL PUBLIC LICENSE'))
        self.assertEqual(len(text.splitlines()), 661)


if __name__ == '__main__':
    unittest.main()
