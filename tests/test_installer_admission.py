"""Exercise the installer entry points without a host or package files."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class InstallerAdmissionTests(unittest.TestCase):
    """Check detached entry points with tripwire host commands."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.tripwire = self.root / 'host-called'
        for command in ('apt-get', 'dpkg', 'dpkg-query', 'pveversion', 'pvesh',
                        'systemctl', 'ssh', 'rm', 'hostname', 'date'):
            path = self.bin / command
            path.write_text('#!/bin/sh\nprintf x >> "$TRIPWIRE"\nexit 99\n')
            path.chmod(0o755)
        self.env = {**os.environ, 'PATH': str(self.bin) + ':' + os.environ['PATH'],
                    'TRIPWIRE': str(self.tripwire)}

    def run_detached(self, relative, args):
        """Run an isolated copy without the project marker."""
        source = ROOT / relative
        path = self.root / source.name
        shutil.copy2(source, path)
        if source.name == 'install.py':
            shutil.copy2(source.with_name('manifest.json'), self.root)
        interpreter = sys.executable if path.suffix == '.py' else '/bin/sh'
        result = subprocess.run([interpreter, str(path), *args], cwd=self.root,
                                env=self.env, capture_output=True, text=True,
                                timeout=5)
        self.assertFalse(self.tripwire.exists())
        return result

    def test_detached_standard_removal_refused(self):
        for args in (['--remove'], ['--execute'], ['--all', '--remove', '--yes']):
            with self.subTest(args=args):
                result = self.run_detached('installer/standard/install.py', args)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn('apt-get purge', result.stderr)

    def test_detached_standard_needs_selection(self):
        result = self.run_detached('installer/standard/install.py', [])
        self.assertEqual(result.returncode, 2)
        self.assertIn('non-interactive', result.stderr)

    def test_detached_dry_run_needs_packages(self):
        """Without the packages and checksums nothing reaches APT."""
        result = self.run_detached('installer/standard/install.py', ['--all', '--dry-run'])
        self.assertEqual(result.returncode, 1)
        self.assertIn('Installation failed', result.stderr)

    def test_detached_standard_discovery(self):
        for args in (['--help'], ['--list']):
            result = self.run_detached('installer/standard/install.py', args)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_legacy_cleanup_options_rejected(self):
        for flag in ('--remove-cluster-state', '--purge-local-state',
                     '--restore-sriov', '--no-apt-update'):
            result = self.run_detached('installer/standard/install.py', [flag])
            self.assertEqual(result.returncode, 2)
            self.assertNotIn(flag, self.run_detached(
                'installer/standard/install.py', ['--help']).stdout)

    def test_detached_qa_refuses(self):
        for args in ([], ['--yes'], ['--remove'], ['--dry-run'], ['--help', '--yes']):
            result = self.run_detached('installer/qa/install.sh', args)
            self.assertEqual(result.returncode, 2)

    def test_detached_removal_refuses(self):
        for args in ([], ['--execute'], ['--remove-cluster-state'], ['--help', '--execute']):
            result = self.run_detached('installer/standard/remove-pve-toolkit-suite.sh', args)
            self.assertEqual(result.returncode, 2)

    def test_shell_help_only(self):
        for path in ('installer/qa/install.sh',
                     'installer/standard/remove-pve-toolkit-suite.sh'):
            self.assertEqual(self.run_detached(path, ['--help']).returncode, 0)

    def test_retired_cluster_cleanup_helper_absent(self):
        self.assertFalse((ROOT / 'installer/standard/verify-cluster-removal.py').exists())
