"""Tests for the PVE package download and the update matrix.

Small DEB files with synthetic PVE files are built here; the real PVE
packages are only used by the GitHub check "PVE update matrix".
"""
import gzip
import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from integration_package_provenance import OWNERS
import pve_dpkg_update_check as dpkg_check
import pve_package_source as source
import pve_update_matrix as matrix
from test_backup_guard import STOCK_VZDUMP
from test_integration_idempotence import (
    STOCK_HTTP, STOCK_NODES, STOCK_QEMU, STOCK_SCAN, STOCK_UI)

STOCK = dict(zip(OWNERS, (STOCK_UI, STOCK_NODES, STOCK_SCAN, STOCK_HTTP,
                          STOCK_QEMU, STOCK_VZDUMP)))
NODES = '/usr/share/perl5/PVE/API2/Nodes.pm'
QEMU = '/usr/share/perl5/PVE/API2/Qemu.pm'


class MatrixFixture(unittest.TestCase):
    """A folder with one synthetic DEB of every package."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.debs = self.base / 'debs'
        self.debs.mkdir()
        for name in set(OWNERS.values()):
            self.build(name, '9.3.1')

    def build(self, package, version, **changes):
        """Build one DEB; ``changes`` maps a file name to its new text."""
        tree = self.base / f'{package}-{version}'
        (tree / 'DEBIAN').mkdir(parents=True)
        (tree / 'DEBIAN/control').write_text(
            f'Package: {package}\nVersion: {version}\nArchitecture: all\n'
            'Maintainer: Test <test@example.invalid>\nDescription: test\n')
        for path, owner in OWNERS.items():
            if owner == package:
                target = tree / path.lstrip('/')
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(changes.get(target.stem, STOCK[path]))
        subprocess.run(
            ['dpkg-deb', '--build', '--root-owner-group', str(tree),
             str(self.debs)], check=True, capture_output=True)

    def run_matrix(self):
        return matrix.run_matrix(matrix.load_packages(self.debs))


class Matrix(MatrixFixture):
    """The walk through package versions finds good and bad updates."""

    def test_updates_run_in_version_order(self):
        extra = STOCK_NODES.replace('use strict;', 'use strict;\n# new')
        self.build('pve-manager', '9.3.10', Nodes=extra)
        self.build('pve-manager', '9.3.2')
        rows = self.run_matrix()
        self.assertEqual([row['step'] for row in rows],
                         ['first install', 'pve-manager 9.3.1 -> 9.3.2',
                          'pve-manager 9.3.2 -> 9.3.10'])
        self.assertEqual({row['result'] for row in rows}, {'PASS'})

    def test_changed_layout_is_reported(self):
        """A PVE version without the vm_start line fails its own step."""
        broken = STOCK_QEMU.replace('PVE::QemuServer::vm_start(', 'start(')
        self.build('qemu-server', '9.3.2', Qemu=broken)
        first, second = self.run_matrix()
        self.assertEqual(first['result'], 'PASS')
        self.assertEqual(second['result'], 'FAIL')
        self.assertIn('vm_start', second['problems'][0])

    def test_growing_patch_is_reported(self):
        """A patch that adds a line on every install must not pass."""
        packages = matrix.load_packages(self.debs)
        original = matrix.load_integration

        def growing(root):
            core = original(root)
            install = core.install_nodes

            def install_and_grow(path):
                install(path)
                path.write_text(path.read_text() + '\n')

            core.install_nodes = install_and_grow
            return core

        with patch.object(matrix, 'load_integration', growing):
            row = matrix.run_matrix(packages)[0]
        self.assertIn(f'{NODES}: changed by a repeat install',
                      row['problems'])
        self.assertIn(f'{NODES}: not restored by removal', row['problems'])

    def test_missing_package_is_an_error(self):
        next(self.debs.glob('qemu-server*')).unlink()
        with self.assertRaisesRegex(ValueError, 'no qemu-server'):
            matrix.load_packages(self.debs)


class Download(unittest.TestCase):
    """Only listed and unchanged packages are accepted."""

    ROWS = [{'package': 'pve-manager', 'version': version}
            for version in ('9.3.10', '9.3.2', '9.1.9', '10.0.1', '9.2~rc1',
                            '9.3.2')]

    def test_versions_are_limited_and_sorted(self):
        wanted = source.PACKAGES['pve-manager']
        rows = source.select(self.ROWS, 'pve-manager', wanted)
        self.assertEqual([row['version'] for row in rows],
                         ['9.3.2', '9.3.10'])

    def test_missing_package_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'no suitable'):
            source.select([], 'pve-manager', source.PACKAGES['pve-manager'])

    def test_ui_option_gets_the_web_interface(self):
        for options, packages in (([], source.PACKAGES),
                                  (['--ui'], source.UI_PACKAGES)):
            with patch('sys.argv', ['x', 'folder', *options]), patch.object(
                    source, 'download', return_value=[]) as download:
                self.assertEqual(source.main(), 0)
            self.assertIs(download.call_args.args[2], packages)

    def test_changed_index_is_refused(self):
        """The list must have the checksum from the signed Release file."""
        good = gzip.compress(b'Package: pve-manager\n')
        digest = hashlib.sha256(good).hexdigest()
        lines = [f' {digest} {len(good)} {name}/binary-amd64/Packages.gz\n'
                 for name in source.COMPONENTS]
        release = ('Origin: Proxmox\nSHA256:\n' + ''.join(lines)).encode()
        for packed, accepted in ((good, True), (good + b'x', False)):
            answers = {'Release': release, 'Packages.gz': packed}
            with patch.object(source, 'verify_signature'), patch.object(
                    source, 'fetch', side_effect=lambda url, limit:
                    answers.get(url.rsplit('/', 1)[1], b'')):
                if accepted:
                    self.assertEqual(len(source.signed_indexes('x')), 2)
                else:
                    with self.assertRaisesRegex(ValueError, 'checksum'):
                        source.signed_indexes('x')


class DpkgCheck(unittest.TestCase):
    """Rules of the container check that need no container."""

    def test_refuses_to_run_outside_a_container(self):
        with patch.object(dpkg_check, 'CONTAINER_MARKS', ()), patch.object(
                dpkg_check, 'run') as run, patch('sys.argv', ['x', 'a.deb']):
            self.assertEqual(dpkg_check.main(), 2)
        run.assert_not_called()

    def test_patched_files_match_the_integration(self):
        core = matrix.load_integration(Path(self.enterContext(
            tempfile.TemporaryDirectory())))
        current = {path.name for path in (core.UI, core.NODES, core.QEMU,
                                          core.VZDUMP)}
        self.assertEqual({Path(path).name for path in dpkg_check.PATCHED},
                         current)
        self.assertLessEqual(set(dpkg_check.PATCHED), set(OWNERS))

    def test_missing_patch_is_reported(self):
        """The state after an update when the dpkg trigger did not run."""
        failed = subprocess.CompletedProcess([], 1, '', 'marker drift')
        with patch.object(dpkg_check, 'run', return_value=failed), \
                patch.object(dpkg_check, 'checksums', return_value={}), \
                patch.object(dpkg_check, 'changed_files', return_value=set()):
            problems = dpkg_check.check_patched()
        self.assertIn('marker drift', problems[0])
        self.assertEqual(len(problems), 3)

    def test_refused_storage_type_is_reported(self):
        """A PVE update may stop to accept a storage type of the Toolkit."""
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        answer = subprocess.CompletedProcess([], 0, 'dir pvetk-iser', 'old')
        with patch.object(dpkg_check, 'run', return_value=answer), \
                patch.object(dpkg_check, 'STORAGE_PLUGINS', folder):
            self.assertEqual(dpkg_check.check_storage_types(), [])
            (folder / 'PVEToolkitISER.pm').touch()
            problems = dpkg_check.check_storage_types()
        self.assertEqual(len(problems), 1)
        self.assertIn('pvetk-nvme-rdma', problems[0])

    def verify(self, code, stdout='', stderr=''):
        """Run changed_files() with a prepared answer of dpkg."""
        answer = subprocess.CompletedProcess([], code, stdout, stderr)
        info = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in dpkg_check.MINIMUM:
            (info / f'{name}.md5sums').touch()
        with patch.object(dpkg_check, 'run', return_value=answer), \
                patch.object(dpkg_check, 'DPKG_INFO', info):
            return dpkg_check.changed_files()

    def test_verify_lists_changed_files(self):
        self.assertEqual(self.verify(0), set())
        self.assertEqual(self.verify(0, f'??5??????   {QEMU}\n'), {QEMU})

    def test_failed_verify_is_not_a_clean_result(self):
        """Removal must not pass when dpkg could not check the files."""
        for answer in ((1, '', 'package is not installed'), (2, '', ''),
                       (1, f'??5??????   {QEMU}\n', 'not installed'),
                       (0, '', 'cannot read a file')):
            with self.subTest(answer=answer), self.assertRaisesRegex(
                    RuntimeError, 'verify failed'):
                self.verify(*answer)

    def test_missing_checksums_are_an_error(self):
        """dpkg --verify stays silent when it has no checksum list."""
        empty = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with patch.object(dpkg_check, 'DPKG_INFO', empty):
            with self.assertRaisesRegex(RuntimeError, 'no checksums'):
                dpkg_check.changed_files()


class FakeApt:
    """APT and dpkg stand-in that also updates packages on its own.

    ``pulls`` maps an installed "name=version" to further versions that
    APT brings along, like a dependency does.
    """

    def __init__(self, installed, pulls=None):
        self.installed = dict(installed)
        self.pulls = pulls or {}
        self.calls = []

    def install(self, *packages):
        """Install the requested versions and everything they pull in."""
        self.calls.append(packages)
        for item in packages:
            if '=' in item:
                name, version = item.split('=')
                self.installed[name] = version
                self.installed.update(self.pulls.get(item, {}))

    def patches(self):
        """Return the replacements for the functions of the tool."""
        return patch.multiple(
            dpkg_check, apt_install=self.install,
            can_install=lambda *packages: True,
            installed_versions=lambda: dict(self.installed),
            check_patched=list, check_removed=list,
            required=lambda *command: '')


class InstalledVersions(unittest.TestCase):
    """Steps follow the versions on the disk, not the requested ones."""

    VERSIONS = {'pve-manager': ['9.3.1', '9.3.2'],
                'qemu-server': ['9.2.1', '9.2.2', '9.2.3']}
    START = {'pve-manager': '9.3.1', 'qemu-server': '9.2.1'}

    def test_dependency_update_is_not_undone(self):
        """pve-manager 9.3.2 brings qemu-server 9.2.2 along."""
        apt = FakeApt(self.START,
                      {'pve-manager=9.3.2': {'qemu-server': '9.2.2'}})
        report = dpkg_check.Report()
        with apt.patches():
            dpkg_check.update_packages(report, self.VERSIONS)
        self.assertEqual([row['step'] for row in report.rows],
                         ['pve-manager 9.3.1 -> 9.3.2',
                          'qemu-server 9.2.2 -> 9.2.3'])
        self.assertEqual(report.rows[0]['versions'],
                         {'pve-manager': '9.3.2', 'qemu-server': '9.2.2'})

    def test_other_version_than_requested_fails(self):
        apt = FakeApt(self.START,
                      {'qemu-server=9.2.2': {'qemu-server': '9.2.3'}})
        report = dpkg_check.Report()
        with apt.patches():
            dpkg_check.update_packages(report, self.VERSIONS)
        row = report.rows[1]
        self.assertEqual(row['result'], 'FAIL')
        self.assertIn('expected 9.2.2', row['problems'][0])

    def test_reinstall_names_the_installed_versions(self):
        apt = FakeApt({})
        with apt.patches(), patch.object(
                dpkg_check, 'available', self.VERSIONS.get):
            rows = dpkg_check.check_updates(Path('core.deb'))
        self.assertEqual(apt.calls[-1], ('--reinstall', 'pve-manager=9.3.2',
                                         'qemu-server=9.2.3'))
        self.assertEqual({row['result'] for row in rows}, {'PASS'})


if __name__ == '__main__':
    unittest.main()
