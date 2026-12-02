"""Exercise held standalone module entry points and exact scoped evidence."""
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
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(QA / 'tools'))
import qa_disposable_contract as scope
import qa_module_evidence as evidence

SRIOV = importlib.import_module('live_sriov_qualification')
TIME = importlib.import_module('live_timesync_qualification')
NVME = importlib.import_module('live_virtual_nvme_acceptance')


def fixture(module='vnvme'):
    """Build synthetic, exact scoped phase and observation bytes."""
    pins = dict(lab='a'*32, campaign='b'*32, round='c'*32,
                candidate_sha256='d'*64, nodes=['lab-a'])
    resource = dict(kind='pf' if module == 'sriov' else 'vm', node='lab-a',
                    locator='0000:01:00.0' if module == 'sriov' else '101',
                    identity_sha256='e'*64)
    raw = scope.canonical(dict(schema=scope.SCHEMA, pins=pins,
                               resources=[resource]))
    sha = scope.digest(raw)
    observations = tuple(f'synthetic observation {i}'.encode()
                         for i, _ in enumerate(evidence.PROFILES[module]))
    rows = [dict(schema=evidence.SCHEMA, platform='pve9', module=module,
                 scope_sha256=sha, resource_sha256=resource['identity_sha256'],
                 candidate_sha256=pins['candidate_sha256'], index=i,
                 phase=phase, outcome='match', observation_sha256=scope.digest(obs))
            for i, (phase, obs) in enumerate(zip(evidence.PROFILES[module],
                                                 observations))]
    records = tuple(scope.canonical(row) for row in rows)
    return dict(module=module, pins=pins, scope_raw=raw, scope_sha256=sha,
                identity=resource['identity_sha256'], observations=observations,
                records=records, phase_digests=tuple(map(scope.digest, records)))


def change_claim(args, **changes):
    """Replace a synthetic record and independently update its digest pin."""
    row = json.loads(args['records'][0])
    row.update(changes)
    raw = scope.canonical(row)
    args['records'] = (raw,) + args['records'][1:]
    args['phase_digests'] = (scope.digest(raw),) + args['phase_digests'][1:]


class ModuleEvidenceTests(unittest.TestCase):
    """Check matching bytes never imply native qualification."""

    def test_all_profiles_match_held(self):
        for module in evidence.PROFILES:
            with self.subTest(module=module):
                args = fixture(module)
                result = evidence.review(**args)
                self.assertEqual(result['state'], 'claims-match-held')
                for key, value in result.items():
                    if key.endswith(('_verified', '_allowed')):
                        self.assertIs(value, False)
                self.assertNotIn(args['identity'], str(result))

    def test_invalid_pins(self):
        for key, value in [('module', 'storage'), ('module', []),
                           ('identity', 'f'*64), ('scope_sha256', 'f'*64),
                           ('scope_raw', b'{}'), ('pins', {})]:
            with self.subTest(key=key):
                args = fixture()
                args[key] = value
                self.assertEqual(evidence.review(**args)['state'], 'invalid-held')
        args = fixture('sriov')
        args['module'] = 'timesync'
        self.assertEqual(evidence.review(**args)['state'], 'invalid-held')

    def test_invalid_claim(self):
        for key, value in [('index', False), ('index', 1), ('platform', 'pve8'),
                           ('phase', 'after-restore'), ('candidate_sha256', 'f'*64),
                           ('resource_sha256', 'f'*64), ('scope_sha256', 'f'*64),
                           ('module', 'timesync'), ('outcome', True),
                           ('observation_sha256', 'f'*64), ('extra', 1)]:
            with self.subTest(key=key):
                args = fixture()
                change_claim(args, **{key: value})
                self.assertEqual(evidence.review(**args)['state'], 'invalid-held')

    def test_shape_and_byte_limits(self):
        args = fixture()
        for key, value in [('records', args['records'][::-1]),
                           ('phase_digests', args['phase_digests'][:-1]),
                           ('observations', list(args['observations'])),
                           ('observations', (b'foreign',) + args['observations'][1:]),
                           ('observations', (b'',) + args['observations'][1:]),
                           ('observations', (b'x'*(evidence.MAX_OBSERVATION+1),)
                            + args['observations'][1:])]:
            with self.subTest(key=key):
                self.assertEqual(evidence.review(**dict(args, **{key: value}))['state'],
                                 'invalid-held')
        for raw in (b'{"a":1,"a":2}', b'{} ', b'x'*(evidence.MAX_CLAIM+1)):
            with self.subTest(size=len(raw)):
                changed = dict(args, records=(raw,) + args['records'][1:],
                               phase_digests=(scope.digest(raw),) + args['phase_digests'][1:])
                self.assertEqual(evidence.review(**changed)['state'], 'invalid-held')

    def test_adverse_unknown_and_duplicate(self):
        for outcome in ('adverse', 'unknown'):
            with self.subTest(outcome=outcome):
                args = fixture()
                change_claim(args, outcome=outcome)
                self.assertEqual(evidence.review(**args)['state'],
                                 'adverse-or-unknown-held')
        args = fixture()
        args['observations'] = (args['observations'][1],) + args['observations'][1:]
        change_claim(args, observation_sha256=scope.digest(args['observations'][0]))
        self.assertEqual(evidence.review(**args)['state'], 'duplicate-observation-held')

    def test_direct_refusal_before_io(self):
        path = Path('/never-read-module-evidence')
        calls = [(SRIOV.run_status, ()), (SRIOV.load_baseline, (path,)),
                 (SRIOV.collect, (None,)), (TIME.run_inspection, ([101],)),
                 (TIME.load_baseline, (path,)), (TIME.collect, (None,)),
                 (NVME.read_records, (path,)), (NVME.verify, (path, '101'))]
        with patch.object(Path, 'open') as read, patch.object(Path, 'glob') as glob, \
                patch.object(subprocess, 'run') as run:
            for fn, args in calls:
                with self.subTest(fn=fn.__name__), self.assertRaises(ValueError):
                    fn(*args)
            read.assert_not_called()
            glob.assert_not_called()
            run.assert_not_called()

    def test_cli_refusal_preserves_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / 'absent'
            cases = [('live_sriov_qualification.py', '--phase', 'baseline'),
                     ('live_timesync_qualification.py', '--phase', 'baseline',
                      '--vm', '101:kvm'),
                     ('live_virtual_nvme_acceptance.py', '--directory', str(out),
                      '--vmid', '101')]
            for script, *args in cases:
                with self.subTest(script=script):
                    command = [sys.executable, '-B', str(QA / 'tools' / script)]
                    result = subprocess.run(command + args + ['--output', str(out)],
                                            capture_output=True, text=True, timeout=5)
                    self.assertEqual(result.returncode, 2)
                    self.assertFalse(json.loads(result.stdout)['ok'])
                    self.assertFalse(out.exists())
                    help_result = subprocess.run(command + ['--help'],
                                                 capture_output=True, timeout=5)
                    self.assertEqual(help_result.returncode, 0)
