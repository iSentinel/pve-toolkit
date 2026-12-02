"""Test bounded QA package and VM metadata without native PVE calls."""
import copy
import json
import sys
import time
import unittest
from unittest.mock import patch

from test_qa_migration_boundary import QA, READINESS as readiness


class MetadataReadinessTests(unittest.TestCase):
    """Use a fixed package manifest and synthetic inventory responses."""

    def setUp(self):
        self.manifest = json.loads(
            (QA / 'qualification/manifests/pve9.json').read_text())
        self.wanted = readiness.package_matrix(self.manifest)
        self.raw = ''.join(
            f'{name}\tinstall ok installed\t{version}\n'
            for name, version in sorted(self.wanted.items())).encode()

    def test_exact_package_scope(self):
        self.assertEqual(set(self.wanted), readiness.PACKAGE_NAMES)
        for field, value in [('qa_package', None),
                             ('core_package', '-W_1_all.deb'),
                             ('core_package', self.manifest['qa_package']),
                             ('core_package', 'pve-toolkit-core_1_amd64.deb'),
                             ('modules', {'foreign': {}})]:
            with self.subTest(field=field, value=value):
                manifest = copy.deepcopy(self.manifest)
                manifest[field] = value
                with self.assertRaises(ValueError):
                    readiness.package_matrix(manifest)

    def test_module_package_mismatch(self):
        self.manifest['modules']['sriov']['package'] = 'foreign'
        with self.assertRaises(ValueError):
            readiness.package_matrix(self.manifest)

    def test_complete_inventory(self):
        result = readiness.parse_packages(self.raw, self.wanted)
        self.assertEqual(set(result), set(self.wanted))
        self.assertTrue(all(v[0] == 'install ok installed'
                            for v in result.values()))

    def test_invalid_inventory(self):
        first = self.raw.splitlines(keepends=True)[0]
        for raw in (self.raw + first, self.raw[len(first):],
                    self.raw[:-1], self.raw + b'foreign\tinstall ok installed\t1\n',
                    self.raw.replace(b'install ok installed', b'secret'),
                    self.raw.replace(b'\t0.1.0', b'\t\xff'),
                    self.raw.replace(b'pve-toolkit-core\t', b'pve-toolkit-core:amd64\t'),
                    self.raw + b'\n' * readiness.PACKAGE_OUTPUT):
            with self.subTest(raw=raw[:40]), self.assertRaises(ValueError):
                readiness.parse_packages(raw, self.wanted)

    def test_query_exact_argv_and_budget(self):
        deadline = time.monotonic() + 45
        with patch.object(readiness, '_capture_probe', return_value=self.raw) as capture:
            readiness.observe_packages(self.wanted, deadline)
        argv, actual_deadline, limit = capture.call_args.args
        self.assertEqual(argv, ['dpkg-query', '-W', readiness.PACKAGE_FORMAT,
                                *sorted(self.wanted)])
        self.assertLess(actual_deadline, deadline)
        self.assertEqual(limit, 16384)

    def test_invalid_scope_and_error_redaction(self):
        with patch.object(readiness, '_capture_probe', side_effect=OSError('private')) as capture:
            with self.assertRaises(ValueError):
                readiness.observe_packages({'-W': '1'}, time.monotonic() + 5)
            capture.assert_not_called()
            with self.assertRaisesRegex(RuntimeError, '^Package inventory unavailable or invalid$'):
                readiness.observe_packages(self.wanted, time.monotonic() + 5)

    def test_real_child_metadata_overflow_and_nonzero(self):
        for code in ('print("x" * 20000)', 'print("partial"); raise SystemExit(1)'):
            with self.subTest(code=code), self.assertRaises(ValueError):
                readiness._capture_probe([sys.executable, '-c', code],
                                         time.monotonic() + 5, 16384)

    def test_vm_count_strict(self):
        self.assertEqual(readiness.non_template_count([
            {'vmid': 100}, {'vmid': 101, 'template': 1},
            {'vmid': 102, 'template': False}]), 2)
        for rows in ([{}], [{'vmid': True}], [{'vmid': '100'}],
                     [{'vmid': 100, 'template': '0'}],
                     [{'vmid': 100, 'template': 2}],
                     [{'vmid': 100}, {'vmid': 100}], [{}] * 4097):
            with self.subTest(rows=rows[:2]), self.assertRaises(ValueError):
                readiness.non_template_count(rows)

    def test_checklist_never_admits_vm_and_pending_package(self):
        installed = readiness.parse_packages(self.raw, self.wanted)
        installed['pve-toolkit-core'] = ('install ok triggers-pending',
                                         self.wanted['pve-toolkit-core'])
        with patch.object(readiness, 'observe_packages', return_value=installed), \
                patch.object(readiness.shutil, 'which', return_value=None), \
                patch.object(readiness, 'probe', side_effect=[
                    [{'node': 'pve', 'status': 'online'}], [{'vmid': 100}], [],
                    [{'node': 'pve', 'status': 'online'}]]):
            result = readiness.inspect_local({'ok': True}, self.manifest)
        self.assertFalse(result['qualification_pass'])
        self.assertIsNone(result['observed']['vm_candidates'])
        self.assertEqual(result['observed']['non_template_vms'], 1)
        self.assertFalse(result['observed']['disposable_vms_verified'])
        checks = {row['requirement']: row['state'] for row in result['checks']}
        self.assertEqual(checks['Disposable test VM candidates'], 'Unknown')
        self.assertEqual(checks['pve-toolkit-core'], 'Action required')

    def test_cluster_status_strict(self):
        self.assertEqual(readiness.cluster_snapshot([
            {'node': 'a', 'status': 'online'},
            {'node': 'b', 'status': 'offline', 'online': 0}]),
            {'a': 'online', 'b': 'offline'})
        for rows in ([], [{'node': 'a', 'online': 1}],
                     [{'node': 'a', 'status': 'online', 'online': '0'}],
                     [{'node': 'a', 'status': 'online', 'online': 0}],
                     [{'node': 'a', 'status': 'online'}] * 2,
                     [{'node': '../a', 'status': 'online'}],
                     [{'node': 'a', 'status': 'secret'}]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                readiness.cluster_snapshot(rows)

    def test_cluster_final_drift_and_partial_visibility(self):
        for final, expected in [({'a': 'online'}, 'Unknown'),
                                ({'a': 'offline'}, 'Unknown'),
                                ({'a': 'online', 'b': 'online'}, 'Unknown')]:
            observed = {}
            checks = []
            with self.subTest(final=final), patch.object(
                    readiness, 'observe_cluster', return_value=final):
                readiness.report_cluster({'a': 'online'}, time.monotonic() + 5,
                                         observed, lambda *args: checks.append(args))
            self.assertEqual(checks[0][2], expected)
            self.assertIsNone(observed['configured_nodes'])
            self.assertFalse(observed['cluster_visibility_verified'])
            self.assertEqual(observed['online_nodes'], 1 if len(checks) == 2 else None)

    def test_stable_offline_cluster_blocks(self):
        observed = {}
        checks = []
        snapshot = {'a': 'offline'}
        with patch.object(readiness, 'observe_cluster', return_value=snapshot):
            readiness.report_cluster(snapshot, time.monotonic() + 5,
                                     observed, lambda *args: checks.append(args))
        self.assertEqual(checks[0][2], 'Action required')
        self.assertEqual(observed['online_nodes'], 0)

    def test_sriov_inventory_rejects_ambiguous_pf_and_vf_counts(self):
        row = {'pci': '0000:01:00.0', 'current_vfs': 4, 'max_vfs': 8}
        self.assertEqual(readiness.sriov_inventory({'adapters': [row]}), (1, 4))
        for rows in ([row, row], [None], [dict(row, pci='0000:01:20.0')],
                     [dict(row, current_vfs=True)], [dict(row, current_vfs='4')],
                     [dict(row, current_vfs=None)], [dict(row, max_vfs=3)],
                     [dict(row, max_vfs=65536)], [row] * 257):
            with self.subTest(rows=rows[:2]), self.assertRaises(ValueError):
                readiness.sriov_inventory({'adapters': rows})

    def test_sriov_preflight_claims_do_not_qualify_resources(self):
        preflight = dict(ready=True, missing_packages=[], missing_modules=[],
                         missing_iommu_params=[], boot={'reboot_required': False})
        data = dict(adapters=[{'pci': '0000:01:00.0', 'current_vfs': 4,
                               'max_vfs': 8}], preflight=preflight)
        for boot, expected in [(False, 'Unknown'), (True, 'Action required')]:
            with self.subTest(reboot=boot), patch.object(
                    readiness.shutil, 'which', return_value='/usr/bin/tool'), \
                    patch.object(readiness, 'probe', return_value=data):
                preflight['boot']['reboot_required'] = boot
                checks = []
                report = readiness.observe_sriov(time.monotonic() + 5,
                                                 lambda *args: checks.append(args))
                self.assertFalse(report['qualifiable'])
                self.assertFalse(report['disposable_verified'])
                self.assertEqual(report['observed_enabled_vfs'], 4)
                self.assertEqual(checks[0][2], 'Unknown')
                self.assertEqual(checks[1][2], expected)
        for bad in (dict(preflight, missing_packages=['private']),
                    dict(preflight, missing_modules='private'),
                    dict(preflight, boot=None), dict(preflight, ready=1)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                readiness.sriov_preflight(bad)

    def test_invalid_sriov_response_is_redacted_and_held(self):
        checks = []
        with patch.object(readiness.shutil, 'which', return_value='/usr/bin/tool'), \
                patch.object(readiness, 'probe', side_effect=RuntimeError('private')):
            report = readiness.observe_sriov(time.monotonic() + 5,
                                             lambda *args: checks.append(args))
        self.assertFalse(report['ok'])
        self.assertFalse(report['qualifiable'])
        self.assertEqual(checks[0][2], 'Unknown')
        self.assertNotIn('private', str(checks))
