"""Run the Core preinst against a fake host in a temporary folder.

dpkg-query and df are replaced by small scripts; the real dpkg compares
versions. No real host file is read or changed.
"""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PREINST = ROOT / 'source/pve9/pve-toolkit-core/DEBIAN/preinst'
INSTALLER = ROOT / 'installer/standard/install.py'
ANCHORS = ('/usr/share/pve-manager/index.html.tpl', '/usr/share/perl5/PVE/API2/Nodes.pm')


def load_installer():
    """Load install.py by its path to read its limits."""
    spec = importlib.util.spec_from_file_location('suite_install', INSTALLER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@unittest.skipUnless(shutil.which('dpkg'), 'dpkg required')
class CorePreinstTests(unittest.TestCase):
    """Each failed check stops the install with exit code 1."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / 'bin').mkdir()
        (self.root / 'etc').mkdir()
        self.host(debian='13.2', pve='install ok installed|9.3.1', free_kib=4194304)

    def host(self, debian=None, pve=None, free_kib=None):
        """Set the fake Debian release, pve-manager state and free space."""
        if debian is not None:
            (self.root / 'etc/debian_version').write_text(debian + '\n')
        stubs = {'dpkg-query': f"printf '%s' '{pve}'" if pve is not None else None,
                 'df': (f"printf 'Filesystem 1024-blocks Used Available\\n"
                        f"/dev/x 1 1 {free_kib} 1%% /\\n'") if free_kib is not None else None}
        for name, body in stubs.items():
            if body is not None:
                path = self.root / 'bin' / name
                path.write_text('#!/bin/sh\n' + body + '\n')
                path.chmod(0o755)

    def run_preinst(self, action='install'):
        """Run the preinst with host paths moved into the test folder."""
        text = PREINST.read_text().replace('/etc/debian_version',
                                           str(self.root / 'etc/debian_version'))
        text = text.replace(' /usr/share/', ' ' + str(self.root) + '/usr/share/')
        script = self.root / 'preinst'
        script.write_text(text)
        env = {**os.environ, 'PATH': f"{self.root / 'bin'}:{os.environ['PATH']}"}
        return subprocess.run(['/bin/sh', str(script), action], env=env,
                              capture_output=True, text=True, timeout=10)

    def test_supported_host_passes(self):
        for action in ('install', 'upgrade', 'abort-upgrade'):
            self.assertEqual(self.run_preinst(action).returncode, 0)

    def test_pve_manager_in_the_middle_of_an_update_passes(self):
        """APT may run this preinst before pve-manager is fully configured."""
        for state in ('install ok triggers-pending', 'install ok triggers-awaited',
                      'install ok unpacked', 'hold ok half-configured'):
            with self.subTest(state=state):
                self.host(pve=state + '|9.3.2')
                self.assertEqual(self.run_preinst('upgrade').returncode, 0)

    def test_unsupported_hosts_are_refused(self):
        cases = ({'debian': '12.9'}, {'pve': 'install ok installed|8.4.1'},
                 {'pve': 'install ok installed|10.0.1'}, {'pve': 'deinstall ok config-files|9.3.1'},
                 {'pve': 'install reinstreq half-installed|9.3.1'},
                 {'pve': ''}, {'free_kib': 1000})
        for case in cases:
            with self.subTest(case=case):
                self.setUp()
                self.host(**case)
                result = self.run_preinst()
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn('pve-toolkit-core:', result.stderr)

    def test_oversized_pve_file_is_refused(self):
        anchor = self.root / ANCHORS[1].lstrip('/')
        anchor.parent.mkdir(parents=True)
        with anchor.open('wb') as handle:
            handle.truncate(8 * 1024 * 1024)
        self.assertEqual(self.run_preinst().returncode, 0)
        with anchor.open('ab') as handle:
            handle.write(b'x')
        result = self.run_preinst()
        self.assertEqual(result.returncode, 1)
        self.assertIn('Nodes.pm', result.stderr)

    def test_limits_match_installer(self):
        text = PREINST.read_text()
        installer = load_installer()
        for path, size in installer.PVE_ANCHOR_LIMITS.items():
            self.assertIn(f'check_size {path} {size}\n', text)
        self.assertIn(f'-ge {installer.MIN_INSTALL_FREE // 1024} ]', text)


if __name__ == '__main__':
    unittest.main()
