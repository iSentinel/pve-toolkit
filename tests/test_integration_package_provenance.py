"""Exercise real offline signatures and synthetic archive evidence."""
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
import io
import shutil
import subprocess
import tarfile
import tempfile
import unittest

from tools import integration_package_provenance as p
from tools import integration_package_member as m

ANCHOR = '/usr/share/pve-manager/index.html.tpl'
CONTENT = b'synthetic pristine anchor\n'
NOW = datetime.now(timezone.utc) + timedelta(minutes=1)


def tar_bytes(entries):
    """Create a synthetic tar without touching host paths."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode='w') as archive:
        for name, data, kind in entries:
            info = tarfile.TarInfo(name)
            info.type = kind
            info.size = len(data)
            if kind == tarfile.SYMTYPE:
                info.linkname = '/foreign'
            archive.addfile(info, io.BytesIO(data))
    return out.getvalue()


def deb_bytes(entries=None, version='9.3.1'):
    """Build the three-member DEB layout in memory."""
    control = f'Package: pve-manager\nVersion: {version}\nArchitecture: all\n'.encode()
    entries = entries if entries is not None else [
        ('.' + ANCHOR, CONTENT, tarfile.REGTYPE)]
    parts = [('debian-binary', b'2.0\n'),
             ('control.tar', tar_bytes([('./control', control, tarfile.REGTYPE)])),
             ('data.tar', tar_bytes(entries))]
    out = bytearray(b'!<arch>\n')
    for name, data in parts:
        out.extend(f'{name:<16}{0:<12}{0:<6}{0:<6}{100644:<8}{len(data):<10}`\n'.encode())
        out.extend(data)
        if len(data) % 2:
            out.extend(b'\n')
    return bytes(out)


def index_bytes(deb):
    """Return a pinned synthetic Packages entry."""
    return (f'Package: pve-manager\nVersion: 9.3.1\nArchitecture: all\n'
            f'Filename: pool/pve-manager.deb\nSize: {len(deb)}\n'
            f'SHA256: {p.digest(deb)}\n').encode()


def release_bytes(index):
    """Return matching Release metadata with an explicit validity window."""
    return (f'Origin: Fixture\nLabel: Fixture\nSuite: stable\nCodename: trixie\n'
            f'Components: pve-no-subscription\nArchitectures: amd64\n'
            f'Date: {format_datetime(NOW - timedelta(minutes=2))}\n'
            f'Valid-Until: {format_datetime(NOW + timedelta(days=1))}\n'
            f'SHA256:\n {p.digest(index)} {len(index)} '
            'pve-no-subscription/binary-amd64/Packages\n').encode()


class PackageMemberTests(unittest.TestCase):
    """Check exact archive identity without extraction."""

    def review(self, deb):
        package = p.package_index(index_bytes(deb), deb, anchor=ANCHOR,
                                  version='9.3.1', architecture='all')
        return m.review_member(deb, anchor=ANCHOR, package=package,
                               expected_sha256=p.digest(CONTENT))

    def test_exact_member(self):
        result = self.review(deb_bytes())
        self.assertTrue(result['member_verified'])
        self.assertFalse(result['apply_allowed'])

    def test_reject_altered_archive(self):
        for entries in ([], [(ANCHOR, CONTENT, tarfile.REGTYPE)],
                        [('.' + ANCHOR, b'foreign', tarfile.REGTYPE)],
                        [('.' + ANCHOR, CONTENT, tarfile.REGTYPE)] * 2,
                        [('./usr', b'', tarfile.SYMTYPE),
                         ('.' + ANCHOR, CONTENT, tarfile.REGTYPE)],
                        [('.' + ANCHOR, b'', tarfile.SYMTYPE)]):
            with self.subTest(entries=entries), self.assertRaises(ValueError):
                self.review(deb_bytes(entries))

    @unittest.skipUnless(shutil.which('dpkg-deb'), 'dpkg-deb unavailable')
    def test_real_compressed_deb(self):
        with tempfile.TemporaryDirectory(prefix='pve-deb-fixture-') as tmp:
            root = Path(tmp) / 'package'
            (root / 'DEBIAN').mkdir(parents=True)
            (root / 'DEBIAN/control').write_text(
                'Package: pve-manager\nVersion: 9.3.1\nArchitecture: all\n'
                'Maintainer: Fixture <fixture@example.invalid>\nDescription: Fixture\n')
            anchor = root / ANCHOR.lstrip('/')
            anchor.parent.mkdir(parents=True)
            anchor.write_bytes(CONTENT)
            for compression in ('xz', 'gzip'):
                with self.subTest(compression=compression):
                    path = Path(tmp) / 'fixture.deb'
                    subprocess.run(['dpkg-deb', '-Z' + compression, '--build',
                                    str(root), str(path)], check=True,
                                   capture_output=True, timeout=10)
                    self.assertTrue(self.review(path.read_bytes())['member_verified'])

    def test_trailing_tar_payload(self):
        raw = tar_bytes([('.' + ANCHOR, CONTENT, tarfile.REGTYPE)])
        with self.assertRaises(ValueError):
            m._read_member(raw + raw, ANCHOR.lstrip('/'), m.MAX_MEMBER)

    def test_control_mismatch(self):
        with self.assertRaises(ValueError):
            self.review(deb_bytes(version='9.3.2'))

    def test_duplicate_package_and_wrong_hash(self):
        deb = deb_bytes()
        index = index_bytes(deb)
        for invalid in (index + b'\n' + index, index.replace(b'Size:', b'Size: 0\nSize:'),
                        index.replace(p.digest(deb).encode(), b'0' * 64)):
            with self.subTest(), self.assertRaises(ValueError):
                p.package_index(invalid, deb, anchor=ANCHOR,
                                version='9.3.1', architecture='all')


@unittest.skipUnless(shutil.which('gpg') and shutil.which('gpgv'), 'GnuPG unavailable')
class SignedReleaseTests(unittest.TestCase):
    """Generate a disposable signing key and verify the actual signature."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='pve-provenance-test-')
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root = Path(cls.tmp.name)
        cls.gpg = ['gpg', '--homedir', cls.tmp.name, '--batch', '--yes',
                   '--pinentry-mode', 'loopback', '--passphrase', '']
        subprocess.run(cls.gpg + ['--quick-generate-key', 'Synthetic Fixture',
                                  'ed25519', 'sign', '0'], check=True,
                       capture_output=True, timeout=15)
        listing = subprocess.check_output(cls.gpg + ['--with-colons', '--list-keys'])
        cls.fingerprint = next(x.split(':')[9] for x in listing.decode().splitlines()
                               if x.startswith('fpr:'))
        cls.keyring = subprocess.check_output(cls.gpg + ['--export', cls.fingerprint])
        cls.deb = deb_bytes()
        cls.index = index_bytes(cls.deb)
        cls.release = release_bytes(cls.index)
        cls.trust = dict(keyring_sha256=p.digest(cls.keyring), signer=cls.fingerprint,
                         origin='Fixture', label='Fixture', suite='stable',
                         codename='trixie', component='pve-no-subscription',
                         architecture='amd64')

    def sign(self, release):
        (self.root / 'Release').write_bytes(release)
        subprocess.run(self.gpg + ['--output', str(self.root / 'Release.gpg'),
                                   '--detach-sign', str(self.root / 'Release')],
                       capture_output=True, check=True, timeout=10)
        return (self.root / 'Release.gpg').read_bytes()

    def review(self, **changes):
        options = dict(release=self.release, signature=self.sign(self.release),
                       keyring=self.keyring, index=self.index, deb=self.deb,
                       trust=self.trust, anchor=ANCHOR, version='9.3.1',
                       package_architecture='all', now=NOW)
        options.update(changes)
        return p.review(**options)

    def test_valid_signed_chain_stays_held(self):
        result = self.review()
        self.assertTrue(result['signed_index_chain_verified'])
        self.assertFalse(result['member_verified'])
        self.assertFalse(result['apply_allowed'])
        self.assertTrue(m.review_member(self.deb, anchor=ANCHOR,
                        package=result['package'], expected_sha256=p.digest(CONTENT))[
                            'member_verified'])

    def test_complete_chain(self):
        result = m.review_chain(self.release, self.sign(self.release), self.keyring,
                                self.index, self.deb, trust=self.trust, anchor=ANCHOR,
                                version='9.3.1', package_architecture='all', now=NOW,
                                expected_sha256=p.digest(CONTENT))
        self.assertTrue(result['member_verified'])
        self.assertTrue(result['signed_index_chain_verified'])
        self.assertFalse(result['publication_allowed'])

    def test_signature_and_pin_tampering(self):
        for changes in (dict(release=self.release + b'\n'), dict(signature=b'bad'),
                        dict(trust={**self.trust, 'signer': '0' * 40}),
                        dict(trust={**self.trust, 'keyring_sha256': '0' * 64})):
            with self.subTest(), self.assertRaises(ValueError):
                self.review(**changes)

    def test_index_deb_and_scope_tampering(self):
        for changes in (dict(index=self.index + b'\n'), dict(deb=self.deb + b'x'),
                        dict(trust={**self.trust, 'origin': 'Foreign'}),
                        dict(package_architecture='arm64'), dict(version='9.3.2'),
                        dict(now=NOW - timedelta(days=1))):
            with self.subTest(), self.assertRaises(ValueError):
                self.review(**changes)

    def test_expired_or_ambiguous_signed_metadata(self):
        for release in (self.release.replace(format_datetime(NOW + timedelta(days=1)).encode(),
                                             format_datetime(NOW - timedelta(days=1)).encode()),
                        self.release.replace(b'Valid-Until:', b'Unknown:'),
                        self.release + b'Origin: Fixture\n',
                        self.release + self.release.split(b'SHA256:\n')[1]):
            with self.subTest(), self.assertRaises(ValueError):
                self.review(release=release, signature=self.sign(release))
