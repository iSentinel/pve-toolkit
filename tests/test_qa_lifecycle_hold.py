"""Verify held lifecycle acquisition and bounded supplied phase claims."""
import argparse
import hashlib
import importlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
QA = next(ROOT.glob('addons/qa/*/usr/share/pve-toolkit-addon-qa/qualification'))
sys.path.insert(0, str(QA / 'tools'))
LIFE = importlib.import_module('live_rc_lifecycle')
PRE = importlib.import_module('live_rc_preflight')
BATCH = importlib.import_module('live_rc_lifecycle_batch')
SESSION = 'a' * 32
CANDIDATE = 'b' * 64


def records(profile='upgrade'):
    """Construct synthetic claims without reading any host state."""
    return [dict(step, schema='pve-toolkit/lifecycle-claim/1', platform='pve9',
                 index=i, profile=profile, session=SESSION,
                 candidate_sha256=CANDIDATE, outcome='match',
                 observation_sha256='c' * 64)
            for i, step in enumerate(LIFE.plan(profile))]


def encode(rows):
    """Encode synthetic records and independently pass their digests."""
    raw = tuple(json.dumps(row, sort_keys=True, separators=(',', ':')).encode()
                for row in rows)
    return tuple(hashlib.sha256(item).hexdigest() for item in raw), raw


class LifecycleHoldTests(unittest.TestCase):
    """Test pure claims and non-mutating refusal paths."""

    def test_matching_phases_are_held(self):
        for profile in ('upgrade', 'install-remove'):
            with self.subTest(profile=profile):
                result = LIFE.review_sequence(profile, SESSION, CANDIDATE,
                                              *encode(records(profile)))
                self.assertEqual(result['state'], 'phase-claims-match-held')
                self.assertTrue(result['phase_claims_match'])
                for key in ('ok', 'native_verified', 'lifecycle_verified',
                            'publication_allowed'):
                    self.assertIs(result[key], False)
                self.assertNotIn(SESSION, str(result))

    def test_wrong_phase_claims(self):
        for field, value in (('index', False), ('index', 1), ('platform', 'pve8'),
                             ('session', 'd' * 32), ('candidate_sha256', 'd' * 64),
                             ('phase', 'other'), ('expect_suite', 'absent'),
                             ('observation_sha256', 'bad'), ('outcome', True),
                             ('extra', 'data')):
            with self.subTest(field=field, value=value):
                rows = records()
                rows[0][field] = value
                result = LIFE.review_sequence('upgrade', SESSION, CANDIDATE,
                                              *encode(rows))
                self.assertEqual(result['state'], 'invalid-held')

    def test_incomplete_reordered_and_unpinned(self):
        hashes, raw = encode(records())
        cases = [(hashes[:-1], raw[:-1]), (hashes, raw[::-1]),
                 (('f' * 64,) + hashes[1:], raw), (hashes, list(raw))]
        for pins, supplied in cases:
            with self.subTest(case=str(type(supplied))):
                self.assertEqual(LIFE.review_sequence('upgrade', SESSION,
                                 CANDIDATE, pins, supplied)['state'], 'invalid-held')

    def test_invalid_json_and_size(self):
        hashes, raw = encode(records())
        cases = [b'{"a":1,"a":2}', raw[0] + b' ', b'[]',
                 b'x' * (LIFE.MAX_PHASE_RECORD + 1), b'{"a":NaN}', b'\xff']
        for item in cases:
            with self.subTest(size=len(item)):
                pins = (hashlib.sha256(item).hexdigest(),) + hashes[1:]
                self.assertEqual(LIFE.review_sequence('upgrade', SESSION,
                                 CANDIDATE, pins, (item,) + raw[1:])['state'],
                                 'invalid-held')

    def test_adverse_and_unknown(self):
        for outcome in ('adverse', 'unknown'):
            with self.subTest(outcome=outcome):
                rows = records()
                rows[-1]['outcome'] = outcome
                result = LIFE.review_sequence('upgrade', SESSION, CANDIDATE,
                                              *encode(rows))
                self.assertEqual(result['state'], 'phase-adverse-or-unknown-held')
                self.assertFalse(result['phase_claims_match'])

    def test_direct_refusals(self):
        path = Path('/never-read-lifecycle')
        state = {'next_index': 99}
        calls = [(PRE.run, (['arbitrary'],)), (PRE.atomic_write, (path, 'x')),
                 (LIFE.save_state, (path, state)), (LIFE.load_state, (path,)),
                 (LIFE.start, (None,)), (LIFE.capture, (path,)),
                 (LIFE.retry, (path,)), (LIFE.verify, (path,)),
                 (LIFE.repair_failed_advance, (path,)),
                 (LIFE.evidence_issues, (path, state)),
                 (LIFE.capture_step, (path, state, 0, True)),
                 (BATCH.session_status, (path, 'pve9', 2, 'upgrade'))]
        with patch.object(Path, 'open') as read, patch.object(Path, 'mkdir') as mkdir:
            for fn, args in calls:
                with self.subTest(fn=fn.__name__), self.assertRaises(ValueError):
                    fn(*args)
            read.assert_not_called()
            mkdir.assert_not_called()
        self.assertEqual(state, {'next_index': 99})

    def test_cli_no_output_or_workspace(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / 'absent'
            commands = [('live_rc_preflight.py', '--expected-pve-major', '9',
                         '--expected-nodes', '2', '--output', str(target)),
                        ('live_rc_lifecycle.py', 'start', '--directory', str(target),
                         '--profile', 'upgrade', '--expected-pve-major', '9',
                         '--expected-nodes', '2')]
            for command in commands:
                with self.subTest(command=command[0]):
                    proc = subprocess.run([sys.executable, '-B',
                                           str(QA / 'tools' / command[0]),
                                           *command[1:]], capture_output=True,
                                          text=True, timeout=5)
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertFalse(json.loads(proc.stdout)['ok'])
                    self.assertFalse(target.exists())
