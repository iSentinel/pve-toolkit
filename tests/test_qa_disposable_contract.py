"""Review synthetic QA scope claims without allocating any resources."""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import qa_disposable_contract as qa


def fixture():
    """Make a pinned scope and separate approval claim."""
    pins = dict(lab='a'*32, campaign='b'*32, round='c'*32,
                candidate_sha256='d'*64, nodes=['lab-a', 'lab-b'])
    rows = [dict(kind=kind, node=node, locator=locator,
                 identity_sha256=str(index)*64)
            for index, (kind, node, locator) in enumerate([
                ('vm', 'lab-a', '101'), ('storage', 'lab-a', 'qa-local'),
                ('lun', 'lab-b', 'e'*64), ('pf', 'lab-b', '0000:01:00.0'),
                ('vf', 'lab-b', '0000:01:00.1')], 1)]
    scope = dict(schema=qa.SCHEMA, pins=copy.deepcopy(pins),
                 resources=sorted(rows, key=qa.canonical))
    return pins, scope


def inputs(scope=None, pins=None):
    """Bind all synthetic evidence to exact scope bytes."""
    default_pins, default_scope = fixture()
    scope = default_scope if scope is None else scope
    pins = default_pins if pins is None else pins
    raw = qa.canonical(scope)
    sha = qa.digest(raw)
    approval = qa.canonical(dict(scope_sha256=sha, approval_id='f'*32,
                                 issued_at=100, expires_at=200))
    observed = qa.canonical(dict(scope_sha256=sha, claims=[
        dict(scope=row, isolated=True, disposable=True, exclusive=True,
             inactive=True) for row in scope['resources']]))
    return dict(pins=pins, scope_raw=raw, scope_sha256=sha,
                approval_raw=approval, approval_sha256=qa.digest(approval),
                now=150, initial=observed, final=observed)


class DisposableTests(unittest.TestCase):
    """Exact matching claims are not a live admission."""

    def test_match_held(self):
        result = qa.review(**inputs())
        self.assertEqual(result['state'], 'claims-match-held')
        self.assertTrue(result['claims_match'])
        for key, value in result.items():
            if key.endswith(('_allowed', '_verified', '_authenticated')):
                self.assertIs(value, False)
        self.assertNotIn('resources', result)

    def test_pins_and_digest(self):
        for field, value in [('lab', 'f'*32), ('campaign', 'f'*32),
                             ('round', 'f'*32), ('candidate_sha256', 'f'*64),
                             ('nodes', ['lab-a'])]:
            with self.subTest(field=field):
                args = inputs()
                args['pins'][field] = value
                self.assertEqual(qa.review(**args)['state'],
                                 'scope-invalid-held')
        args = inputs()
        args['scope_sha256'] = '0'*64
        self.assertEqual(qa.review(**args)['state'], 'scope-invalid-held')

    def test_aliases(self):
        for kind, locator, node in [('vm', '101', 'lab-b'),
                                    ('lun', 'e'*64, 'lab-a'),
                                    ('storage', 'qa-local', 'lab-b'),
                                    ('vf', '0000:01:00.0', 'lab-b')]:
            with self.subTest(kind=kind):
                _, scope = fixture()
                scope['resources'].append(dict(kind=kind, locator=locator,
                                               node=node,
                                               identity_sha256='9'*64))
                scope['resources'].sort(key=qa.canonical)
                self.assertEqual(qa.review(**inputs(scope))['state'],
                                 'scope-invalid-held')

    def test_invalid_scope(self):
        for field, value in [('locator', '../disk'), ('node', 'foreign'),
                             ('identity_sha256', 'x'*64), ('kind', []),
                             ('kind', 'unknown')]:
            with self.subTest(field=field, value=value):
                _, scope = fixture()
                scope['resources'][0][field] = value
                self.assertEqual(qa.review(**inputs(scope))['state'],
                                 'scope-invalid-held')

    def test_approval_boundaries(self):
        for now in (99, 200, True, -1, 2**63):
            with self.subTest(now=now):
                args = inputs()
                args['now'] = now
                self.assertEqual(qa.review(**args)['state'],
                                 'approval-invalid-held')
        args = inputs()
        args['approval_sha256'] = '0'*64
        self.assertEqual(qa.review(**args)['state'], 'approval-invalid-held')

    def test_adverse_and_drift(self):
        for flag in qa.CLAIMS - {'scope'}:
            with self.subTest(flag=flag):
                args = inputs()
                row = qa.decode(args['final'])
                row['claims'][0][flag] = False
                args['final'] = qa.canonical(row)
                self.assertEqual(qa.review(**args)['state'], 'changed-held')
                args['initial'] = args['final']
                self.assertEqual(qa.review(**args)['state'], 'adverse-held')

    def test_incomplete_claims(self):
        for value in (None, b'{}', b'{"a":1,"a":1}',
                      b' '* (qa.MAX_RECORD+1)):
            with self.subTest(value=type(value)):
                args = inputs()
                args['final'] = value
                self.assertEqual(qa.review(**args)['state'],
                                 'observation-invalid-held')
        args = inputs()
        row = qa.decode(args['final'])
        row['claims'].pop()
        args['final'] = qa.canonical(row)
        self.assertEqual(qa.review(**args)['state'],
                         'observation-invalid-held')
