"""Offline checks for the private distribution separation checkpoint."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STANDARD = ROOT / 'source/pve9'
MANIFEST = ROOT / 'installer/standard/manifest.json'


class DistributionBoundaryTests(unittest.TestCase):
    """Verify physical separation and selection contracts."""

    def test_one_platform_tree(self):
        self.assertEqual({p.name for p in (ROOT / 'source').iterdir()}, {'pve9'})

    def test_five_standard_packages(self):
        self.assertEqual(len(list(STANDARD.iterdir())), 5)
        for package in STANDARD.iterdir():
            self.assertTrue((package / 'DEBIAN/control').is_file())
            self.assertIn(package.name, {'pve-toolkit-core', 'pve-toolkit-storage',
                'pve-toolkit-sriov', 'pve-toolkit-timesync', 'pve-toolkit-vnvme'})

    def test_only_qa_and_ups_addon_trees(self):
        self.assertEqual({p.name for p in (ROOT / 'addons').iterdir()},
                         {'qa', 'ups'})
        for addon in (ROOT / 'addons').iterdir():
            self.assertEqual(len(list(addon.glob('*/DEBIAN/control'))), 1)

    def test_no_vendor_addon_installer(self):
        self.assertEqual({p.name for p in (ROOT / 'installer').iterdir()},
                         {'standard', 'qa'})

    def test_profiles_reference_only_standard_modules(self):
        data = json.loads(MANIFEST.read_text())
        modules = set(data['modules'])
        self.assertEqual(modules, {'initiator', 'sriov', 'timesync', 'virtual-nvme'})
        self.assertEqual(set(data['profiles']['full']), modules)
        for profile in data['profiles'].values():
            self.assertLessEqual(set(profile), modules)
        self.assertEqual(set(data['platform']), {'debian_major', 'flavor',
            'pve_min', 'pve_max_exclusive', 'qemu_majors'})

    def test_manifest_packages_exist(self):
        data = json.loads(MANIFEST.read_text())
        expected = {module['package'] for module in data['modules'].values()}
        expected.add(data['core_package'].split('_', 1)[0])
        self.assertEqual(expected, {p.name for p in STANDARD.iterdir()})

    def test_standard_package_dependencies_exclude_addons(self):
        for control in STANDARD.glob('*/DEBIAN/control'):
            for line in control.read_text().splitlines():
                if line.startswith(('Depends:', 'Recommends:', 'Pre-Depends:')):
                    self.assertNotIn('pve-toolkit-addon-qa', line.lower())
                    self.assertNotIn('pve-toolkit-ups', line.lower())

    def test_qa_no_vendor_addon_recommendation(self):
        control = next((ROOT / 'addons/qa').glob('*/DEBIAN/control'))
        recommendations = next(line for line in control.read_text().splitlines()
                               if line.startswith('Recommends:'))
        self.assertEqual(set(recommendations.split(':', 1)[1].strip().split(', ')),
                         {'pve-toolkit-storage', 'pve-toolkit-sriov',
                          'pve-toolkit-timesync', 'pve-toolkit-vnvme'})

    def test_qa_installer_no_legacy_platform_case(self):
        text = (ROOT / 'installer/qa/install.sh').read_text()
        for command in ('apt-get', 'dpkg', 'pveversion', 'PUBLICATION_HOLD'):
            self.assertNotIn(command, text)
        self.assertIn('pending qualification', text)

    def test_published_version(self):
        """The version has release notes, which name the limits of its use."""
        version = (ROOT / 'VERSION').read_text().strip()
        self.assertEqual(version, '0.1.0')
        notes = (ROOT / f'docs/releases/{version}.md').read_text()
        self.assertIn('not qualified for production use', notes)


if __name__ == '__main__':
    unittest.main()
