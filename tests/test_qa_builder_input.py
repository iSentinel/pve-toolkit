"""Local signed synthetic package archive and fail-closed import checks."""
import datetime as dt
import gzip
import hashlib
import io
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

import qa_builder_input as review


def sha(data):
    return hashlib.sha256(data).hexdigest()


def archive(files):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode='w:') as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return stream.getvalue()


class BuilderInputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        gpg = ['gpg', '--homedir', str(root), '--batch', '--pinentry-mode',
               'loopback', '--passphrase', '']
        subprocess.run(gpg + ['--quick-gen-key', 'QA Fixture', 'ed25519',
                              'sign', '1d'], check=True, capture_output=True)
        listing = subprocess.check_output(gpg + ['--with-colons', '--list-keys'])
        pin = next(line.split(':')[9] for line in listing.decode().splitlines()
                   if line.startswith('fpr:'))
        key = subprocess.check_output(gpg + ['--export', pin])
        package = root / 'pkg' / 'DEBIAN'
        package.mkdir(parents=True)
        (package / 'control').write_text('Package: proxmox-auto-install-assistant\n'
            'Version: 9.2.14\nArchitecture: amd64\nMaintainer: QA <qa@example.invalid>\n'
            'Description: inert synthetic fixture\n')
        subprocess.run(['dpkg-deb', '--build', str(package.parent), str(root/'p.deb')],
                       check=True, capture_output=True)
        deb = (root/'p.deb').read_bytes()
        record = dict(Package=review.PACKAGE, Version='9.2.14', Architecture='amd64',
                      Filename='fixture.deb', Size=str(len(deb)), SHA256=sha(deb))
        index = gzip.compress(('\n'.join(f'{k}: {v}' for k, v in record.items())
                               + '\n\n').encode(), mtime=0)
        cls.now = dt.datetime.now(dt.timezone.utc)
        from email.utils import format_datetime
        release = (f'Origin: Proxmox\nCodename: trixie\nDate: {format_datetime(cls.now)}\n'
                   f'SHA256:\n {sha(index)} {len(index)} {review.INDEX}\n').encode()
        (root/'Release').write_bytes(release)
        subprocess.run(gpg + ['--clearsign', '--output', str(root/'InRelease'),
                              str(root/'Release')], check=True, capture_output=True)
        cls.files = {'InRelease': (root/'InRelease').read_bytes(),
                     'release-key.gpg': key, 'assistant.deb': deb, 'Packages.gz': index}
        cls.raw = archive(cls.files)
        cls.pins = dict(archive_sha256=sha(cls.raw), fingerprint=pin,
                        release_sha256=sha(release), inrelease_sha256=sha(cls.files['InRelease']),
                        index_sha256=sha(index), package=record)

    def check(self, raw=None, pins=None, now=None, expected=False):
        result = review.review_input(raw if raw is not None else self.raw,
                                     pins or self.pins, now or self.now)
        self.assertEqual(result['status'], 'AUTHENTICATED_INPUT_HELD' if expected
                         else 'INPUT_REJECTED_HELD')
        self.assertFalse(any(v for k, v in result.items() if k != 'status'))

    def test_real_signature_and_package(self):
        self.check(expected=True)

    def test_bad_pins(self):
        for field in ('archive_sha256', 'release_sha256', 'inrelease_sha256',
                      'index_sha256', 'fingerprint'):
            with self.subTest(field=field):
                self.check(pins=dict(self.pins, **{field: '0'*64}))

    def test_age(self):
        self.check(now=self.now+dt.timedelta(days=15))

    def test_future(self):
        self.check(now=self.now-dt.timedelta(hours=2))

    def test_invalid_members(self):
        for name in ('../escape', 'extra'):
            with self.subTest(name=name):
                raw = archive(dict(self.files, **{name: b'no'}))
                self.check(raw=raw, pins=dict(self.pins, archive_sha256=sha(raw)))

    def test_changed_deb(self):
        raw = archive(dict(self.files, **{'assistant.deb': b'changed'}))
        self.check(raw=raw, pins=dict(self.pins, archive_sha256=sha(raw)))

    def test_missing_member(self):
        raw = archive({k:v for k,v in self.files.items() if k != 'release-key.gpg'})
        self.check(raw=raw, pins=dict(self.pins, archive_sha256=sha(raw)))

    def test_changed_signature(self):
        files = dict(self.files, InRelease=self.files['InRelease'].replace(b'Origin: Proxmox', b'Origin: Other'))
        raw = archive(files)
        self.check(raw=raw, pins=dict(self.pins, archive_sha256=sha(raw), inrelease_sha256=sha(files['InRelease'])))

    def test_changed_record(self):
        self.check(pins=dict(self.pins, package=dict(self.pins['package'], Version='9.9')))
