"""Exercise closed offline installation admission claims without a VM."""
import copy
import hashlib
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import qa_offline_install_admission as admission


def _node(node, path, ro):
    return json.dumps(dict(driver='throttle', **{
        'node-name': node, 'read-only': ro, 'file': {
            'driver': 'raw', 'read-only': ro, 'file': {
                'driver': 'file' if ro else 'host_device',
                'filename': path, 'read-only': ro}}}))


def _fixture():
    return dict(config_sha256=admission.CONFIG, parent_sha256=admission.PARENT,
                iso_sha256=admission.MEDIA, eula_sha256=admission.EULA,
                eula_bytes=4468, vmid=117, stopped=True, pending=False,
                target_runtime_absent=True, conflicting_tasks=False,
                disk_bytes=admission.DISK_BYTES, disk_is_block=True,
                disk_ro=False, disk_path=admission.VM_DISK,
                target_volume_count=1, argv=['/usr/bin/kvm', '-nodefaults',
                    '-cpu', 'host,+kvm_pv_eoi,+kvm_pv_unhalt',
                    '-blockdev', _node('drive-ide2', admission.ISO, True),
                    '-device', 'ide-cd,drive=drive-ide2,id=ide2',
                    '-blockdev', _node('drive-scsi0', admission.VM_DISK, False),
                    '-device', 'scsi-hd,drive=drive-scsi0,id=scsi0',
                    '-netdev', admission.NIC, '-device', admission.NET_DEVICE])


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        self.sample = _fixture()
        pin = hashlib.sha256(json.dumps(self.sample['argv'],
                                       separators=(',', ':')).encode()).hexdigest()
        self.pin = patch.object(admission, 'ARGV', pin)
        self.pin.start()
        self.addCleanup(self.pin.stop)

    def assert_held(self, sample, valid=False):
        result = admission.review(sample)
        self.assertEqual(result['state'], ('exact-admission-claims-match-held'
                         if valid else 'invalid-admission-held'))
        self.assertTrue(all(v is False for k, v in result.items()
                            if k not in ('schema', 'state')))

    def test_exact_claims_remain_held(self):
        self.assert_held(self.sample, True)

    def test_wrong_scalar_claims(self):
        for key, value in [('vmid', 115), ('stopped', False), ('pending', True),
                           ('target_runtime_absent', False),
                           ('conflicting_tasks', True), ('disk_bytes', 1),
                           ('disk_is_block', False), ('disk_ro', True),
                           ('target_volume_count', True), ('eula_bytes', 0),
                           ('eula_sha256', '0'*64), ('iso_sha256', '0'*64),
                           ('parent_sha256', '0'*64), ('config_sha256', '0'*64)]:
            with self.subTest(key=key):
                sample = dict(self.sample, **{key: value})
                self.assert_held(sample)

    def test_extra_claim_cannot_grant_authority(self):
        self.assert_held(dict(self.sample, execution_allowed=True))

    def test_topology_mismatch_even_with_recomputed_pin(self):
        for flag, value in [('-drive', 'file=/dev/sda'),
                            ('-netdev', 'user,id=other'),
                            ('-blockdev', '{}'), ('-hda', '/dev/sda')]:
            with self.subTest(flag=flag):
                argv = self.sample['argv'] + [flag, value]
                pin = hashlib.sha256(json.dumps(argv, separators=(',', ':')
                                               ).encode()).hexdigest()
                with patch.object(admission, 'ARGV', pin):
                    self.assert_held(dict(self.sample, argv=argv))

    def test_nested_readonly_drift(self):
        for index, layer in [(5, 'top'), (5, 'leaf'), (9, 'leaf')]:
            with self.subTest(index=index, layer=layer):
                argv = copy.deepcopy(self.sample['argv'])
                row = json.loads(argv[index])
                target = row if layer == 'top' else row['file']['file']
                target['read-only'] = not target['read-only']
                argv[index] = json.dumps(row)
                self.assertFalse(admission._topology(argv))

    def test_unknown_argv_change(self):
        self.assert_held(dict(self.sample, argv=self.sample['argv'] + ['-S']))

    def test_malformed_input(self):
        for sample in (None, [], {}, dict(self.sample, argv=['-blockdev'])):
            with self.subTest(sample=type(sample).__name__):
                self.assert_held(sample)


class ObservedSampleTests(unittest.TestCase):
    def test_exact_observed_sample(self):
        root = Path(__file__).resolve().parents[1]
        path = root / 'docs/QA_NATIVE_LAB_OFFLINE_INSTALLATION_HOST_SAMPLE_V1.json'
        sample = json.loads(path.read_text())
        result = admission.review(sample)
        self.assertEqual(result['state'], 'exact-admission-claims-match-held')
        self.assertIs(result['disk_write_allowed'], False)
