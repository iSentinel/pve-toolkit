"""Validate fixed synthetic lab plan claims without any host effects."""
import unittest

import qa_native_lab_plan as plan
from qa_disposable_contract import canonical, digest


def fixture():
    """Construct a fully synthetic plan with separately supplied pins."""
    pins = {key: 'a' * 64 for key in plan.PINS}
    pins.update(lab='b' * 32, campaign='c' * 32)
    row = dict(schema=plan.SCHEMA, scope=plan.SCOPE, pins=dict(pins),
               platform='pve9.3-debian13', limits=dict(plan.LIMITS),
               cases=list(plan.CASES), max_attempts=1, stop_on_unknown=True)
    return row, pins


class NativeLabPlanTests(unittest.TestCase):
    """Exact plan claims remain held even when all pins match."""

    def check(self, row, pins, state='invalid-plan-held'):
        """Assert a bounded diagnostic without any authority flag."""
        raw = canonical(row)
        result = plan.review(raw, digest(raw), pins)
        self.assertEqual(result['state'], state)
        for key, value in result.items():
            if key.endswith(('_allowed', '_verified')):
                self.assertIs(value, False)
        self.assertNotIn('canary', str(result))

    def test_exact_plan_held(self):
        self.check(*fixture(), state='plan-claims-match-held')

    def test_wrong_digest(self):
        row, pins = fixture()
        self.assertEqual(plan.review(canonical(row), '0'*64, pins)['state'],
                         'invalid-plan-held')

    def test_foreign_pins(self):
        for key in plan.PINS:
            with self.subTest(key=key):
                row, pins = fixture()
                pins[key] = 'd' * len(pins[key])
                self.check(row, pins)

    def test_missing_or_extra_pins(self):
        for change in ('missing', 'extra', 'bad-type'):
            with self.subTest(change=change):
                row, pins = fixture()
                if change == 'missing':
                    del pins['lab']
                elif change == 'extra':
                    pins['canary'] = 'a' * 64
                else:
                    pins['lab'] = True
                self.check(row, pins)

    def test_limits(self):
        for key, value in plan.LIMITS.items():
            with self.subTest(key=key):
                row, pins = fixture()
                row['limits'][key] = value + 1
                self.check(row, pins)

    def test_malformed_limits(self):
        for limits in ({}, [], dict(plan.LIMITS, pids_max=True),
                       dict(plan.LIMITS, extra=1)):
            with self.subTest(limits=limits):
                row, pins = fixture()
                row['limits'] = limits
                self.check(row, pins)

    def test_case_closure(self):
        for cases in (list(plan.CASES[:-1]), list(reversed(plan.CASES)),
                      [*plan.CASES, 'canary'], [*plan.CASES, 'normal']):
            with self.subTest(cases=cases):
                row, pins = fixture()
                row['cases'] = cases
                self.check(row, pins)

    def test_scope_and_policy(self):
        for changes in (dict(scope='production'), dict(platform='pve8'),
                        dict(max_attempts=True), dict(max_attempts=2),
                        dict(stop_on_unknown=1), dict(extra='canary')):
            with self.subTest(changes=changes):
                row, pins = fixture()
                self.check(dict(row, **changes), pins)

    def test_noncanonical_or_duplicate(self):
        row, pins = fixture()
        raw = canonical(row)
        for bad in (raw + b' ', b'{"x":1,"x":2}', b' ' * 65537):
            with self.subTest(size=len(bad)):
                self.assertEqual(plan.review(bad, digest(bad), pins)['state'],
                                 'invalid-plan-held')
