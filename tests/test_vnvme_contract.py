"""Validate the Virtual NVMe command migration without running host actions."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'source/pve9/pve-toolkit-vnvme'


class VirtualNvmeContractTests(unittest.TestCase):
    """Check executable identity, references and stable device contracts."""

    def test_command_paths(self):
        for directory, name in [('bin', 'pve-toolkit-vnvme'),
                                ('bin', 'pve-toolkit-vnvme-qualify'),
                                ('sbin', 'pve-toolkit-vnvme-activate')]:
            path = PACKAGE / 'usr' / directory / name
            self.assertTrue(path.is_file(), str(path))
            self.assertTrue(path.stat().st_mode & 0o111, str(path))

    def test_service_and_dropin(self):
        units = PACKAGE / 'usr/lib/systemd/system'
        unit = 'pve-toolkit-vnvme-activate.service'
        self.assertIn('ExecStart=/usr/sbin/pve-toolkit-vnvme-activate --all',
                      (units / unit).read_text())
        dropin = units / 'pve-guests.service.d/pve-toolkit-vnvme-activate.conf'
        for directive in ('Wants', 'After'):
            self.assertIn(f'{directive}={unit}', dropin.read_text())

    def test_no_stale_command_references(self):
        pattern = re.compile(r'(?<![\w-])pve-virtual-nvme(?:-activate|-qualify)?(?![\w:-])')
        for scope in ('source', 'addons', 'installer'):
            for path in (ROOT / scope).rglob('*'):
                if not path.is_file() or 'changelog' in path.name:
                    continue
                try:
                    text = path.read_text()
                except UnicodeError:
                    continue
                self.assertIsNone(pattern.search(text), str(path))

    def test_lock_identity_and_retired_bundle_boundary(self):
        client = next(PACKAGE.rglob('pve_toolkit_vnvme/client.py'))
        bundle = next(PACKAGE.rglob('VirtualNVMe/Bundle.pm'))
        self.assertIn('pve-virtual-nvme-{vmid}.lock', client.read_text())
        self.assertNotIn('run_command', bundle.read_text())
        self.assertNotIn('remove_tree', bundle.read_text())
        self.assertIn('diagnostic archive HOLD', bundle.read_text())
