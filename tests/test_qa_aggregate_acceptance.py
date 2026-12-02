"""Exercise held aggregate reporting and complete supplied fault case claims."""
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
ACCEPT = importlib.import_module('live_rc_acceptance')
FREEZE = importlib.import_module('freeze_native_storage_acceptance')
FAULT = importlib.import_module('live_rc_fault_campaign')


def canonical(row):
    """Build synthetic canonical case bytes."""
    return json.dumps(row, sort_keys=True, separators=(',', ':')).encode('ascii')


def fixture():
    """Return a complete independently digest-pinned synthetic matrix."""
    candidate, campaign = 'a'*64, 'b'*32
    rows = FAULT.cases()
    observations = tuple(f'synthetic {row["id"]}'.encode() for row in rows)
    records = tuple(canonical(dict(row, schema=FAULT.CASE_SCHEMA,
                                   platform='pve9', candidate_sha256=candidate,
                                   campaign=campaign, outcome='match',
                                   observation_sha256=FAULT._digest(obs)))
                    for row, obs in zip(rows, observations))
    return dict(candidate=candidate, campaign=campaign, records=records,
                observations=observations,
                case_digests=tuple(map(FAULT._digest, records)))


def change(args, **updates):
    """Replace one synthetic record and its digest pin."""
    row = json.loads(args['records'][0])
    row.update(updates)
    raw = canonical(row)
    args['records'] = (raw,) + args['records'][1:]
    args['case_digests'] = (FAULT._digest(raw),) + args['case_digests'][1:]


class AggregateAcceptanceTests(unittest.TestCase):
    """Verify historical reports cannot confer authority."""

    def test_direct_aggregate_has_no_workspace_io(self):
        path = Path('/unused-private-workspace')
        calls = [(ACCEPT.acceptance, (path,)),
                 (ACCEPT.platform_result, (path, 'pve9')),
                 (ACCEPT.matrix_result, (path, '0.1.0')),
                 (ACCEPT.lifecycle_result, (path, {}, 9, 2)),
                 (ACCEPT.sealed_pair_result, (path, path, None, '', '')),
                 (ACCEPT.virtual_nvme_result, (path,))]
        with (patch.object(Path, 'resolve') as resolve,
              patch.object(Path, 'open') as opened,
              patch.object(Path, 'glob') as glob):
            for fn, args in calls:
                with self.subTest(fn=fn.__name__):
                    report = fn(*args)
                    self.assertFalse(report['ok'])
                    self.assertNotIn(str(path), str(report))
            for fn, args in [(ACCEPT.latest_records, (path,)),
                             (ACCEPT.version_issues, (path, {}))]:
                with self.assertRaises(ValueError):
                    fn(*args)
            resolve.assert_not_called()
            opened.assert_not_called()
            glob.assert_not_called()
        self.assertNotIn('PASS', ACCEPT.markdown({'ok': True}))

    def test_freeze_does_not_trust_positive_fields(self):
        report = FREEZE.sanitize({'kind': 'pve-toolkit-native-storage-cluster-acceptance',
                                  'ok': True, 'platforms': {'pve9': {'ok': True}}}, '0.1.0')
        self.assertFalse(report['ok'])
        self.assertEqual(set(report['platforms']), {'pve9'})
        self.assertFalse(FREEZE.platform_summary({'ok': True})['ok'])
        self.assertIsNone(report['platforms']['pve9']['host_count'])

    def test_cli_does_not_write(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / 'absent'
            result = subprocess.run([sys.executable, '-B', str(QA / 'tools/live_rc_acceptance.py'),
                                     '--root', str(out), '--output', str(out),
                                     '--markdown', str(out)], capture_output=True,
                                    text=True, timeout=5)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(json.loads(result.stdout)['ok'])
            self.assertFalse(out.exists())

    def test_manifest_rejects_invalid_acquisition(self):
        original = (QA / 'manifests/pve9.json').read_bytes()
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'manifest.json'
            for raw in (b'x'*(ACCEPT.MAX_MANIFEST+1),
                        original.replace(b'"suite_version":', b'"suite_version":"0.1.0","suite_version":'),
                        original.replace(b'0.1.0-1+pve9_all.deb', b'9.9-1+pve9_all.deb'),
                        original.replace(b'pve-toolkit-core_', b'../pve-toolkit-core_')):
                with self.subTest(size=len(raw)):
                    path.write_bytes(raw)
                    with self.assertRaises(ValueError):
                        ACCEPT.manifest_versions(path)
            path.unlink()
            path.symlink_to(QA / 'manifests/pve9.json')
            with self.assertRaises(ValueError):
                ACCEPT.manifest_versions(path)

    def test_exact_case_coverage_never_allows_execution(self):
        result = FAULT.review_cases(**fixture())
        self.assertEqual(result['state'], 'case-claims-match-held')
        self.assertTrue(result['coverage_match'])
        for key in ('ok', 'native_verified', 'resource_scope_verified',
                    'execution_allowed', 'publication_allowed'):
            self.assertIs(result[key], False)
        self.assertNotIn('a'*64, str(result))

    def test_invalid_matrix_claims(self):
        for key, value in [('nodes', True), ('nodes', 3), ('id', 'foreign'),
                           ('platform', 'pve8'), ('candidate_sha256', 'f'*64),
                           ('campaign', 'f'*32), ('outcome', True),
                           ('observation_sha256', 'f'*64), ('extra', 1)]:
            with self.subTest(key=key):
                args = fixture()
                change(args, **{key: value})
                self.assertEqual(FAULT.review_cases(**args)['state'], 'invalid-held')

    def test_incomplete_reordered_and_oversized_matrix(self):
        args = fixture()
        for key, value in [('records', args['records'][:-1]),
                           ('records', args['records'][::-1]),
                           ('case_digests', args['case_digests'][::-1]),
                           ('observations', (b'x'*(FAULT.MAX_CASE_OBSERVATION+1),)
                            + args['observations'][1:]),
                           ('observations', (b'foreign',) + args['observations'][1:])]:
            with self.subTest(key=key):
                self.assertEqual(FAULT.review_cases(**dict(args, **{key: value}))['state'],
                                 'invalid-held')

    def test_adverse_and_duplicate_observations(self):
        for outcome in ('adverse', 'unknown'):
            with self.subTest(outcome=outcome):
                args = fixture()
                change(args, outcome=outcome)
                result = FAULT.review_cases(**args)
                self.assertEqual(result['state'], 'case-adverse-or-unknown-held')
                self.assertTrue(result['coverage_match'])
        args = fixture()
        args['observations'] = (args['observations'][1],) + args['observations'][1:]
        change(args, observation_sha256=FAULT._digest(args['observations'][0]))
        self.assertEqual(FAULT.review_cases(**args)['state'], 'duplicate-observation-held')
