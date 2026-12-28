"""Test coverage and conservative collision handling for host observations."""
import json
from pathlib import Path
import unittest

from tools.upstream_path_audit import compare, candidate_paths

ROOT = Path(__file__).resolve().parents[1]


class UpstreamAuditTests(unittest.TestCase):
    """Use recorded or synthetic host observations, never a real host."""

    def setUp(self):
        self.data = json.loads((ROOT / 'docs/UPSTREAM_PATH_OBSERVATION.json').read_text())

    def test_observed_host(self):
        report = compare(ROOT, self.data)
        self.assertEqual(report['candidate_files'], 407)
        self.assertTrue(report['observed_clear'])
        self.assertFalse(report['installation_qualified'])

    def test_namespace_coverage(self):
        files, roots, parents = candidate_paths(ROOT)
        self.assertIn('/usr/share/perl5/PVE/API2/VirtualNVMe.pm', files)
        self.assertIn('/usr/share/perl5/PVE/PVEToolkit/StorageComparison.pm', files)
        self.assertIn('/usr/share/perl5/PVE/PVEToolkit/StorageMultipath.pm', files)
        self.assertIn('/usr/share/pve-toolkit/ui/core/88-san-paths.js', files)
        self.assertIn('/usr/share/pve-toolkit/ui/core/89-vm-destination.js', files)
        self.assertIn('/usr/share/pve-toolkit/ui/core/89-vm-create.js', files)
        self.assertIn('/usr/share/pve-toolkit/ui/core/89-vm-create-read.js', files)
        self.assertIn('/usr/share/pve-toolkit/ui/core/89-vm-planner.js', files)
        self.assertIn('/usr/share/pve-toolkit/ui/core/89-vm-numa.js', files)
        self.assertIn('/usr/share/perl5/PVE/PVEToolkit/NumaMemory.pm', files)
        self.assertIn('/usr/share/pve-toolkit/ui/core/88-guest-services.js', files)
        self.assertIn('/usr/share/pve-toolkit/ui/core/88-guest-storage.js', files)
        self.assertIn('/usr/share/pve-toolkit/ui/core/89-vm-plan.js', files)
        self.assertIn('/usr/share/pve-toolkit/ui/core/89-vm-devices.js', files)
        self.assertIn('/usr/share/pve-toolkit/ui/core/89-vm-manager.js', files)
        self.assertEqual(len(roots) + len(parents), 101)

    def test_alias_collision(self):
        self.data['matching_dpkg_paths'].append(['example.list', '/bin/pve-toolkit-vnvme'])
        self.assertFalse(compare(ROOT, self.data)['observed_clear'])

    def test_existing_unowned_root(self):
        self.data['matching_filesystem_roots'].append('/usr/share/pve-toolkit')
        self.assertFalse(compare(ROOT, self.data)['observed_clear'])

    def test_unsafe_parent(self):
        self.data['parents']['/usr/share/pve-manager'] = 'symlink'
        self.assertFalse(compare(ROOT, self.data)['observed_clear'])

    def test_missing_parent(self):
        self.data['parents'].pop('/usr/share/pve-manager')
        with self.assertRaises(ValueError):
            compare(ROOT, self.data)

    def test_diversion_review(self):
        self.data['matching_diversions'] = ['synthetic diversion']
        self.assertFalse(compare(ROOT, self.data)['observed_clear'])
