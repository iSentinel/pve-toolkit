"""Offline checks of vendor-free Doctor probes and blocked fault evidence."""
import importlib
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

CORE = (Path(__file__).resolve().parents[1] /
        'source/pve9/pve-toolkit-core/usr/share/pve-toolkit')
sys.path.insert(0, str(CORE))
DOCTOR = importlib.import_module('suite_doctor')
PLATFORM = importlib.import_module('platform_compat')
FAULT = importlib.import_module('fault_evidence')
CHAIN = importlib.import_module('evidence_chain')


class DoctorDecouplingTests(unittest.TestCase):
    """Exercise the new boundaries without invoking any host commands."""

    @patch.object(DOCTOR, '_package_states', return_value={})
    def test_only_standard_package_report(self, states):
        report = DOCTOR.package_report()
        self.assertEqual({row['id'] for row in report}, {
            'core', 'initiator', 'sriov', 'timesync', 'virtual-nvme'})
        self.assertEqual(len(states.call_args.args[0]), 5)

    @patch.object(DOCTOR, '_run_diagnostic_tasks', return_value=({}, {}))
    @patch.object(DOCTOR, 'validate_build_host', return_value=[])
    @patch.object(DOCTOR, 'host_report', return_value={})
    @patch.object(DOCTOR, 'qemu_integration_report', return_value={'ok': True})
    @patch.object(DOCTOR, 'api_integration_report',
                  return_value={'ok': True, 'marker_count': 1, 'error': ''})
    @patch.object(DOCTOR, 'pve_api_report',
                  return_value={'available': True, 'version': '9.3.1',
                                'probe': 'pvesh', 'error': ''})
    @patch.object(DOCTOR, 'service_report', return_value=[])
    @patch.object(DOCTOR, 'package_report', return_value=[])
    def test_local_report_keeps_api_and_integration_apart(self, *_mocks):
        """A working pvesh probe must not be replaced by the Nodes.pm check."""
        report = DOCTOR.local_report()
        self.assertTrue(report['api']['available'])
        self.assertEqual(report['api']['version'], '9.3.1')
        self.assertEqual(report['api_integration']['marker_count'], 1)
        ids = {row['id'] for row in report['failures']}
        self.assertNotIn('pve-api', ids)
        self.assertNotIn('pve-api-integration', ids)

    def test_no_optional_vendor_probe(self):
        tasks = DOCTOR._diagnostic_tasks([], {'initiator'}, 'pve')
        self.assertEqual(set(tasks), {'qa_support', 'storage_provisioning'})
        self.assertEqual(set(DOCTOR._diagnostic_tasks([], set(), 'pve')),
                         {'qa_support'})

    @patch.object(DOCTOR, 'run', return_value=(0, 'use_devicesfile=1', ''))
    @patch.object(DOCTOR.shutil, 'which', return_value='/usr/sbin/lvmdevices')
    def test_generic_lvm_policy(self, which, run):
        report = DOCTOR.storage_provisioning_report()
        self.assertTrue(report['devicesfile_enabled'])
        self.assertEqual(report['lvmconfig_error'], '')
        self.assertNotIn('pending_operations', report)
        self.assertEqual(run.call_args.args[0], [
            'lvmconfig', '--type', 'full', 'devices/use_devicesfile'])

    @patch.object(DOCTOR, 'run', return_value=(1, 'use_devicesfile=1', 'error'))
    def test_failed_lvm_policy_unknown(self, run):
        result = DOCTOR.storage_provisioning_report()
        self.assertIsNone(result['devicesfile_enabled'])
        self.assertTrue(result['lvmconfig_error'])

    def test_missing_lvm_policy_warns(self):
        self.assertEqual(DOCTOR._storage_warning_count({}, {'initiator'}), 1)
        self.assertEqual(DOCTOR._storage_warning_count({}, {'core'}), 0)

    def test_platform_has_no_external_backend(self):
        self.assertEqual(set(PLATFORM.DEFAULT),
                         {'flavor', 'pve_min', 'pve_max_exclusive', 'qemu_majors'})
        self.assertFalse(hasattr(PLATFORM, 'backend_identity'))
        self.assertEqual(PLATFORM.DEFAULT['flavor'], 'pve9')

    def test_legacy_upgrade_not_exposed(self):
        parser = DOCTOR.build_parser()
        self.assertEqual(parser.parse_args(['local']).scope, 'local')
        self.assertEqual(parser.parse_args(['cluster']).scope, 'cluster')
        self.assertNotIn('8to9', parser.format_help())
        self.assertFalse((CORE / 'rolling_upgrade.py').exists())

    @patch.object(FAULT, '_cluster_state', return_value=([], {'ok': True}))
    @patch.object(FAULT, '_command', return_value={'ok': True})
    def test_unqualified_fault_inventory_cannot_pass(self, command, cluster):
        args = FAULT.parser().parse_args(['--scenario', 'baseline'])
        evidence = FAULT.collect(args)
        self.assertFalse(evidence['ok'])
        self.assertFalse(evidence['inventory']['available'])
        self.assertIsNone(evidence['inventory']['luns'])
        self.assertIsNone(evidence['inventory']['paths_min'])
        self.assertIn('Native SAN fault inventory not qualified', evidence['errors'])
        self.assertEqual(CHAIN.verify_record(evidence), [])

    @patch.object(FAULT, '_command')
    def test_inventory_does_not_call_legacy_helper(self, command):
        rows, result = FAULT._inventory()
        self.assertEqual(rows, [])
        self.assertFalse(result['ok'])
        command.assert_not_called()
