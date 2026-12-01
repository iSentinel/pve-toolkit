"""Exercise passive shared QA metadata on disposable local files only."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from test_qa_native_acquisition import admission, readiness, support

JOB = 'a' * 32
REQUEST = 'b' * 32
DIGEST = 'c' * 64


def receipt():
    """Build the historical writer's minimal receipt shape."""
    meta = {key: DIGEST if key.endswith('sha256') else '0.1.0'
            for key in admission.PROVENANCE}
    return {'format': 1, 'campaign': 'd' * 32, 'round': 'e' * 32,
            'nodes': ['node'], 'coordinator': 'node', 'advance': False,
            'jobs': {'node': {'job': JOB, 'phase': 'RESERVED'}},
            'reset_nodes': [], 'compatibility': meta}


class SharedObservationTests(unittest.TestCase):
    """Reject ambiguous receipt and acquisition evidence."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / 'current.json'
        self.addCleanup(patch.stopall)
        patch.object(admission, 'RECORD', self.path).start()

    def test_missing_and_projected_receipt(self):
        self.assertEqual(admission.retained(), {})
        data = receipt()
        data['automation'] = {'policy_id': JOB, 'actor': 'private'}
        data['control'] = {'private': 'must not be returned'}
        self.path.write_text(json.dumps(data))
        result = admission.retained()
        self.assertFalse(result['lifecycle_verified'])
        self.assertEqual(result['automation'], {'policy_id': JOB})
        self.assertNotIn('control', result)

    def test_invalid_receipt_schema(self):
        for changes in ({'format': True}, {'nodes': ['node', 'node']},
                        {'round': 'bad'}, {'coordinator': 'foreign'},
                        {'retired': True}, {'jobs': {'other': {'job': JOB}}},
                        {'jobs': {'node': {'job': JOB, 'phase': 'UNKNOWN'}}},
                        {'reset_nodes': ['node']}, {'compatibility': {}}):
            with self.subTest(changes=changes):
                self.path.write_text(json.dumps(dict(receipt(), **changes)))
                with self.assertRaisesRegex(RuntimeError, 'unavailable or invalid'):
                    admission.retained()
        self.path.write_text('{"format":1,"format":1}')
        with self.assertRaises(RuntimeError):
            admission.retained()

    def test_receipt_replacement_after_decode(self):
        self.path.write_text(json.dumps(receipt()))
        decode = admission.decode_observation

        def replace(raw):
            """Replace same bytes between initial and final observations."""
            temp = self.root / 'replacement'
            temp.write_bytes(raw)
            temp.replace(self.path)
            return decode(raw)

        with patch.object(admission, 'decode_observation', side_effect=replace):
            with self.assertRaises(RuntimeError):
                admission.retained()

    def test_nonregular_and_excessive_receipts(self):
        self.path.symlink_to('/dev/null')
        with self.assertRaises(RuntimeError):
            admission.retained()
        self.path.unlink()
        os.mkfifo(self.path)
        with self.assertRaises(RuntimeError):
            admission.retained()
        self.path.unlink()
        self.path.write_bytes(b'x' * (1024 * 1024 + 1))
        with self.assertRaises(RuntimeError):
            admission.retained()

    def test_archive_request_bound_to_job(self):
        root = self.root / 'state'
        root.mkdir(mode=0o700)
        jobs = root / 'jobs'
        jobs.mkdir(mode=0o700)
        requests = root / 'archive-requests'
        requests.mkdir(mode=0o700)
        path = requests / (REQUEST + '.json')
        data = {'request_id': REQUEST, 'job': JOB,
                'members_sha256': DIGEST, 'phase': 'RESERVED'}
        path.write_text(json.dumps(data))
        job = jobs / (JOB + '.json')
        job.write_text(json.dumps({'job': JOB, 'status': 'done',
                                    'request_id': REQUEST, 'kind': support.ARCHIVE_KIND,
                                    'request_members_sha256': DIGEST}))
        job.chmod(0o600)
        with patch.object(support, 'STATE_ROOT', root), \
                patch.object(support, 'JOB_ROOT', jobs):
            result = support.archive_request_status(REQUEST)
            self.assertTrue(result['replay_held'])
            self.assertFalse(result['job']['lifecycle_verified'])
            data['members_sha256'] = 'f' * 64
            path.write_text(json.dumps(data))
            with self.assertRaises(RuntimeError):
                support.archive_request_status(REQUEST)

    def test_payload_digest_and_rejection(self):
        path = self.root / 'payload'
        path.write_bytes(b'example')
        expected = hashlib.sha256(b'payload\0example').hexdigest()
        self.assertEqual(support.tree_sha256(self.root), expected)
        with patch.object(support, 'MAX_PAYLOAD_BYTES', 2):
            self.assertEqual(support.tree_sha256(self.root), '')
        with patch.object(support, 'MAX_PAYLOAD_ENTRIES', 0):
            self.assertEqual(support.tree_sha256(self.root), '')
        (self.root / 'alias').symlink_to(path)
        self.assertEqual(support.tree_sha256(self.root), '')

    def test_metadata_command_bounded_and_strict(self):
        for raw, expected in ((b'install ok installed\t0.1.0', '0.1.0'),
                              (b'install ok unpacked\t0.1.0', ''),
                              (b'install ok installed\t0.1.0\nextra', ''),
                              (b'\xff', '')):
            with self.subTest(raw=raw), patch.object(
                    readiness, '_capture_probe', return_value=raw) as capture:
                self.assertEqual(support.package_version(support.QA_PACKAGE), expected)
                self.assertEqual(capture.call_args.args[2], 16384)
        with patch.object(readiness, '_capture_probe') as capture:
            self.assertEqual(support.package_version('foreign'), '')
            self.assertEqual(support._metadata_command(['/bin/true']), '')
            capture.assert_not_called()
        with patch.object(readiness, '_capture_probe', return_value=b'pve-manager/9.3.1/abc (kernel)\n'):
            self.assertEqual(support.pve_major(), 9)

    def test_strict_manifest(self):
        path = self.root / 'pve9.json'
        path.write_text('{"suite_version":"0.1.0","suite_version":"0.1.0"}')
        with patch.object(support, 'MANIFEST_ROOT', self.root), \
                patch.object(support, 'pve_major', return_value=9):
            self.assertFalse(support.compatibility()['ok'])
            self.assertFalse(support.compatibility()['provenance_verified'])

    def test_capabilities_single_status_and_held(self):
        module = support.automation_tools() if support.QUALIFICATION_ROOT.exists() else None
        if module is None:
            with patch.object(support, 'QUALIFICATION_ROOT',
                              Path(support.__file__).parent / 'qualification'):
                module = support.automation_tools()
        q = Mock()
        q.status.return_value = {'compatibility': {'ok': True}, 'admission': {},
                                 'active': None, 'archive_active': None}
        q.cluster_node_state.return_value = {'configured': ['node'], 'online': ['node']}
        result = module.capabilities(q)
        q.status.assert_called_once_with()
        q.active_kind.assert_not_called()
        self.assertTrue(result['execution_held'])
        self.assertFalse(result['readiness'])
