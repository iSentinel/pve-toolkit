"""Cross-check private package metadata without invoking package lifecycle scripts."""
import json
import unittest
from pathlib import Path

from tools.package_contract import OPTIONAL, STANDARD, TARGET_VERSION, parse_control

ROOT = Path(__file__).resolve().parents[1]
CONTROLS = sorted(ROOT.glob('source/pve9/*/DEBIAN/control')) + sorted(
    ROOT.glob('addons/*/*/DEBIAN/control'))


class PackageMetadataTests(unittest.TestCase):
    """Keep directory, dependency, manifest and runtime contracts aligned."""

    def test_control_names_and_versions(self):
        names = set()
        for path in CONTROLS:
            fields = parse_control(path)
            self.assertEqual(fields['Package'], path.parent.parent.name)
            self.assertEqual(fields['Version'], TARGET_VERSION)
            names.add(fields['Package'])
        self.assertEqual(names, STANDARD | OPTIONAL)
        self.assertEqual(len(CONTROLS), 7)

    def test_platform_and_core_dependency(self):
        for path in CONTROLS:
            fields = parse_control(path)
            depends = fields['Depends']
            self.assertIn('pve-manager (>= 9.3)', depends)
            self.assertIn('pve-manager (<< 10.0)', depends)
            if fields['Package'] != 'pve-toolkit-core':
                self.assertIn(f'pve-toolkit-core (>= {TARGET_VERSION})', depends)
            if fields['Package'] in STANDARD:
                for key in ('Depends', 'Recommends', 'Suggests', 'Pre-Depends'):
                    for addon in OPTIONAL:
                        self.assertNotIn(addon, fields.get(key, ''))

    def test_runtime_dependency_metadata(self):
        for path in CONTROLS:
            fields = parse_control(path)
            matches = list(path.parent.parent.rglob('runtime/' + fields['Package'] + '.json'))
            self.assertEqual(len(matches), 1)
            data = json.loads(matches[0].read_text())
            self.assertEqual(data['depends'], fields['Depends'])

    def test_manifest_package_identity(self):
        paths = [ROOT / 'installer/standard/manifest.json']
        paths += list(ROOT.glob('addons/qa/*/usr/share/*/qualification/manifests/pve9.json'))
        self.assertEqual(len(paths), 2)
        for path in paths:
            manifest = json.loads(path.read_text())
            self.assertEqual(manifest['platform']['pve_min'], '9.3')
            self.assertEqual(manifest['core_package'], f'pve-toolkit-core_{TARGET_VERSION}_all.deb')
            self.assertEqual(manifest['suite_version'], '0.1.0')
            self.assertEqual(manifest['core_version'], '0.1.0')
            self.assertEqual(manifest['qa_support_version'], '0.1.0')
            modules = manifest['modules'].values()
            self.assertEqual({m['package'] for m in modules}, STANDARD - {'pve-toolkit-core'})
            for module in modules:
                self.assertEqual(module['file'], f"{module['package']}_{TARGET_VERSION}_all.deb")
            if 'qa_package' in manifest:
                self.assertEqual(manifest['qa_package'], f'pve-toolkit-addon-qa_{TARGET_VERSION}_all.deb')
