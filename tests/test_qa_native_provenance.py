"""Test held provenance composition with ephemeral Ed25519 key pairs."""
import copy
import sys
import unittest
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import qa_native_provenance as p
import qa_native_lab_plan as plan
from qa_disposable_contract import canonical, digest
from test_qa_native_preflight import fixture, pinned


class ProvenanceTests(unittest.TestCase):
    """A matching cryptographic claim must never enable a native action."""

    def setUp(self):
        row, identity = fixture()
        artifacts = {'bin/python': b'interpreter', 'lib/dep.py': b'dependency',
                     'runner.py': b'runner'}
        row['pins']['runner_sha256'] = digest(artifacts['runner.py'])
        preflight_raw, pins = pinned(row)
        plan_raw = canonical(dict(schema=plan.SCHEMA, scope=plan.SCOPE,
                                  pins=pins, platform='pve9.3-debian13',
                                  limits=plan.LIMITS, cases=list(plan.CASES),
                                  max_attempts=1, stop_on_unknown=True))
        self.private = {r: Ed25519PrivateKey.generate() for r in p.ROLES}
        keys = {r: k.public_key().public_bytes(serialization.Encoding.Raw,
                 serialization.PublicFormat.Raw) for r, k in self.private.items()}
        interpreter = digest(artifacts['bin/python'])
        self.args = dict(external=dict(plan_sha256=digest(plan_raw),
                         policy_sha256='e'*64, challenge='f'*64),
                         key_pins={r: digest(k) for r, k in keys.items()}, keys=keys,
                         plan_raw=plan_raw, preflight_raw=preflight_raw,
                         pins=pins, identity=identity,
                         interpreter_sha256=interpreter, artifacts=artifacts)
        self.row = dict(schema=p.SCHEMA, pins=copy.deepcopy(pins),
                        identity=copy.deepcopy(identity),
                        interpreter_sha256=interpreter,
                        **self.args['external'], files=[
                            dict(path=path, role=role, bytes=len(artifacts[path]),
                                 sha256=digest(artifacts[path]))
                            for path, role in zip(artifacts,
                                 ('interpreter', 'dependency', 'runner'))])

    def check(self, state='signed-supplied-claims-match-held', *, resign=True):
        raw = canonical(self.row)
        self.args['external']['manifest_sha256'] = digest(raw)
        if resign:
            self.args['signatures'] = {r: k.sign(p.signed_message(raw, r))
                                       for r, k in self.private.items()}
        result = p.review(raw, **self.args)
        self.assertEqual(result['state'], state)
        for name, value in result.items():
            if name.endswith(('_verified', '_allowed', '_checked')):
                self.assertIs(value, False)

    def test_match(self):
        self.check()

    def test_missing_extra_dependency(self):
        for change in ('missing', 'extra'):
            with self.subTest(change=change):
                original = dict(self.args['artifacts'])
                if change == 'missing':
                    self.args['artifacts'].pop('lib/dep.py')
                else:
                    self.args['artifacts']['extra.py'] = b'extra'
                self.check('inventory-mismatch-held')
                self.args['artifacts'] = original

    def test_changed_bytes(self):
        for path in self.args['artifacts']:
            with self.subTest(path=path):
                old = self.args['artifacts'][path]
                self.args['artifacts'][path] = b'x' * len(old)
                self.check('inventory-mismatch-held')
                self.args['artifacts'][path] = old

    def test_path_and_role(self):
        original = copy.deepcopy(self.row['files'])
        for key, value in (('path', '../dep'), ('path', '/dep'),
                           ('path', 'bin//python'), ('role', 'runner'),
                           ('bytes', True), ('bytes', p.MAX_BYTES + 1)):
            with self.subTest(key=key, value=value):
                self.row['files'][0][key] = value
                self.check('inventory-mismatch-held')
                self.row['files'] = copy.deepcopy(original)

    def test_reorder_duplicate(self):
        original = copy.deepcopy(self.row['files'])
        self.row['files'].reverse()
        self.check('inventory-mismatch-held')
        self.row['files'] = original + [original[0]]
        self.check('inventory-mismatch-held')

    def test_prefix_alias(self):
        self.args['artifacts']['bin'] = b'dep'
        self.row['files'].insert(0, dict(path='bin', role='dependency',
                                bytes=3, sha256=digest(b'dep')))
        self.check('inventory-mismatch-held')

    def test_external_binding(self):
        for key in ('policy_sha256', 'challenge', 'interpreter_sha256'):
            with self.subTest(key=key):
                old = self.row[key]
                self.row[key] = '0'*64
                self.check('invalid-manifest-held')
                self.row[key] = old

    def test_scope_identity(self):
        for key in self.args['identity']:
            with self.subTest(key=key):
                old = self.row['identity'][key]
                self.row['identity'][key] = '0'*len(old)
                self.check('invalid-manifest-held')
                self.row['identity'][key] = old

    def test_plan_preflight(self):
        for key in ('plan_raw', 'preflight_raw'):
            with self.subTest(key=key):
                old = self.args[key]
                self.args[key] = b'{}'
                self.check('invalid-preflight-or-plan-held')
                self.args[key] = old

    def test_signatures(self):
        self.check()
        signatures = self.args['signatures']
        self.args['signatures'] = dict(operator=signatures['reviewer'],
                                       reviewer=signatures['operator'])
        self.check('signature-mismatch-held', resign=False)
        self.args['signatures'] = dict(signatures, operator=b'0'*64)
        self.check('signature-mismatch-held', resign=False)

    def test_same_key_pins(self):
        self.args['key_pins']['reviewer'] = self.args['key_pins']['operator']
        self.check('invalid-external-pins-held')

    def test_manifest_tamper(self):
        self.check()
        raw = canonical(self.row) + b' '
        self.args['external']['manifest_sha256'] = digest(raw)
        self.assertEqual(p.review(raw, **self.args)['state'],
                         'invalid-provenance-held')
