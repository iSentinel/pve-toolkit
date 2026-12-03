"""Exercise exact held native preflight claim composition."""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import qa_native_lab_plan as plan
import qa_native_preflight as preflight
from qa_disposable_contract import canonical, digest


def fixture():
    """Construct synthetic independent pins and two observations."""
    pins = {key: 'a' * (32 if key in ('lab', 'campaign') else 64)
            for key in preflight.SHARED}
    identity = {key: 'b' * (32 if key == 'boot_id' else 64)
                for key in preflight.IDENTITY}
    samples = [dict(identity=copy.deepcopy(identity), sequence=i,
                    monotonic_ns=i * 100, state=copy.deepcopy(preflight.STATE),
                    caps=dict(preflight.CAPS)) for i in (1, 2)]
    return dict(schema=preflight.SCHEMA, pins=pins,
                observations=samples), identity


def pinned(row):
    """Pin the exact canonical supplied bytes."""
    raw = canonical(row)
    return raw, dict(row['pins'], preflight_sha256=digest(raw))


class PreflightTests(unittest.TestCase):
    """A matching supplied claim is never verified native evidence."""

    def check(self, row, identity, state='invalid-preflight-held'):
        raw, pins = pinned(row)
        result = preflight.review(raw, pins, identity)
        self.assertEqual(result['state'], state)
        for key, value in result.items():
            if key.endswith(('_verified', '_allowed')):
                self.assertIs(value, False)
        self.assertNotIn('canary', str(result))

    def test_matching(self):
        self.check(*fixture(), state='preflight-claims-match-held')

    def test_identity_changes(self):
        for key in preflight.IDENTITY:
            with self.subTest(key=key):
                row, identity = fixture()
                row['observations'][1]['identity'][key] = 'c' * len(identity[key])
                self.check(row, identity)

    def test_external_identity(self):
        row, identity = fixture()
        identity['boot_id'] = 'c' * 32
        self.check(row, identity)

    def test_state_drift(self):
        for key, value in preflight.STATE.items():
            with self.subTest(key=key):
                row, identity = fixture()
                row['observations'][1]['state'][key] = None
                self.check(row, identity)

    def test_caps(self):
        for key, value in preflight.CAPS.items():
            with self.subTest(key=key):
                row, identity = fixture()
                row['observations'][0]['caps'][key] = value + 1
                self.check(row, identity)

    def test_integer_aliases(self):
        row, identity = fixture()
        row['observations'][0]['state']['populated'] = False
        self.check(row, identity)
        row, identity = fixture()
        row['observations'][0]['sequence'] = True
        self.check(row, identity)

    def test_interval(self):
        for tick in (0, 100, True, -1, 2**63, 5_000_000_101):
            with self.subTest(tick=tick):
                row, identity = fixture()
                row['observations'][1]['monotonic_ns'] = tick
                self.check(row, identity)

    def test_observation_closure(self):
        for variant in ('missing', 'extra', 'reverse', 'field'):
            with self.subTest(variant=variant):
                row, identity = fixture()
                samples = row['observations']
                if variant == 'missing':
                    samples.pop()
                elif variant == 'extra':
                    samples.append(samples[-1])
                elif variant == 'reverse':
                    samples.reverse()
                else:
                    samples[0]['canary'] = 1
                self.check(row, identity)

    def test_digest_and_shared_pins(self):
        row, identity = fixture()
        raw, pins = pinned(row)
        for key in plan.PINS:
            with self.subTest(key=key):
                changed = dict(pins, **{key: 'd' * len(pins[key])})
                self.assertEqual(preflight.review(raw, changed, identity)['state'],
                                 'invalid-preflight-held')

    def test_noncanonical(self):
        row, identity = fixture()
        raw, pins = pinned(row)
        for malformed in (raw+b' ', b'{"a":1,"a":2}', b' '*65537):
            with self.subTest(size=len(malformed)):
                pins['preflight_sha256'] = digest(malformed)
                self.assertEqual(preflight.review(malformed, pins, identity)['state'],
                                 'invalid-preflight-held')

    def test_pair(self):
        row, identity = fixture()
        raw, pins = pinned(row)
        plan_raw = canonical(dict(schema=plan.SCHEMA, scope=plan.SCOPE,
                                  pins=pins, platform='pve9.3-debian13',
                                  limits=plan.LIMITS, cases=list(plan.CASES),
                                  max_attempts=1, stop_on_unknown=True))
        self.assertEqual(preflight.review_pair(plan_raw, digest(plan_raw), raw,
                                              pins, identity)['state'],
                         'preflight-claims-match-held')
        self.assertEqual(preflight.review_pair(plan_raw, '0'*64, raw,
                                              pins, identity)['state'],
                         'invalid-plan-held')
        self.assertEqual(preflight.review_pair(plan_raw, digest(plan_raw), b'{}',
                                              pins, identity)['state'],
                         'invalid-preflight-held')
