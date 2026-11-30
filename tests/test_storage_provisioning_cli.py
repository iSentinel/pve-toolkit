"""Strict advisory input and no-side-effects CLI tests."""
from dataclasses import asdict
import json
from pathlib import Path
import subprocess
import sys
import unittest

from tools.storage_provisioning import (MAX_INPUT, DeviceEvidence, StorageRequest,
                                       advisory_report)

ROOT = Path(__file__).resolve().parents[1]


class AdvisoryProvisioningCLITests(unittest.TestCase):
    """Untrusted input must never become an authenticated execution plan."""

    def setUp(self):
        self.device = DeviceEvidence('synthetic-id', 'local', ('pve1',), True,
                                     True, False, False, True, True, 'none')
        self.request = StorageRequest('lvm', ('pve1',), False)
        self.data = {'device': asdict(self.device), 'request': asdict(self.request)}

    def report(self):
        return advisory_report(json.dumps(self.data).encode())

    def test_valid_advisory(self):
        result = self.report()
        self.assertEqual(result['workflow'], 'native_local_lvm')
        for flag in ('apply_allowed', 'evidence_authenticated', 'live_preflight_verified'):
            self.assertIs(result[flag], False)

    def test_invalid_fields_and_types(self):
        for key, value in [('identity', []), ('owner', {}), ('kind', []),
                           ('in_use', 0), ('has_signatures', 'false'),
                           ('identity_verified', 1), ('visible_nodes', ['../node'])]:
            original = self.data['device'][key]
            self.data['device'][key] = value
            self.assertEqual(self.report()['reason'], 'invalid_input', key)
            self.data['device'][key] = original
        self.data['request']['storage_type'] = []
        self.assertEqual(self.report()['reason'], 'invalid_input')

    def test_extra_missing_fields(self):
        self.data['device']['unexpected'] = 'secret-value'
        result = self.report()
        self.assertEqual(result['reason'], 'invalid_input')
        self.assertNotIn('secret-value', json.dumps(result))
        del self.data['device']['unexpected']
        del self.data['device']['owner']
        self.assertEqual(self.report()['reason'], 'invalid_input')

    def test_duplicate_json_and_oversize(self):
        for raw in (b'{"device":1,"device":2}', b'x' * (MAX_INPUT + 1),
                    b'\xff', b'[' * 1500 + b']' * 1500):
            self.assertEqual(advisory_report(raw)['reason'], 'invalid_input')

    def test_unknown_evidence_remains_blocked(self):
        self.data['device']['in_use'] = None
        self.assertEqual(self.report()['workflow'], 'blocked')

    def test_cli_success_and_failure(self):
        path = ROOT / 'tools/storage_provisioning.py'
        for raw, code in ((json.dumps(self.data).encode(), 0), (b'{}', 2)):
            result = subprocess.run([sys.executable, '-S', str(path)], input=raw,
                                    capture_output=True, timeout=5)
            self.assertEqual(result.returncode, code, result.stderr)
            self.assertFalse(json.loads(result.stdout)['apply_allowed'])

    def test_cli_rejects_apply_option(self):
        result = subprocess.run([sys.executable, str(ROOT / 'tools/storage_provisioning.py'),
                                 '--apply'], capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 2)
