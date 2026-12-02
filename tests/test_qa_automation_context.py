"""Test held direct automation and bounded diagnostic context in local fixtures."""
import importlib
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from test_qa_signed_evidence import C, B, policy, Ed25519PrivateKey

A = importlib.import_module('pve_toolkit_qa_automation')
X = importlib.import_module('qa_context')


class ControllerBoundaryTests(unittest.TestCase):
    """Direct calls cannot acquire credentials, send requests or mutate state."""

    def test_controller_methods_refuse_before_effects(self):
        controller = object.__new__(A.Controller)
        state = {'phase': 'complete'}
        calls = [lambda: A.Controller('a'*32, {}, 'qa@pve', clock=Mock()),
                 controller.initialize, controller.read,
                 lambda: controller.write(state),
                 lambda: controller.blocked(state, 'reason', 'detail'),
                 lambda: controller.resume(browser='ref'),
                 lambda: controller.attach_browser('ref'), controller.tick,
                 controller.cancel, lambda: controller.submit_params(state),
                 lambda: controller.matching({}, state, 'node'),
                 lambda: controller.exact_job({}, state, 'node')]
        with patch('os.open') as opened, patch.object(Path, 'mkdir') as mkdir, \
                patch.object(subprocess, 'run') as run:
            for call in calls:
                with self.subTest(call=call), self.assertRaises(PermissionError):
                    call()
        for operation in (opened, mkdir, run):
            operation.assert_not_called()
        self.assertEqual(state, {'phase': 'complete'})

    def test_transports_and_storage_refuse(self):
        http = object.__new__(A.HTTPBackend)
        calls = [lambda: A.HTTPBackend('https://example.invalid', 'token', 'qa@pve', 'ca'),
                 lambda: http.call('node', 'start'),
                 lambda: A.Backend().call('node', 'status'),
                 lambda: A.Backend().call('node', 'start'),
                 lambda: A.private_directory(Path('/never'), create=True),
                 lambda: A.save(Path('/never'), {}), lambda: A.lock(Path('/never'))]
        with patch('os.open') as opened, patch('urllib.request.urlopen') as net, \
                patch('ssl.create_default_context') as tls, patch.object(subprocess, 'run') as run:
            for call in calls:
                with self.subTest(call=call), self.assertRaises(PermissionError):
                    call()
        for operation in (opened, net, tls, run):
            operation.assert_not_called()


class ContextTests(unittest.TestCase):
    """Observe local policy claims without asserting authority or completeness."""

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        root = Path(work.name)
        self.policies = root / 'policies'
        self.store = root / 'evidence'
        self.policies.mkdir()
        self.store.mkdir()
        for module, field, path in ((C, 'POLICY_DIR', self.policies),
                                    (B, 'STORE', self.store)):
            patcher = patch.object(module, field, path)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.policy = policy(Ed25519PrivateKey.generate())
        self.policy['issued_at'] = 1000
        self.policy['expires_at'] = 2000
        self.meta = self.policy['provenance']
        self.pid = self.policy['policy_id']
        (self.policies / (self.pid + '.json')).write_bytes(C.canonical(self.policy))
        clock = patch.object(C.time, 'time', return_value=1200)
        clock.start()
        self.addCleanup(clock.stop)

    def inspect(self, **kwargs):
        return X.inspect('qa@pve', self.meta, **kwargs)

    def test_claim_projection_remains_held(self):
        result = self.inspect(policy_id=self.pid)
        self.assertEqual(result['catalog_state'], 'observed-held')
        self.assertEqual(result['policies'][0]['id'], self.pid)
        for key in ('authority_verified', 'evidence_verified', 'launch_authorized',
                    'publication_allowed', 'catalog_complete_verified'):
            self.assertIs(result[key], False)
        self.assertNotIn('vmids', result)
        self.assertNotIn('allowed_operations', result)
        self.assertEqual(X.inspect('other@pve', self.meta)['policies'], [])

    def test_signature_match_does_not_grant_authority(self):
        with patch.object(B, 'verify_signed', return_value={'verified': True}):
            result = self.inspect(policy_id=self.pid, reference='d'*64,
                                  campaign='b'*32, round_id='c'*32)
        self.assertTrue(result['signature_bytes_match'])
        self.assertFalse(result['evidence_verified'])
        self.assertFalse(result['authority_verified'])
        self.assertFalse(result['launch_authorized'])
        self.assertNotIn('evidence', result)

    def test_catalog_limit_never_returns_partial_rows(self):
        with patch.object(X, 'LIMIT', 1):
            (self.policies / 'extra').touch()
            result = self.inspect()
        self.assertEqual(result['catalog_state'], 'unavailable')
        self.assertEqual(result['policies'], [])

    def test_catalog_change_refuses(self):
        original = C.read_policy
        def changing(*args, **kwargs):
            result = original(*args, **kwargs)
            (self.policies / 'new').touch()
            return result
        with patch.object(C, 'read_policy', side_effect=changing):
            result = self.inspect()
        self.assertEqual(result['catalog_state'], 'unavailable')
        self.assertEqual(result['policies'], [])

    def test_missing_or_symlink_catalog_unavailable(self):
        for path in (self.store / 'missing', self.store / 'link'):
            with self.subTest(path=path.name):
                if path.name == 'link':
                    path.symlink_to(self.policies, target_is_directory=True)
                with patch.object(C, 'POLICY_DIR', path):
                    self.assertEqual(self.inspect()['catalog_state'], 'unavailable')

    def test_missing_build_identity_never_reads_catalog(self):
        with patch.object(X, 'policies') as scan:
            result = X.inspect('qa@pve', {})
        scan.assert_not_called()
        self.assertFalse(result['launch_authorized'])
