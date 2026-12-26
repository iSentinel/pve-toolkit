"""Offline regressions for the first Core and installer decoupling slice."""
import base64
import hashlib
import importlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
SHARE = ROOT / 'source/pve9/pve-toolkit-core/usr/share'
CORE = SHARE / 'pve-toolkit'
INSTALLER = ROOT / 'installer/standard/install.py'
sys.path.insert(0, str(CORE))
MODULES = importlib.import_module('module_inventory')
RUNTIME = importlib.import_module('runtime_check')
EXPECTED = {'initiator', 'sriov', 'timesync', 'virtual-nvme'}


class CoreVendorBoundaryTests(unittest.TestCase):
    """Exercise positive and negative readiness without querying the host."""

    @patch.object(MODULES, 'package_inventory')
    def test_optional_ups_assets(self, inventory) -> None:
        """The optional view requires configured package status and files."""
        states = {'pve-toolkit-ups': {'status': 'install ok installed',
                                      'version': '0.1.0-1+pve9'}}
        inventory.return_value = {'query_ok': True, 'states': states}
        base = ROOT / 'addons/ups/pve-toolkit-ups'
        for asset in MODULES.MODULE_ASSETS['ups']:
            self.assertTrue((base / asset.lstrip('/')).is_file())
        script = base / 'usr/share/pve-manager/js/pve-toolkit-ups.js'
        digest = hashlib.sha256(script.read_bytes()).digest()
        expected = 'sha256-' + base64.b64encode(digest).decode('ascii')
        with patch.object(MODULES, 'Path', side_effect=lambda name:
                          base / name.lstrip('/')):
            rows = MODULES.inventory()['modules']
            ups = next(row for row in rows if row['id'] == 'ups')
            self.assertTrue(ups['ready'])
            self.assertEqual(ups['ui_integrity'], expected)

    def test_ups_unreadable_script(self) -> None:
        """An unreadable UI must fail only the optional module."""
        package = 'pve-toolkit-ups'
        state = {'status': 'install ok installed', 'version': '0.1.0-1+pve9'}
        snapshot = {'query_ok': True, 'states': {package: state}}
        with (patch.object(Path, 'is_file', return_value=True),
              patch.object(MODULES, '_ups_integrity', side_effect=OSError)):
            row = MODULES._module_row('ups', 'Power Management',
                                      package, snapshot)
        self.assertFalse(row['ready'])
        self.assertEqual(row['state'], 'error')
        self.assertNotIn('ui_integrity', row)

    def test_ups_asset_limits(self) -> None:
        """Reject empty, oversized and redirected scripts."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'ui.js'
            for data in (b'', b'x' * (256 * 1024 + 1)):
                path.write_bytes(data)
                with self.assertRaises(ValueError):
                    MODULES._ups_integrity(path)
            link = path.with_suffix('.link')
            link.symlink_to(path)
            path.write_bytes(b'valid')
            with self.assertRaises(ValueError):
                MODULES._ups_integrity(link)

    def test_ups_asset_transition(self) -> None:
        """Record a UI rebuild once, even if the version did not change."""
        support = Mock()
        row = dict(id='ups', title='Power Management', state='ready',
                   ready=True, version='1', readiness_reason='',
                   ui_integrity='first')
        data = dict(node='lab', modules=[row], core_package_version='1')
        with (tempfile.TemporaryDirectory() as folder,
              patch.object(MODULES, 'STATE', Path(folder) / 'inventory.json'),
              patch.dict(sys.modules, {'suite_support': support})):
            MODULES.record_inventory(data)
            MODULES.record_inventory(data)
            self.assertEqual(support.log_event.call_count, 1)
            row['ui_integrity'] = 'second'
            MODULES.record_inventory(data)
            self.assertEqual(support.log_event.call_count, 2)
            change = support.log_event.call_args.kwargs
            self.assertEqual(change['previous']['ui_integrity'], 'first')
            self.assertEqual(change['current']['ui_integrity'], 'second')

    def test_incomplete_ups(self) -> None:
        """A single missing module must prevent a false ready status."""
        package = 'pve-toolkit-ups'
        state = {'status': 'install ok installed', 'version': '0.1.0-1+pve9'}
        snapshot = {'query_ok': True, 'states': {package: state}}
        base = ROOT / 'addons/ups' / package
        expected = {str(path.relative_to(base)) for path in base.rglob('*.py')}
        assets = MODULES.MODULE_ASSETS['ups']
        listed = {p[1:] for p in assets if p.endswith('.py')}
        self.assertEqual(expected, listed)
        for missing in assets:
            with self.subTest(missing=missing), patch.object(
                Path, 'is_file', autospec=True,
                side_effect=lambda path: str(path) != missing,
            ):
                row = MODULES._module_row('ups', 'Power Management',
                                          package, snapshot)
                self.assertFalse(row['ready'])
                self.assertIn(missing, row['readiness_reason'])

    @patch.object(MODULES, 'package_inventory')
    @patch.object(Path, 'is_file', return_value=True)
    def test_configured_modules(self, is_file, inventory):
        inventory.return_value = {'query_ok': True, 'states': {
            package: {'status': 'install ok installed', 'version': '1.0-1'}
            for _, _, package in MODULES.MODULES}}
        result = MODULES.inventory()
        self.assertEqual({row['id'] for row in result['modules']}, EXPECTED)
        self.assertTrue(all(row['ready'] for row in result['modules']))
        self.assertEqual(inventory.call_count, 1)
        self.assertTrue(all('backend_identity' not in row
                            for row in result['modules']))

    @patch.object(MODULES, 'package_inventory', return_value={
        'query_ok': False, 'error': 'inventory unavailable'})
    def test_unavailable_is_not_absent(self, inventory):
        result = MODULES.inventory()
        self.assertTrue(all(row['state'] == 'unknown' and not row['ready']
                            for row in result['modules']))

    @patch.object(MODULES, 'package_inventory', return_value={
        'query_ok': True, 'states': {}})
    def test_absent(self, inventory):
        self.assertTrue(all(row['state'] == 'absent'
                            for row in MODULES.inventory()['modules']))

    @patch.object(Path, 'is_file', return_value=False)
    def test_missing_runtime(self, is_file):
        snapshot = {'query_ok': True, 'states': {
            MODULES.MODULES[0][2]: {'status': 'install ok installed',
                                    'version': '1.0-1'}}}
        row = MODULES._module_row(*MODULES.MODULES[0], snapshot)
        self.assertEqual(row['state'], 'error')
        self.assertFalse(row['ready'])

    @patch.object(RUNTIME, '_dependency_errors', return_value=[])
    @patch.object(RUNTIME, 'installed', return_value=None)
    @patch.object(RUNTIME, '_command_errors', return_value=[])
    @patch.object(RUNTIME, '_language_errors', return_value=[])
    @patch.object(RUNTIME, 'run')
    def test_runtime_does_not_invoke_vendor_preflight(self, run, *mocks):
        self.assertEqual(RUNTIME.check({}), [])
        run.assert_not_called()

    def test_no_removed_module_in_active_ui(self):
        for path in (CORE / 'ui/core/00-environment.js',
                     SHARE / 'pve-manager/js/pve-toolkit.js'):
            self.assertIn('PVEToolkit', path.read_text())

    def test_api_registration(self):
        api = SHARE / 'perl5/PVE/API2/PVEToolkit.pm'
        import re
        entries = api.read_text().split('my @MODULES = (', 1)[1]
        names = re.findall(r"id => '([^']+)'", entries.split(');', 1)[0])
        self.assertEqual(set(names), EXPECTED)

    def test_support_inventory(self):
        import ast
        tree = ast.parse((CORE / 'suite_support.py').read_text())
        packages = next(ast.literal_eval(node.value) for node in tree.body
                        if isinstance(node, ast.Assign) and any(
                            isinstance(target, ast.Name)
                            and target.id == 'PACKAGES'
                            for target in node.targets))
        self.assertEqual(set(packages), EXPECTED)

    def test_standard_cli(self):
        for args in (['--help'], ['--list']):
            result = subprocess.run([sys.executable, str(INSTALLER), *args],
                                    capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(result.stdout.strip())

    def test_install_needs_packages_and_remove_uses_apt(self):
        """The source tree has no built packages, so a dry run stops early."""
        for args, code, text in ((['--all', '--dry-run'], 1, 'Installation failed'),
                                 (['--remove', '--execute'], 2, 'apt-get purge')):
            result = subprocess.run([sys.executable, str(INSTALLER), *args],
                                    capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, code, result.stderr)
            self.assertIn(text, result.stderr)

    def test_private_qa_install_blocked(self):
        result = subprocess.run(['sh', str(ROOT / 'installer/qa/install.sh'),
                                 '--yes'], capture_output=True, text=True,
                                timeout=5)
        self.assertEqual(result.returncode, 2)
        self.assertIn('Private development checkpoint', result.stderr)
