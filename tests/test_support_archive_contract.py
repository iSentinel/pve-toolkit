"""Exercise narrow support archives with synthetic summaries only."""
import gzip
import io
import sys
import tarfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import support_archive_contract as contract


def summaries():
    """Return fresh valid fixtures."""
    return {
        'inventory.json': dict.fromkeys(contract.INVENTORY, 1),
        'services.json': dict.fromkeys(contract.SERVICES, 'unknown'),
        'checks.json': dict.fromkeys(contract.CHECKS, 'held'),
    }


def verify(raw):
    """Supply a matching external digest for adversarial archive tests."""
    return contract.review(raw, contract.digest(raw))


def compress(raw):
    """Produce the contract gzip framing for malformed tar fixtures."""
    compressor = zlib.compressobj(level=9, wbits=31)
    return compressor.compress(raw) + compressor.flush()


def files():
    """Return canonical member bytes for mutations."""
    return contract._read_tar(gzip.decompress(contract.build(summaries())))


class SupportArchiveTests(unittest.TestCase):
    """Archive integrity does not authorize collection or cleanup."""

    def test_roundtrip_and_determinism(self):
        raw = contract.build(summaries())
        self.assertEqual(raw, contract.build(summaries()))
        report = verify(raw)
        self.assertTrue(report['integrity_verified'])
        self.assertEqual(report['member_count'], 4)
        for key, value in report.items():
            if key.endswith(('_allowed', '_authenticated', 'freshness_verified')):
                self.assertIs(value, False)

    def test_summary_fields(self):
        for name, key, value in (
            ('inventory.json', 'nodes', True),
            ('inventory.json', 'nodes', -1),
            ('inventory.json', 'nodes', 1000001),
            ('services.json', 'core', 'password=private'),
            ('services.json', 'core', ['active']),
            ('checks.json', 'acl', 'pass'),
            ('checks.json', 'acl', {'held': True}),
            ('checks.json', 'extra', 'held'),
        ):
            with self.subTest(name=name, key=key, value=value):
                fixture = summaries()
                fixture[name][key] = value
                with self.assertRaises(ValueError):
                    contract.build(fixture)

    def test_external_digest(self):
        raw = contract.build(summaries())
        for expected in ('0' * 64, 'x' * 64, None):
            with self.subTest(expected=expected), self.assertRaises(ValueError):
                contract.review(raw, expected)

    def test_gzip_bounds_and_framing(self):
        raw = contract.build(summaries())
        for data in (raw + raw, raw + b'x', raw[:-1], b'x' * 32769,
                     compress(b'0' * 32769), b'not gzip'):
            with self.subTest(size=len(data)), self.assertRaises(ValueError):
                verify(data)

    def test_gzip_metadata(self):
        raw = contract.build(summaries())
        for flag, extra in ((8, b'private-name\0'), (16, b'private-comment\0')):
            with self.subTest(flag=flag), self.assertRaises(ValueError):
                verify(raw[:3] + bytes([flag]) + raw[4:10] + extra + raw[10:])

    def test_tar_layout(self):
        data = files()
        for kind in ('duplicate', 'symlink', 'traversal', 'pax', 'mode', 'extra'):
            with self.subTest(kind=kind):
                stream = io.BytesIO()
                layout = (tarfile.PAX_FORMAT if kind == 'pax'
                          else tarfile.USTAR_FORMAT)
                with tarfile.open(fileobj=stream, mode='w', format=layout) as arc:
                    for name in contract.NAMES:
                        info = tarfile.TarInfo(name)
                        info.size = len(data[name])
                        info.mode = 0o600
                        if name == 'inventory.json':
                            if kind == 'symlink':
                                info.type = tarfile.SYMTYPE
                                info.linkname = '/etc/passwd'
                                info.size = 0
                            if kind == 'traversal':
                                info.name = '../inventory.json'
                            if kind == 'pax':
                                info.pax_headers = {'comment': 'hidden'}
                            if kind == 'mode':
                                info.mode = 0o644
                        arc.addfile(info, io.BytesIO(data[name]))
                        if kind == 'duplicate' and name == 'inventory.json':
                            arc.addfile(info, io.BytesIO(data[name]))
                    if kind == 'extra':
                        arc.addfile(tarfile.TarInfo('extra'))
                with self.assertRaises(ValueError):
                    verify(compress(stream.getvalue()))

    def test_hidden_tar_tail(self):
        raw = gzip.decompress(contract.build(summaries()))
        for tail in (b'\0' * 512, b'hidden'):
            with self.subTest(tail=len(tail)), self.assertRaises(ValueError):
                verify(compress(raw + tail))

    def test_member_digest_mismatch(self):
        data = files()
        data['inventory.json'] = data['inventory.json'].replace(b'1', b'2', 1)
        with self.assertRaises(ValueError):
            verify(compress(contract._tar(data)))

    def test_self_consistent_invalid_member(self):
        for raw in (b'{"nodes":1,"nodes":1}', b'{"raw":"secret"}', b'{}',
                    b'{"nodes":NaN}', b'[' * 2000 + b']' * 2000):
            with self.subTest(size=len(raw)):
                data = files()
                data['inventory.json'] = raw
                data['manifest.json'] = contract._encode(contract._manifest(data))
                with self.assertRaises(ValueError):
                    verify(compress(contract._tar(data)))
