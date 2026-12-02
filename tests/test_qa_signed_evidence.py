"""Exercise signed claims and bounded acquisition with synthetic local files."""
import hashlib
import importlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[1]
QA = next(ROOT.glob('addons/qa/*/usr/share/pve-toolkit-addon-qa/qualification'))
sys.path.insert(0, str(QA / 'tools'))
C = importlib.import_module('qa_automation_contract')
B = importlib.import_module('qa_browser_evidence')


def policy(key):
    """Create a synthetic structurally valid policy, not owner approval."""
    pub = key.public_key().public_bytes(serialization.Encoding.Raw,
                                       serialization.PublicFormat.Raw).hex()
    return dict(schema=C.POLICY_SCHEMA, policy_id='a'*32, platform='pve9',
                qualification_mode='strict', nodes=['node1'], actors=['qa@pve'],
                issued_at=1000, expires_at=2000, allowed_operations=['observe'],
                resources=dict(vmids=[100], vm_uuids={'100': '00000000-0000-0000-0000-000000000001'},
                               max_total_gib=1, timesync_vmids=[], timesync_modes={},
                               virtual_nvme_vmid=None, storages=['lab'],
                               lab_tag='pve-toolkit-qa-disposable', pf_pcis=[], nics=[], wwids=[]),
                limits=dict(max_rounds=1, timeout_seconds=60, poll_seconds=5, max_unchanged=1),
                provenance={k: 'a'*64 if k.endswith('sha256') else 'pve9' if k == 'flavor' else '0.1.0'
                            for k in C.PROVENANCE},
                trust={'browser_keys': {'test': pub}, 'prepared_keys': {'test': pub}},
                faults={'enabled': False}, lifecycle=False, publish=False,
                external_interlock_required=True)


class SignedEvidenceTests(unittest.TestCase):
    """Verify real Ed25519 math and local filesystem refusal cases."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Path(self.tmp.name)
        self.key = Ed25519PrivateKey.generate()
        self.policy = policy(self.key)
        patcher = patch.object(B, 'STORE', self.store)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.args = dict(kind='browser', campaign='b'*32, round_id='c'*32, now=1200)

    def stage(self, **updates):
        """Stage one signed synthetic report and its small PNG header fixture."""
        raw = b'\x89PNG\r\n\x1a\nsynthetic'
        kind = updates.get('kind', 'browser')
        assertions = B.BROWSER_ASSERTIONS if kind == 'browser' else B.PREPARED_ASSERTIONS
        body = dict(schema='pve-toolkit/qa-evidence/2', kind=kind, key_id='test',
                    campaign='b'*32, round='c'*32, policy_sha256=C.digest(self.policy),
                    provenance=self.policy['provenance'], nodes=self.policy['nodes'],
                    created_at=1100, expires_at=1500, realm='live-pve',
                    assertions=dict.fromkeys(assertions, True),
                    artifacts=[dict(path='screens/one.png', sha256=hashlib.sha256(raw).hexdigest())])
        if kind == 'prepared':
            body.update(action_id='d'*64, outcome='verified', restored=True)
        body.update(updates)
        reference = C.digest(body)
        directory = self.store / reference
        directory.mkdir()
        (directory / 'screens').mkdir()
        (directory / 'screens/one.png').write_bytes(raw)
        (directory / 'report.json').write_bytes(C.canonical(dict(body, signature=self.key.sign(C.canonical(body)).hex())))
        return reference, directory

    def verify(self, reference, **changes):
        return B.verify_signed(reference, self.policy, **(self.args | changes))

    def test_real_signature_is_held(self):
        ref, _ = self.stage()
        proof = self.verify(ref)
        self.assertTrue(proof['verified'])
        for field in ('native_verified', 'policy_authority_verified', 'execution_allowed', 'publication_allowed'):
            self.assertIs(proof[field], False)
        ref, _ = self.stage(kind='prepared')
        self.assertTrue(self.verify(ref, kind='prepared', action_id='d'*64)['verified'])

    def test_scope_and_time_refuse_before_io(self):
        with patch.object(B, 'secure_bytes') as read:
            for changes in ({'kind': 'other'}, {'kind': 'prepared'}, {'campaign': 123},
                            {'now': float('nan')}, {'now': True}, {'now': -1},
                            {'admitted_at': True}, {'admitted_at': 1201},
                            {'action_id': 'd'*64}):
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    self.verify('e'*64, **changes)
            read.assert_not_called()

    def test_signed_scope_and_validity(self):
        for changes in ({'created_at': 999}, {'expires_at': 1200}, {'expires_at': 2001},
                        {'nodes': ['other']}, {'key_id': []}, {'assertions': {}},
                        {'realm': 'mock'}, {'policy_sha256': 'f'*64}):
            with self.subTest(changes=changes):
                ref, _ = self.stage(**changes)
                with self.assertRaises(ValueError):
                    self.verify(ref)

    def test_signature_tamper(self):
        ref, directory = self.stage()
        report = directory / 'report.json'
        data = json.loads(report.read_bytes())
        data['signature'] = '0'*128
        report.write_bytes(C.canonical(data))
        with self.assertRaises(InvalidSignature):
            self.verify(ref)

    def test_artifact_paths_and_budget(self):
        ref, directory = self.stage()
        with patch.object(B, 'ARTIFACT_LIMIT', 8):
            with self.assertRaises(ValueError):
                self.verify(ref)
        artifact = directory / 'screens/one.png'
        artifact.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.verify(ref)
        for name in ('../outside', '/absolute', 'screens//one.png', '.', 'report.json'):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    B._artifact_path({'path': name, 'sha256': 'a'*64}, set())

    def test_unsafe_entries(self):
        import os
        path = self.store / 'report.json'
        other = self.store / 'other'
        other.write_bytes(b'{}')
        for make in (lambda: path.symlink_to(other), lambda: os.link(other, path),
                     lambda: os.mkfifo(path)):
            make()
            with self.assertRaises((OSError, ValueError)):
                C.secure_json(path)
            path.unlink()
        folder = self.store / 'linked'
        folder.symlink_to(self.store, target_is_directory=True)
        with self.assertRaises((ValueError, OSError)):
            C.secure_json(folder / 'other')

    def test_report_replacement_with_same_bytes(self):
        ref, directory = self.stage()
        actual = B.secure_bytes
        report = directory / 'report.json'
        def read(path, limit):
            result = actual(path, limit)
            if path.suffix == '.png':
                replacement = directory / 'replacement'
                replacement.write_bytes(report.read_bytes())
                replacement.replace(report)
            return result
        with patch.object(B, 'secure_bytes', side_effect=read):
            with self.assertRaisesRegex(ValueError, 'report changed'):
                self.verify(ref)

    def test_strict_json_and_permissions(self):
        path = self.store / 'json'
        for raw in (b'{"x":1,"x":2}', b'{"x":NaN}', b'[]', b'\xff'):
            with self.subTest(raw=raw):
                path.write_bytes(raw)
                with self.assertRaises(ValueError):
                    C.secure_json(path)
        path.write_bytes(b'{}')
        path.chmod(0o644)
        with self.assertRaises(ValueError):
            C.secure_json(path, secret=True)
        path.chmod(0o600)
        self.assertEqual(C.secure_json(path, secret=True), {})
        with self.assertRaises(ValueError):
            C.secure_json(path, limit=1)

    def test_artifact_replacement_after_read(self):
        ref, directory = self.stage()
        actual = B.secure_bytes
        report = directory / 'report.json'
        artifact = directory / 'screens/one.png'
        calls = []
        def read(path, limit):
            result = actual(path, limit)
            if path == report:
                calls.append(path)
                if len(calls) == 2:
                    replacement = artifact.with_suffix('.tmp')
                    replacement.write_bytes(artifact.read_bytes())
                    replacement.replace(artifact)
            return result
        with patch.object(B, 'secure_bytes', side_effect=read):
            with self.assertRaisesRegex(ValueError, 'artifact changed'):
                self.verify(ref)

    def test_malformed_policy_refuses_before_io(self):
        for changes in ({'faults': {'enabled': 0}}, {'policy_id': int('1'*32)},
                        {'trust': {'browser_keys': {}, 'prepared_keys': []}},
                        {'qualification_mode': []}):
            with self.subTest(changes=changes):
                policy = self.policy | changes
                with patch.object(B, 'secure_bytes') as read:
                    with self.assertRaises(ValueError):
                        B.verify_signed('e'*64, policy, **self.args)
                    read.assert_not_called()
        with self.assertRaises(ValueError):
            C.decode_json(b'{"number":1e999}')
