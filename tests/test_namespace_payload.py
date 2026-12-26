"""Check installed payload path and service references in the private tree."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = sorted((ROOT / 'source/pve9').iterdir())
PACKAGES += sorted((ROOT / 'addons').glob('*/*'))
PAYLOAD = {p.relative_to(package).as_posix() for package in PACKAGES
           for p in package.rglob('*') if p.is_file() and 'DEBIAN' not in p.parts}


class NamespacePayloadTests(unittest.TestCase):
    """Validate renamed file and route-loader identities."""

    def test_expected_core_and_storage_payload(self):
        for path in ('usr/sbin/pve-toolkit-doctor', 'usr/sbin/pve-toolkit-pve-refresh',
                     'usr/sbin/pve-toolkit-rdma-inventory', 'usr/sbin/pve-toolkit-storage-observe',
                     'usr/share/pve-toolkit/integration.py',
                     'usr/share/pve-manager/js/pve-toolkit.js',
                     'usr/share/pve-manager/css/pve-toolkit.css',
                     'usr/share/perl5/PVE/API2/PVEToolkit.pm',
                     'usr/share/perl5/PVE/PVEToolkit/Bridge.pm',
                     'usr/lib/python3/dist-packages/pve_toolkit_bridge.py'):
            self.assertIn(path, PAYLOAD)

    def test_conffile_paths_exist(self):
        for package in PACKAGES:
            conf = package / 'DEBIAN/conffiles'
            if conf.exists():
                for path in conf.read_text().splitlines():
                    if path.strip():
                        self.assertIn(path.strip().lstrip('/'), PAYLOAD)

    def test_service_exec_paths_exist(self):
        for package in PACKAGES:
            for unit in package.rglob('*.service'):
                for command in re.findall(r'^Exec\w+=-?(/\S+)', unit.read_text(), re.M):
                    if command in ('/sbin/modprobe', '/usr/bin/systemctl'):
                        continue  # external Linux dependency
                    self.assertIn(command.lstrip('/'), PAYLOAD)

    def test_perl_module_paths(self):
        """Every Perl module file name matches its package name."""
        for package in PACKAGES:
            base = package / 'usr/share/perl5'
            for module in base.rglob('*.pm'):
                match = re.search(r'^package ([\w:]+);', module.read_text(), re.M)
                self.assertIsNotNone(match, str(module))
                self.assertEqual(match[1].replace('::', '/') + '.pm',
                                 module.relative_to(base).as_posix())

    def test_no_standard_runtime_legacy_platform_literal(self):
        for package in PACKAGES:
            if package.name == "pve-toolkit-addon-qa":
                continue  # The isolated QA archive retains disabled fixtures.
            for p in package.rglob('*'):
                if p.is_file() and p.suffix in ('.py', '.js', '.pm', '.sh', '.json'):
                    self.assertNotIn('pve8', p.read_text().lower(), str(p))

    def test_module_namespace_payload(self):
        for path in ('usr/lib/python3/dist-packages/pve_toolkit_sriov/__init__.py',
                     'usr/lib/python3/dist-packages/pve_toolkit_timesync/__init__.py',
                     'usr/lib/pve-toolkit-vnvme/engine/pve_toolkit_vnvme/__init__.py',
                     'usr/bin/pve-toolkit-sriovctl', 'usr/bin/pve-toolkit-sriovd',
                     'usr/lib/systemd/system/pve-toolkit-sriovd.service'):
            self.assertIn(path, PAYLOAD)

    def test_namespace_versions(self):
        import ast
        for name in ('pve_toolkit_sriov', 'pve_toolkit_timesync', 'pve_toolkit_vnvme'):
            paths = list((ROOT / 'source').rglob(name + '/__init__.py'))
            self.assertEqual(len(paths), 1)
            module = ast.parse(paths[0].read_text())
            versions = [node.value.value for node in module.body
                        if isinstance(node, ast.Assign)
                        and any(isinstance(target, ast.Name) and target.id == '__version__'
                                for target in node.targets)
                        and isinstance(node.value, ast.Constant)]
            self.assertEqual(versions, ['0.1.0'])

    def test_virtual_nvme_identity_prefix_preserved(self):
        path = next((ROOT / 'source').rglob('pve_toolkit_vnvme/devices.py'))
        self.assertIn('f"pve-virtual-nvme:{vmid}:{index}:{volid}"', path.read_text())
