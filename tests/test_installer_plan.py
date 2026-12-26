"""Check how the installer tells an upgrade from a rebuild or a step back.

The tests build small packages and unpack them into a temporary folder that
stands for the node. No package is installed on this machine.
"""
import contextlib
import io
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from test_installer_recovery import CORE, MANIFEST, load

OLD, NEW = '0.1.0-1+pve9.20261226100000', '0.1.0-1+pve9.20261227100000'
POSTINST = '#!/bin/sh\nexit 0\n'


@unittest.skipUnless(shutil.which('dpkg-deb'), 'dpkg-deb required')
class PlanTests(unittest.TestCase):
    """Compare DEB files with an unpacked package."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.module = load()
        self.module.SYSTEM_ROOT = self.folder / 'node'
        self.module.DPKG_INFO = self.folder / 'info'
        self.installed = None
        fake = patch.object(self.module, 'installed_package_version',
                            side_effect=lambda package: self.installed)
        fake.start()
        self.addCleanup(fake.stop)

    def deb(self, version, files, postinst=POSTINST):
        """Build a package with these files and return its path."""
        tree = Path(tempfile.mkdtemp(dir=self.folder))
        (tree / 'DEBIAN').mkdir()
        (tree / 'DEBIAN/control').write_text(
            f'Package: {CORE}\nVersion: {version}\nArchitecture: all\n'
            'Maintainer: Test <test@example.invalid>\nDescription: test\n')
        (tree / 'DEBIAN/conffiles').write_text('/etc/toolkit.conf\n')
        (tree / 'DEBIAN/postinst').write_text(postinst)
        (tree / 'DEBIAN/postinst').chmod(0o755)
        for name, text in {'etc/toolkit.conf': 'default', **files}.items():
            path = tree / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        target = tree.with_suffix('.d') / f'{CORE}_{version}_all.deb'
        target.parent.mkdir()
        subprocess.run(['dpkg-deb', '--root-owner-group', '--build', tree, target],
                       check=True, capture_output=True)
        return str(target)

    def install(self, version, files):
        """Put a package on the stand-in node, like dpkg does."""
        deb = self.deb(version, files)
        control = self.folder / 'control'
        subprocess.run(['dpkg-deb', '-x', deb, self.module.SYSTEM_ROOT], check=True)
        subprocess.run(['dpkg-deb', '-e', deb, control], check=True)
        self.module.DPKG_INFO.mkdir()
        for path in control.iterdir():
            shutil.copy(path, self.module.DPKG_INFO / f'{CORE}.{path.name}')
        root = self.module.SYSTEM_ROOT
        names = ['/.'] + [f'/{path.relative_to(root)}' for path in root.rglob('*')]
        (self.module.DPKG_INFO / f'{CORE}.list').write_text('\n'.join(names) + '\n')
        self.installed = version

    def plan(self, deb, *options):
        """Return (printed text, whether APT has to reinstall)."""
        args = self.module.build_parser(MANIFEST).parse_args(['--all', *options])
        shown = io.StringIO()
        with contextlib.redirect_stdout(shown):
            result = self.module._plan_changes([deb], args)
        return shown.getvalue(), result

    def test_first_install(self):
        text, reinstall = self.plan(self.deb(NEW, {'usr/a': '1'}))
        self.assertIn(f'{CORE}: install {NEW}', text)
        self.assertFalse(reinstall)

    def test_later_build_is_an_upgrade(self):
        self.install(OLD, {'usr/a': '1'})
        text, reinstall = self.plan(self.deb(NEW, {'usr/a': '2'}))
        self.assertIn(f'upgrade {OLD} -> {NEW}', text)
        self.assertFalse(reinstall)

    def test_same_package_is_left_alone(self):
        self.install(OLD, {'usr/a': '1'})
        text, reinstall = self.plan(self.deb(OLD, {'usr/a': '1'}))
        self.assertIn('no change', text)
        self.assertFalse(reinstall)

    def test_edited_settings_are_not_a_rebuild(self):
        self.install(OLD, {'usr/a': '1'})
        (self.module.SYSTEM_ROOT / 'etc/toolkit.conf').write_text('edited')
        self.assertFalse(self.plan(self.deb(OLD, {'usr/a': '1'}))[1])

    def test_same_version_with_other_content_is_replaced(self):
        self.install(OLD, {'usr/a': '1', 'usr/b': '1'})
        script = POSTINST + '# changed\n'
        cases = {'changed file': self.deb(OLD, {'usr/a': '2', 'usr/b': '1'}),
                 'new file': self.deb(OLD, {'usr/a': '1', 'usr/b': '1', 'usr/c': '1'}),
                 'removed file': self.deb(OLD, {'usr/a': '1'}),
                 'script': self.deb(OLD, {'usr/a': '1', 'usr/b': '1'}, script)}
        for name, deb in cases.items():
            with self.subTest(name):
                text, reinstall = self.plan(deb)
                self.assertIn('same version with other files', text)
                self.assertTrue(reinstall)

    def test_going_back_needs_a_clear_request(self):
        self.install(NEW, {'usr/a': '2'})
        deb = self.deb(OLD, {'usr/a': '1'})
        with self.assertRaisesRegex(RuntimeError, '--allow-downgrades'):
            self.plan(deb)
        text, _ = self.plan(deb, '--allow-downgrades')
        self.assertIn(f'downgrade {NEW} -> {OLD}', text)


class AptCommandTests(unittest.TestCase):
    """Options that the installer passes to APT."""

    def command(self, *options, rebuilt=False):
        module = load()
        args = module.build_parser(MANIFEST).parse_args(['--all', '--yes', *options])
        return module._apt_command(args, ['./a.deb'], rebuilt)

    def test_plain_install(self):
        self.assertEqual(self.command()[-3:], ['install', '-y', './a.deb'])

    def test_reinstall_for_a_rebuild_or_on_request(self):
        for command in (self.command('--reinstall'), self.command(rebuilt=True)):
            self.assertEqual(command[-2:], ['--reinstall', './a.deb'])

    def test_downgrade_only_on_request(self):
        self.assertNotIn('--allow-downgrades', self.command(rebuilt=True))
        self.assertIn('--allow-downgrades', self.command('--allow-downgrades'))


if __name__ == '__main__':
    unittest.main()
