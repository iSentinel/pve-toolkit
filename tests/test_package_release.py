"""Check the version of kept packages and the folder with the installer."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from test_installer_recovery import load
from tools.package_contract import TARGET_VERSION, parse_control
from tools.package_release import (build_commit, build_version, set_source,
                                   set_version, write_installer)
from tools.private_build_check import build, deb_name

ROOT = Path(__file__).resolve().parents[1]
STORAGE = ROOT / 'source/pve9/pve-toolkit-storage'
REPOSITORY = 'https://github.com/iSentinel/pve-toolkit'
VERSION = f'{TARGET_VERSION}.20261226045855'


class VersionTests(unittest.TestCase):
    """The version grows with every commit and is the same for one commit."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.git('init', '-q')
        for name in ('source', 'addons', 'installer'):
            (self.root / name).mkdir()
            (self.root / name / 'file').write_text('1')

    def git(self, *arguments, date='2026-12-26T06:58:55+02:00'):
        """Run Git with a fixed identity and time."""
        identity = {f'GIT_{role}_{key}': value for role in ('AUTHOR', 'COMMITTER')
                    for key, value in (('NAME', 'Test'), ('DATE', date),
                                       ('EMAIL', 'test@example.invalid'))}
        subprocess.run(['git', '-C', self.root, *arguments], check=True,
                       env={'PATH': '/usr/bin:/bin', **identity})

    def commit(self, date):
        """Commit everything at the given time and return the version."""
        self.git('add', '.')
        self.git('commit', '-q', '--allow-empty', '-m', 'test', date=date)
        return build_version(self.root)

    def test_version_is_the_commit_time_in_utc(self):
        self.assertEqual(self.commit('2026-12-26T06:58:55+02:00'), VERSION)
        self.assertEqual(build_version(self.root), VERSION)

    def test_dpkg_sees_a_later_commit_as_newer(self):
        first = self.commit('2026-12-26T06:58:55+02:00')
        second = self.commit('2026-12-26T05:00:00+00:00')
        for older, newer in ((TARGET_VERSION, first), (first, second),
                             (second, '0.1.0-2+pve9')):
            subprocess.run(['dpkg', '--compare-versions', older, 'lt', newer], check=True)

    def test_commits_with_the_same_time_name_different_sources(self):
        """The version is equal then, the address of the source is not."""
        found = []
        for name in ('first', 'second'):
            version = self.commit('2026-12-26T05:00:00+00:00')
            folder = self.root.parent / f'{self.root.name}-{name}'
            self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
            folder.mkdir()
            commit = build_commit(self.root)
            build(STORAGE, folder, version, commit)
            fields = parse_control(folder / 'control/control')
            self.assertEqual(fields['Homepage'], f'{REPOSITORY}/tree/{commit}')
            self.assertRegex(commit, r'\A[0-9a-f]{40}\Z')
            found.append((fields['Version'], commit))
        self.assertEqual(found[0][0], found[1][0])
        self.assertNotEqual(found[0][1], found[1][1])

    def test_uncommitted_change_is_refused(self):
        self.commit('2026-12-26T06:58:55+02:00')
        (self.root / 'source/file').write_text('2')
        with self.assertRaisesRegex(ValueError, 'commit the changes'):
            build_version(self.root)


class InstallerFolderTests(unittest.TestCase):
    """The installer accepts the folder that the build creates."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)

    def test_control_without_the_expected_version_is_refused(self):
        control = self.folder / 'control'
        control.write_text('Package: a\nVersion: 9\n')
        with self.assertRaisesRegex(ValueError, 'expected version'):
            set_version(control, VERSION)

    def test_control_without_an_address_is_refused(self):
        control = self.folder / 'control'
        control.write_text('Package: a\n')
        with self.assertRaisesRegex(ValueError, 'Homepage'):
            set_source(control, 'a' * 40)

    def test_kept_package_has_the_release_version(self):
        build(STORAGE, self.folder, VERSION)
        fields = parse_control(self.folder / 'control/control')
        self.assertEqual(fields['Version'], VERSION)
        self.assertIn(f'pve-toolkit-core (>= {TARGET_VERSION})', fields['Depends'])

    def test_installer_verifies_the_folder(self):
        packages = self.folder / 'debs'
        packages.mkdir()
        for package in (ROOT / 'source/pve9').iterdir():
            (packages / deb_name(package, VERSION)).write_text(package.name)
        target = self.folder / 'installer'
        write_installer(ROOT, packages, target, VERSION)
        module = load()
        manifest = module.load_manifest(target)
        paths = module.package_paths(target, manifest, list(manifest['modules']))
        self.assertEqual({Path(path).name for path in paths},
                         {path.name for path in packages.iterdir()})
        self.assertTrue((target / 'install.sh').stat().st_mode & 0o100)

    def test_existing_folder_is_not_overwritten(self):
        with self.assertRaises(FileExistsError):
            write_installer(ROOT, self.folder, self.folder, VERSION)


if __name__ == '__main__':
    unittest.main()
