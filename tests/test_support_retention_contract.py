"""Check retention claims without touching retained filesystem data."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import support_archive_contract as archive
import support_retention_contract as contract

GENERATION = 'a' * 32


def fixture():
    """Create a synthetic archive and claimed root-only file identity."""
    raw = archive.build({
        'inventory.json': dict.fromkeys(archive.INVENTORY, 0),
        'services.json': dict.fromkeys(archive.SERVICES, 'unknown'),
        'checks.json': dict.fromkeys(archive.CHECKS, 'held'),
    })
    return dict(data=raw, dev=1, ino=2, directory_dev=1, directory_ino=3,
                uid=0, gid=0, mode=0o100600, nlink=1, mtime_ns=4, ctime_ns=5)


def review(before, after, generation=GENERATION, name=None, expected=None):
    """Review synthetic data with separately supplied fixture pins."""
    expected = expected or archive.digest(fixture()['data'])
    if name is None:
        name = f'summary-{GENERATION}-{expected}.tar.gz'
    return contract.review_retained(generation, GENERATION, name, expected,
                                    before, after)


class RetentionTests(unittest.TestCase):
    """Never treat matching claims as authenticated ownership."""

    def test_matching_identity_held(self):
        report = review(fixture(), fixture())
        self.assertEqual(report['state'], 'match-held')
        self.assertTrue(report['observations_match'])
        for key, value in report.items():
            if key.endswith(('_allowed', '_authenticated', '_verified')):
                self.assertIs(value, False)

    def test_generation_and_name(self):
        for kwargs in ({'generation': 'b' * 32}, {'name': '../summary.tar.gz'},
                       {'name': 'summary.tar.gz'}):
            with self.subTest(kwargs=kwargs):
                self.assertEqual(review(fixture(), fixture(), **kwargs)['state'],
                                 'foreign-held')

    def test_changed_identity(self):
        for key in ('dev', 'ino', 'directory_dev', 'directory_ino',
                    'mtime_ns', 'ctime_ns'):
            with self.subTest(key=key):
                after = fixture()
                after[key] += 1
                self.assertEqual(review(fixture(), after)['state'], 'changed-held')

    def test_invalid_observation(self):
        for key, value in (('mode', 0o120600), ('mode', 0o100644), ('uid', 1),
                           ('gid', 1), ('nlink', 2), ('ino', True), ('data', b'')):
            with self.subTest(key=key):
                after = fixture()
                after[key] = value
                self.assertEqual(review(fixture(), after)['state'], 'unknown-held')
        self.assertEqual(review(fixture(), None)['state'], 'unknown-held')

    def test_foreign_and_invalid_content(self):
        before = fixture()
        before['data'] = b'not a support archive'
        self.assertEqual(review(before, before)['state'], 'foreign-held')
        expected = archive.digest(before['data'])
        self.assertEqual(review(before, before, expected=expected)['state'],
                         'invalid-held')

    def test_invalid_pins(self):
        for generation, expected in (('x' * 32, 'a' * 64), (GENERATION, 'a')):
            with self.subTest(generation=generation), self.assertRaises(ValueError):
                review(fixture(), fixture(), generation=generation, expected=expected)
