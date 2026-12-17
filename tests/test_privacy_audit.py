"""Tests for the privacy audit tools.

All private-looking values here are fake. They are built from pieces at run
time so that the repository itself never contains a real-looking secret.
"""
import contextlib
import gzip
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tools import privacy_audit
from tools.privacy_artifacts import scan_deb
from tools.privacy_rules import DEFAULT_POLICY, AuditError, Policy

# Fake values assembled from parts (see module docstring).
SESSION_URL = 'https://claude.ai/' + 'code/' + 'session_' + 'Fake0123456789'
TRAILER = 'Claude-' + 'Session: ' + SESSION_URL
TOKEN = 'gh' + 'p_' + 'A1b2C3d4' * 5
PERSONAL = 'someone' + '@' + 'gmail.com'
KEY = '-----BEGIN ' + 'RSA PRIVATE KEY-----'
HOME = '/home/' + 'jdoe/' + 'notes.txt'


def policy_data() -> dict:
    """Return a fresh copy of the real policy file."""
    return json.loads(DEFAULT_POLICY.read_text(encoding='utf-8'))


def git(root: Path, *args: str, email: str = 'dev@pve-toolkit.invalid') -> None:
    """Run Git in a test repository with a fixed identity."""
    env = {**os.environ, 'GIT_AUTHOR_NAME': 'T', 'GIT_AUTHOR_EMAIL': email,
           'GIT_COMMITTER_NAME': 'T', 'GIT_COMMITTER_EMAIL': email}
    subprocess.run(['git', '-C', str(root), *args], check=True, env=env,
                   capture_output=True)


def run_main(*argv: str) -> tuple[int, str]:
    """Run the command line tool and return its exit code and log text."""
    stderr, stdout = io.StringIO(), io.StringIO()
    with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(stdout):
        code = privacy_audit.main(list(argv))
    return code, stderr.getvalue() + stdout.getvalue()


class RuleTests(unittest.TestCase):
    """Text rules find private data and leave normal text alone."""

    def setUp(self):
        self.policy = Policy(policy_data())

    def rules(self, text: str, target: str = 'content') -> set[str]:
        """Return the rule names that match ``text``."""
        return {item.rule for item in
                self.policy.scan_text(text.encode(), target, 'file')}

    def test_detects_private_values(self):
        self.assertIn('session-url', self.rules('see ' + SESSION_URL))
        self.assertIn('github-token', self.rules('token=' + TOKEN))
        self.assertIn('private-key', self.rules(KEY))
        self.assertIn('personal-email', self.rules('mail ' + PERSONAL))
        self.assertIn('home-path', self.rules('cat ' + HOME))

    def test_trailer_only_counts_in_commit_messages(self):
        self.assertIn('session-trailer', self.rules(TRAILER, 'message'))
        self.assertNotIn('session-trailer', self.rules('Claude-Session:'))

    def test_normal_text_passes(self):
        text = ('user root@pam; mail dev@example.invalid; list '
                'pve-devel@lists.proxmox.com; path /home/user/x; ip 192.0.2.1')
        self.assertEqual(self.rules(text), set())

    def test_finding_has_line_but_no_value(self):
        [item] = self.policy.scan_text(b'a\nb ' + TOKEN.encode(), 'content', 'f')
        self.assertEqual(item.line, 2)
        self.assertNotIn(TOKEN, json.dumps(item.to_dict()))

    def test_identities(self):
        check = self.policy.check_identity
        self.assertEqual(check('noreply@anthropic.com', 'c'), [])
        self.assertEqual(check('1+user@users.noreply.github.com', 'c'), [])
        self.assertEqual(check('qa@localhost', 'c', True)[0].severity, 'warn')
        self.assertEqual(check('qa@localhost', 'c')[0].rule, 'identity-unknown')
        self.assertEqual(check(PERSONAL, 'c', True)[0].rule, 'identity-unknown')

    def test_email_in_name_is_found(self):
        self.assertIn('personal-email', self.rules('docs/' + PERSONAL, 'name'))

    def test_private_name_is_replaced_by_neutral_id(self):
        where = self.policy.safe_where(HOME)
        self.assertTrue(where.startswith('path-sha256:'))
        self.assertEqual(self.policy.safe_where('docs/a.md'), 'docs/a.md')


class PolicyTests(unittest.TestCase):
    """Exceptions are narrow and broken policies stop the audit."""

    def exception(self, review_by: str) -> dict:
        """Return a policy with one exception for a token in file ``a``."""
        data = policy_data()
        data['exceptions'] = [{'rule': 'github-token', 'where': 'a',
                               'reason': 'test', 'owner': 'test',
                               'review_by': review_by}]
        return data

    def test_exception_covers_only_its_place(self):
        policy = Policy(self.exception('2999-01-01'))
        self.assertEqual(policy.scan_text(TOKEN.encode(), 'content', 'a'), [])
        self.assertEqual(len(policy.scan_text(TOKEN.encode(), 'content', 'b')), 1)

    def test_expired_exception_is_ignored(self):
        policy = Policy(self.exception('2000-01-01'))
        self.assertEqual(len(policy.scan_text(TOKEN.encode(), 'content', 'a')), 1)

    def test_incomplete_exception_is_an_error(self):
        data = self.exception('2999-01-01')
        del data['exceptions'][0]['reason']
        with self.assertRaises(AuditError):
            Policy(data)

    def test_bad_pattern_is_an_error(self):
        data = policy_data()
        data['rules'][0]['pattern'] = '('
        with self.assertRaises(AuditError):
            Policy(data)


class MessageCommandTests(unittest.TestCase):
    """The commit-msg hook command."""

    def check(self, text: str, *options: str) -> tuple[int, str]:
        """Write ``text`` as a commit message and check it."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'MSG'
            path.write_text(text, encoding='utf-8')
            return run_main('message', *options, str(path))

    def test_session_trailer_blocks_without_printing_it(self):
        code, log = self.check('Fix\n\n' + TRAILER + '\n')
        self.assertEqual(code, 1)
        self.assertNotIn(SESSION_URL, log)

    def test_pr_text_label(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'PR'
            path.write_text('Title\n\n' + SESSION_URL + '\n')
            code, log = run_main('message', '--label', 'pull request', str(path))
        self.assertEqual(code, 1)
        self.assertIn('pull request:3', log)
        self.assertNotIn(SESSION_URL, log)

    def test_clean_message_and_comments_pass(self):
        code, _ = self.check('Fix\n# ' + TRAILER + '\n', '--strip-comments')
        self.assertEqual(code, 0)

    def test_comment_lines_count_without_option(self):
        code, _ = self.check('Title\n## ' + SESSION_URL + '\n')
        self.assertEqual(code, 1)


class ScanCommandTests(unittest.TestCase):
    """The full ``scan`` command on small test repositories."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'repo'
        self.root.mkdir()
        git(self.root, 'init', '-q')
        shutil.copy(DEFAULT_POLICY.parent.parent / '.gitleaks.toml', self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def commit(self, name: str, data: bytes, **kwargs) -> None:
        """Add one file and commit it."""
        (self.root / name).write_bytes(data)
        git(self.root, 'add', name)
        git(self.root, 'commit', '-q', '-m', 'add ' + name, **kwargs)

    def scan(self, *extra: str) -> tuple[int, dict, str]:
        """Run ``scan`` and return exit code, report and log text."""
        report = self.root.parent / 'report.json'
        code, log = run_main('scan', '--root', str(self.root),
                             '--report', str(report), *extra)
        data = json.loads(report.read_text()) if report.exists() else {}
        return code, data, log

    def test_clean_repository_passes(self):
        self.commit('a.txt', b'hello\n')
        code, report, _ = self.scan()
        self.assertEqual((code, report['status']), (0, 'PASS'))
        self.assertFalse(report['coverage_complete'])  # gitleaks skipped

    def test_personal_identity_fails_without_leaking_it(self):
        self.commit('a.txt', b'hello\n', email=PERSONAL)
        code, report, log = self.scan()
        self.assertEqual(code, 1)
        self.assertNotIn(PERSONAL, json.dumps(report) + log)

    def test_secret_inside_gzip_file_is_found(self):
        self.commit('a.gz', gzip.compress(TOKEN.encode()))
        code, report, log = self.scan()
        self.assertEqual(code, 1)
        self.assertEqual(report['findings'][0]['rule'], 'github-token')
        self.assertNotIn(TOKEN, json.dumps(report) + log)

    def assert_hidden(self, value: str, report: dict, log: str) -> None:
        """Check that ``value`` is in neither the report nor the log."""
        self.assertNotIn(value, json.dumps(report) + log)

    def test_private_file_name_is_not_printed(self):
        name = 'backup/home/' + 'jdoe/notes.txt'
        (self.root / 'backup/home/jdoe').mkdir(parents=True)
        self.commit(name, TOKEN.encode())
        code, report, log = self.scan()
        self.assertEqual(code, 1)
        self.assertEqual({f['rule'] for f in report['findings']},
                         {'home-path', 'github-token'})
        files = [f for f in report['findings']
                 if not f['where'].startswith('commit:')]
        self.assertTrue(files)
        self.assertTrue(all(f['where'].startswith('path-sha256:') for f in files))
        self.assert_hidden('jdoe', report, log)

    def test_email_in_file_name_fails(self):
        self.commit('mail-' + PERSONAL, b'neutral\n')
        code, report, log = self.scan()
        self.assertEqual(code, 1)
        self.assertEqual(report['findings'][0]['rule'], 'personal-email')
        self.assert_hidden(PERSONAL, report, log)

    def test_removed_private_data_in_history_is_found(self):
        self.commit('a.txt', ('path ' + HOME + '\n').encode())
        self.commit('a.txt', b'clean\n')
        code, report, log = self.scan()
        self.assertEqual((code, report['status']), (1, 'FAIL'))
        [finding] = report['findings']
        self.assertEqual(finding['rule'], 'home-path')
        self.assertRegex(finding['where'], r'^a\.txt@[0-9a-f]{12}$')
        self.assert_hidden(HOME, report, log)

    def test_unchanged_file_is_reported_once(self):
        self.commit('a.txt', TOKEN.encode())
        code, report, _ = self.scan()
        self.assertEqual(code, 1)
        self.assertEqual([f['where'] for f in report['findings']], ['a.txt'])

    def test_old_name_after_rename_is_reported(self):
        self.commit('old.txt', TOKEN.encode())
        git(self.root, 'mv', 'old.txt', 'new.txt')
        git(self.root, 'commit', '-q', '-m', 'rename')
        _, report, _ = self.scan()
        places = sorted(f['where'].split('@')[0] for f in report['findings'])
        self.assertEqual(places, ['new.txt', 'old.txt'])

    def test_link_target_is_checked_without_following_it(self):
        (self.root / 'link').symlink_to('/home/' + 'jdoe/missing-target')
        git(self.root, 'add', 'link')
        git(self.root, 'commit', '-q', '-m', 'add link')
        code, report, _ = self.scan()
        self.assertEqual(code, 1)
        self.assertEqual(report['findings'][0]['where'], 'link')

    def test_old_identity_only_allowed_on_old_commits(self):
        self.commit('a.txt', b'1\n', email='qa@localhost')
        data = policy_data()
        head = subprocess.run(['git', '-C', str(self.root), 'rev-parse', 'HEAD'],
                              capture_output=True, text=True).stdout.strip()
        data['identities']['legacy_baselines'] = [head]
        policy = self.root.parent / 'policy.json'
        policy.write_text(json.dumps(data))
        code, report, _ = self.scan_with(policy)
        self.assertEqual(code, 0)
        self.commit('b.txt', b'2\n', email='qa@localhost')
        code, report, _ = self.scan_with(policy)
        rules = sorted(f['rule'] for f in report['findings'])
        self.assertEqual((code, rules), (1, ['identity-legacy', 'identity-unknown']))

    def scan_with(self, policy: Path) -> tuple[int, dict, str]:
        """Run ``scan`` with another policy file."""
        report = self.root.parent / 'report.json'
        code, log = run_main('--policy', str(policy), 'scan', '--root',
                             str(self.root), '--report', str(report))
        return code, json.loads(report.read_text()), log

    def test_shallow_clone_is_an_error(self):
        self.commit('a.txt', b'1\n')
        self.commit('b.txt', b'2\n')
        clone = self.root.parent / 'clone'
        subprocess.run(['git', 'clone', '-q', '--depth', '1',
                        'file://' + str(self.root), str(clone)], check=True)
        self.root = clone
        code, report, _ = self.scan()
        self.assertEqual((code, report['status']), (2, 'ERROR'))

    def test_release_without_gitleaks_is_an_error(self):
        self.commit('a.txt', b'hello\n')
        code, _, _ = self.scan('--release')
        self.assertEqual(code, 2)

    def test_wrong_gitleaks_version_is_an_error(self):
        self.commit('a.txt', b'hello\n')
        fake = self.root.parent / 'gitleaks'
        fake.write_text('#!/bin/sh\necho 0.0.1\n')
        fake.chmod(0o755)
        code, report, _ = self.scan('--gitleaks', str(fake))
        self.assertEqual((code, report['status']), (2, 'ERROR'))

    @unittest.skipUnless(shutil.which('gitleaks'), 'gitleaks missing')
    def test_gitleaks_finds_secret_in_history(self):
        token = 'gh' + 'p_' + 'Zq8Lw3Rt5Yx1Nv7Kb2Mc9Pd4Hf6Jg0Sa1Ue3'
        self.commit('a.txt', token.encode())
        self.commit('a.txt', b'removed\n')
        code, report, log = self.scan('--gitleaks', 'auto')
        self.assertEqual(code, 1)
        self.assertIn('gitleaks:github-pat', {f['rule'] for f in report['findings']})
        self.assertNotIn(token, json.dumps(report) + log)


@unittest.skipUnless(Path('/usr/bin/dpkg-deb').exists(), 'dpkg-deb missing')
class ArtifactTests(unittest.TestCase):
    """Built packages are searched in memory and need a copyright file."""

    def build(self, tmp: Path, files: dict[str, bytes]) -> Path:
        """Build a tiny test package that contains ``files``."""
        tree = tmp / 'tree'
        (tree / 'DEBIAN').mkdir(parents=True)
        (tree / 'DEBIAN/control').write_text(
            'Package: demo\nVersion: 1\nArchitecture: all\n'
            'Maintainer: QA <qa@pve-toolkit.invalid>\nDescription: test\n')
        for name, data in files.items():
            (tree / name).parent.mkdir(parents=True, exist_ok=True)
            (tree / name).write_bytes(data)
        subprocess.run(['dpkg-deb', '--root-owner-group', '--build', str(tree),
                        str(tmp / 'demo.deb')], check=True, capture_output=True)
        return tmp / 'demo.deb'

    def test_private_value_and_missing_copyright(self):
        with tempfile.TemporaryDirectory() as tmp:
            deb = self.build(Path(tmp), {'usr/share/x.txt': SESSION_URL.encode()})
            record, found = scan_deb(deb, Policy(policy_data()))
        self.assertEqual({item.rule for item in found},
                         {'session-url', 'license-missing'})
        self.assertEqual(len(record['sha256']), 64)

    def test_link_target_in_package_is_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / 'tree' / 'usr'
            tree.mkdir(parents=True)
            (tree / 'link').symlink_to('/home/' + 'jdoe/missing')
            deb = self.build(Path(tmp), {})
            _, found = scan_deb(deb, Policy(policy_data()))
        self.assertIn('home-path', {item.rule for item in found})

    def test_clean_package_with_copyright_passes(self):
        files = {'usr/share/doc/demo/copyright': b'License: example\n',
                 'usr/share/doc/demo/changelog.gz': gzip.compress(b'ok\n')}
        with tempfile.TemporaryDirectory() as tmp:
            _, found = scan_deb(self.build(Path(tmp), files), Policy(policy_data()))
        self.assertEqual(found, [])


if __name__ == '__main__':
    unittest.main()
