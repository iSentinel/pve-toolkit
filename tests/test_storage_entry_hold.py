"""Verify retired storage payload and read-only replacements offline."""
import ast
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
STORAGE = ROOT / 'source/pve9/pve-toolkit-storage'
CORE = ROOT / 'source/pve9/pve-toolkit-core/usr/share/pve-toolkit'
TOOLS = {'rdma_inventory.py': 'pve-toolkit-rdma-inventory',
         'storage_node_observation.py': 'pve-toolkit-storage-observe'}


class StorageEntryHoldTests(unittest.TestCase):
    """Check actual package payload rather than disabled legacy wrappers."""

    def test_retired_commands_and_helpers_absent(self):
        for name in ('nvmf', 'iscsi', 'cluster', 'support'):
            self.assertFalse((STORAGE / f'usr/sbin/pve-toolkit-{name}ctl').exists())
        self.assertFalse((STORAGE / 'usr/share/pve-toolkit-storage').exists())
        self.assertFalse(list(STORAGE.rglob('PVEToolkitNvmfScan.pm')))

    def test_diagnostic_payload_matches_tested_source(self):
        for source, name in TOOLS.items():
            path = STORAGE / 'usr/sbin' / name
            self.assertEqual(path.read_bytes(), (ROOT / 'tools' / source).read_bytes())
            self.assertTrue(path.stat().st_mode & 0o111)
            # Help must leave the package tree unchanged for archive checks.
            library = STORAGE / "usr/lib/python3/dist-packages"
            result = subprocess.run(
                [sys.executable, '-B', '-S', str(path), '--help'],
                capture_output=True, timeout=5,
                env={**os.environ, "PYTHONPATH": str(library)},
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_no_autoconnect_unit_or_logrotate(self):
        self.assertFalse(list(STORAGE.rglob('*.service')))
        self.assertFalse((STORAGE / 'etc/logrotate.d/pve-toolkit-storage').exists())

    def test_core_module_assets_match_package(self):
        tree = ast.parse((CORE / 'module_inventory.py').read_text())
        assets = next(ast.literal_eval(node.value) for node in tree.body
                      if isinstance(node, ast.Assign) and any(
                          isinstance(t, ast.Name) and t.id == 'MODULE_ASSETS'
                          for t in node.targets))
        for path in assets['initiator']:
            self.assertTrue((STORAGE / path.lstrip('/')).is_file(), path)

    def test_support_no_retired_commands_or_state(self):
        text = (CORE / 'suite_support.py').read_text()
        for name in ('nvmfctl', 'iscsictl', 'clusterctl', 'supportctl',
                     'pve-toolkit-storage.service', '/etc/pve-toolkit/nvmf/',
                     '/etc/pve-toolkit/iscsi/', '/etc/pve/pve-toolkit/initiator/'):
            self.assertNotIn(name, text)
        self.assertIn('/usr/sbin/pve-toolkit-rdma-inventory', text)

    def test_storage_lifecycle_has_no_dormant_mutations(self):
        for path in (STORAGE / 'DEBIAN').iterdir():
            if path.name in ('preinst', 'postinst', 'prerm', 'postrm'):
                lines = path.read_text().splitlines()
                self.assertEqual(lines[-1], 'exit 2')
                self.assertEqual(len(lines), 5 if path.name == 'postrm' else 4)
