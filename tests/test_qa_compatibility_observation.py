"""Exercise one shared compatibility/checklist budget with synthetic packages."""
import hashlib
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from test_qa_migration_boundary import QA
from test_qa_native_acquisition import readiness, support


class CompatibilityObservationTests(unittest.TestCase):
    """Never invoke native package or manager commands in this fixture."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / 'manifests/pve9.json'
        self.path.parent.mkdir()
        self.path.write_bytes((QA / 'qualification/manifests/pve9.json').read_bytes())
        self.runner = self.root / 'tools/pve_toolkit_suite_final_qualification.py'
        self.runner.parent.mkdir()
        self.runner.write_bytes(b'synthetic runner\n')
        self.manifest = json.loads(self.path.read_bytes())
        self.wanted = readiness.package_matrix(self.manifest)
        self.installed = {name: ('install ok installed', version)
                          for name, version in self.wanted.items()}
        self.addCleanup(patch.stopall)
        patch.object(support, 'MANIFEST_ROOT', self.path.parent).start()
        patch.object(support, 'QUALIFICATION_ROOT', self.root).start()
        self.manager = patch.object(support, 'pve_major', return_value=9).start()

    def observe(self):
        """Use a short shared deadline for the disposable fixture."""
        return support._compatibility_observation(time.monotonic() + 5)

    def test_matching_observations_are_held(self):
        with patch.object(readiness, 'observe_packages',
                          return_value=self.installed) as query:
            meta, manifest, installed = self.observe()
        self.assertTrue(meta['observation_matched'])
        self.assertFalse(meta['ok'])
        self.assertFalse(meta['provenance_verified'])
        self.assertEqual(meta['manifest_sha256'], hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.assertEqual(meta['runner_sha256'], hashlib.sha256(self.runner.read_bytes()).hexdigest())
        self.assertEqual(manifest, self.manifest)
        self.assertEqual(installed, self.installed)
        self.assertEqual(query.call_count, 2)
        self.assertEqual(query.call_args_list[0], query.call_args_list[1])
        self.assertEqual(query.call_args.args[1], self.manager.call_args.args[0])

    def test_package_change_refuses_entire_observation(self):
        changed = dict(self.installed)
        changed[support.CORE_PACKAGE] = ('install ok installed', '0.2.0')
        with patch.object(readiness, 'observe_packages',
                          side_effect=[self.installed, changed]):
            meta, manifest, installed = self.observe()
        self.assertFalse(meta['observation_matched'])
        self.assertNotIn('manifest_sha256', meta)
        self.assertEqual((manifest, installed), ({}, {}))

    def test_identical_manifest_replacement_is_not_same_identity(self):
        def query(*args):
            """Replace manifest during the second package query."""
            if calls:
                other = self.path.with_suffix('.tmp')
                other.write_bytes(self.path.read_bytes())
                other.replace(self.path)
            calls.append(args)
            return self.installed

        calls = []
        with patch.object(readiness, 'observe_packages', side_effect=query):
            meta, manifest, installed = self.observe()
        self.assertFalse(meta['observation_matched'])
        self.assertEqual((manifest, installed), ({}, {}))

    def test_runner_replacement_is_refused(self):
        def measure(*args):
            """Replace exact runner bytes during payload measurement."""
            other = self.runner.with_suffix('.tmp')
            other.write_bytes(self.runner.read_bytes())
            other.replace(self.runner)
            return 'a' * 64

        with patch.object(readiness, 'observe_packages', return_value=self.installed), \
                patch.object(support, 'tree_sha256', side_effect=measure):
            meta, manifest, installed = self.observe()
        self.assertFalse(meta['observation_matched'])
        self.assertEqual((manifest, installed), ({}, {}))

    def test_expired_budget_never_queries_manager_or_packages(self):
        with patch.object(readiness, 'observe_packages') as query:
            meta, _, _ = support._compatibility_observation(time.monotonic() - 1)
        self.assertFalse(meta['observation_matched'])
        self.manager.assert_not_called()
        query.assert_not_called()

    def test_prerequisite_uses_same_budget_and_redacted_metadata(self):
        with patch.object(readiness, 'observe_packages', return_value=self.installed), \
                patch.object(support, '_compatibility_observation',
                             wraps=support._compatibility_observation) as acquire, \
                patch.object(readiness, 'inspect_local', return_value={'ok': True}) as inspect:
            self.assertEqual(support.inspect_prerequisites(), {'ok': True})
        meta, manifest = inspect.call_args.args
        self.assertEqual(inspect.call_args.kwargs['deadline'], acquire.call_args.args[0])
        self.assertEqual(inspect.call_args.kwargs['installed'], self.installed)
        self.assertEqual(manifest, self.manifest)
        self.assertEqual(set(meta), {'ok', 'provenance_verified', 'observation_matched', 'errors'})

    def test_checklist_does_not_reacquire_supplied_packages(self):
        with patch.object(readiness, 'observe_packages') as query, \
                patch.object(readiness.shutil, 'which', return_value=None), \
                patch.object(readiness, 'probe', side_effect=[
                    [{'node': 'pve', 'status': 'online'}], [{'vmid': 100}], [],
                    [{'node': 'pve', 'status': 'online'}]]):
            result = readiness.inspect_local({'ok': False}, self.manifest,
                                             installed=self.installed)
        query.assert_not_called()
        self.assertFalse(result['qualification_pass'])
        self.assertEqual(sum(row['category'] == 'Packages' for row in result['checks']), 6)

    def test_late_prerequisite_result_is_withheld(self):
        meta = {'observation_matched': False, 'errors': []}
        with patch.object(support, '_compatibility_observation', return_value=(meta, {}, {})), \
                patch.object(readiness, 'inspect_local', return_value={'ok': True}), \
                patch.object(support.time, 'monotonic', side_effect=[100, 146]):
            with self.assertRaisesRegex(RuntimeError, 'deadline exceeded'):
                support.inspect_prerequisites()

    def test_consistent_mismatch_is_not_package_readiness(self):
        changed = dict(self.installed)
        changed[support.CORE_PACKAGE] = ('install ok installed', '0.2.0')
        with patch.object(readiness, 'observe_packages', return_value=changed):
            meta, _, installed = self.observe()
        self.assertTrue(meta['observation_matched'])
        self.assertFalse(meta['ok'])
        self.assertIn('Suite package state or version mismatch', meta['errors'])
        self.assertEqual(installed, changed)

    def test_direct_preview_redacts_raw_errors_and_positive_authority(self):
        result = readiness.compatibility_preview({
            'ok': True, 'provenance_verified': True, 'observation_matched': True,
            'errors': ['private error'], 'manifest_sha256': 'private hash'})
        self.assertFalse(result['ok'])
        self.assertFalse(result['provenance_verified'])
        self.assertNotIn('private', json.dumps(result))
