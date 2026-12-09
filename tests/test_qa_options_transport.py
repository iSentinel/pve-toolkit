"""Offline transport tests with immutable source files and inert mutations."""
import base64
import gzip
import json
import unittest
from zlib import error as zlib_error
from pathlib import Path

from tools.qa_options_transport import MAX_PLAIN, decode, digest, verify

DOCS = Path(__file__).resolve().parents[1] / 'docs'
PREFIX = 'QA_NATIVE_LAB_'
NAMES = {
    'raw': 'GRAPHICAL_DISK_OPTIONS_OBSERVATION_PLAN_V1.json',
    'src': 'GRAPHICAL_DISK_OPTIONS_RUNNER_V1.py.txt',
    'test': 'GRAPHICAL_DISK_OPTIONS_RUNNER_V1_TEST.py.txt',
    'obs': 'TERMINAL_INSTALLER_ENTRY_OBSERVATION_V1.json',
    'sig': 'ISO_SIGNATURE_RESULT_V1.json',
    'eula_obs': 'EULA_DISK_PAGE_OBSERVATION_V1.json',
    'graph_obs': 'GRAPHICAL_READINESS_OBSERVATION_V1.json',
    'held_review': 'GRAPHICAL_EULA_INTERACTION_REVIEW_V1.json',
    'click_obs': 'GRAPHICAL_EULA_CLICK_DELIVERY_OBSERVATION_V1.json',
    'split_obs': 'GRAPHICAL_SPLIT_CLICK_OBSERVATION_V2.json',
    'options_review': 'GRAPHICAL_DISK_OPTIONS_REVIEW_V1.json',
}
DATA = {key: (DOCS / (PREFIX + name)).read_bytes().decode('utf-8')
        for key, name in NAMES.items()}


def pack(plain: bytes) -> bytes:
    """Create a canonical transport envelope for tests."""
    return base64.b64encode(gzip.compress(plain, mtime=0)) + b'\n'


def encode(data: dict) -> bytes:
    """Create synthetic transport from exact or mutated fields."""
    return pack(json.dumps(data, sort_keys=True).encode())


class TestOptionsTransport(unittest.TestCase):
    """Exercise strict held validation without any guest actions."""

    def reject(self, raw: bytes) -> None:
        with self.assertRaises((ValueError, zlib_error)):
            verify(raw, digest(raw))

    def test_exact_fields(self):
        raw = encode(DATA)
        out = verify(raw, digest(raw))
        self.assertEqual(out['input_count'], 11)
        self.assertFalse(out['execution_allowed'])
        self.assertFalse(out['approval_consumed'])

    def test_wrong_transport_hash(self):
        with self.assertRaises(ValueError):
            verify(encode(DATA), '0' * 64)

    def test_mutate_each_input(self):
        for key in DATA:
            with self.subTest(key=key):
                self.reject(encode({**DATA, key: DATA[key] + ' '}))

    def test_extra_authority(self):
        self.reject(encode({**DATA, 'owner_approved': 'true'}))

    def test_missing_field(self):
        self.reject(encode({k: v for k, v in DATA.items() if k != 'test'}))

    def test_wrong_type(self):
        self.reject(encode({**DATA, 'src': []}))

    def test_duplicate(self):
        self.reject(pack(b'{"raw":"a","raw":"b"}'))

    def test_noncanonical(self):
        self.reject(encode(DATA)[:-1])
        self.reject(b'!\n')

    def test_truncated_gzip(self):
        raw = base64.b64decode(encode(DATA))[:-5]
        self.reject(base64.b64encode(raw) + b'\n')

    def test_multiple_members(self):
        raw = base64.b64decode(encode(DATA)) + gzip.compress(b'{}')
        self.reject(base64.b64encode(raw) + b'\n')

    def test_trailing_data(self):
        raw = base64.b64decode(encode(DATA)) + b'extra'
        self.reject(base64.b64encode(raw) + b'\n')

    def test_inflation_limit(self):
        self.reject(pack(b'x' * (MAX_PLAIN + 1)))

    def test_encoded_limit(self):
        self.reject(b'A' * 65536 + b'\n')

    def test_invalid_utf8(self):
        self.reject(pack(b'\xff'))

    def test_decode_round_trip(self):
        raw = encode(DATA)
        self.assertEqual(decode(raw, digest(raw)),
                         {k: v.encode() for k, v in DATA.items()})
