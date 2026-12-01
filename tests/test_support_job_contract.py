"""Exercise bounded support job claims without any real job or worker."""
import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import support_job_contract as contract

PINS = dict(job='a' * 32, generation='b' * 32, node='node1',
            caller='operator@pve!diagnostic')
WORKER = dict(pid=123, boot_id='12345678-1234-1234-1234-123456789abc',
              start_ticks=42)
ABSENT = dict(absent=True, directory_dev=1, directory_ino=10)


def snapshot(row, ino=11):
    """Construct a canonical synthetic private file observation."""
    raw = json.dumps(row, sort_keys=True, separators=(',', ':')).encode()
    return dict(data=raw,
                metadata=dict(dev=1, ino=ino, directory_dev=1,
                              directory_ino=10,
                              uid=0, gid=0, mode=0o100600, nlink=1,
                              mtime_ns=12, ctime_ns=13))


def record(state='queued', revision=0, ino=11, worker=None, **changes):
    """Build a job record with explicit state and process scope."""
    row = dict(PINS, schema=contract.SCHEMA, state=state, revision=revision,
               worker=worker, archive_sha256=None)
    row.update(changes)
    return snapshot(row, ino)


def running(revision=1, ino=12, **changes):
    """Build a running claim."""
    return record('running', revision, ino, WORKER, **changes)


def cancellation():
    """Build a cancellation intent for the pinned job."""
    return snapshot(dict(PINS, schema=contract.SCHEMA, intent='cancel'), 20)


def transition(before=None, after=None, **changes):
    """Review synthetic transitions with separate supplied observations."""
    before = record() if before is None else before
    after = running() if after is None else after
    args = dict(pins=PINS, worker=WORKER, retained=before,
                current=copy.deepcopy(before), candidate=after,
                readback=copy.deepcopy(after), cancel_before=ABSENT,
                cancel_after=ABSENT)
    args.update(changes)
    return contract.review_transition(**args)


class SupportJobTests(unittest.TestCase):
    """All outcomes remain held, even exact synthetic matches."""

    def test_reservation(self):
        row = record()
        result = contract.review_reservation(
            PINS, ABSENT, row, copy.deepcopy(row))
        self.assertEqual(result['state'], 'reservation-match-held')
        for key, value in result.items():
            if key.endswith(('_verified', '_allowed', '_confirmed')):
                self.assertIs(value, False)

    def test_reservation_conflict(self):
        for initial, expected in ((record(), 'conflict-held'),
                                  (None, 'unknown-held'),
                                  ({}, 'conflict-held')):
            with self.subTest(initial=initial):
                self.assertEqual(contract.review_reservation(
                    PINS, initial, record(), record())['state'], expected)

    def test_reservation_readback(self):
        for final in (record(ino=22), record(node='node2'), running()):
            with self.subTest(final=final):
                self.assertNotEqual(contract.review_reservation(
                    PINS, ABSENT, record(), final)['state'],
                    'reservation-match-held')

    def test_claim_and_progress(self):
        for before, after in ((record(), running()),
                              (running(), running(2, 13)),
                              (running(), record('completed', 2, 13, WORKER,
                                                 archive_sha256='d' * 64))):
            with self.subTest(before=before, after=after):
                result = transition(before, after)
                self.assertEqual(result['state'], 'transition-match-held')
                self.assertFalse(result['publication_allowed'])

    def test_stale_claim_and_readback(self):
        for changes in (dict(current=record(ino=33)),
                        dict(readback=running(1, 44))):
            with self.subTest(changes=changes):
                self.assertEqual(transition(**changes)['state'],
                                 'changed-held')

    def test_foreign_scope(self):
        for key, value in (('job', 'c' * 32), ('generation', 'd' * 32),
                           ('node', 'node2'), ('caller', 'root@pam')):
            with self.subTest(key=key):
                after = running(**{key: value})
                self.assertEqual(transition(after=after)['state'],
                                 'invalid-held')

    def test_worker_and_revision(self):
        foreign = dict(WORKER, start_ticks=43)
        for before, after in ((record(), running(2)),
                              (record(), record('running', 1, 12, foreign)),
                              (running(), record('running', 2, 13, foreign)),
                              (running(), record()),
                              (record('failed', 2, 13, WORKER), running(3))):
            with self.subTest(before=before, after=after):
                self.assertEqual(transition(before, after)['state'],
                                 'invalid-transition-held')

    def test_metadata_and_directory(self):
        for key, value in (('uid', 1), ('nlink', 2), ('mode', 0o120600),
                           ('ino', True), ('directory_ino', 99)):
            with self.subTest(key=key):
                after = running()
                after['metadata'][key] = value
                self.assertNotEqual(transition(after=after)['state'],
                                    'transition-match-held')

    def test_malformed_records(self):
        for raw in (b'', b' ' * 4097, b'{"a":1,"a":2}', b'[]', b'{"a":NaN}',
                    record()['data'] + b'\n', b'\xff'):
            with self.subTest(raw=raw[:32]):
                current = record()
                current['data'] = raw
                self.assertEqual(transition(current=current)['state'],
                                 'invalid-held')

    def test_cancellation_latched(self):
        marker = cancellation()
        changed = copy.deepcopy(marker)
        changed['metadata']['ino'] += 1
        for first, last in ((marker, ABSENT), (ABSENT, marker),
                            (marker, changed),
                            (None, ABSENT), (ABSENT, None)):
            with self.subTest(first=first, last=last):
                result = transition(cancel_before=first, cancel_after=last)
                self.assertEqual(result['state'], 'cancellation-unknown-held')
                self.assertFalse(result['cleanup_allowed'])
        result = transition(cancel_before=marker,
                            cancel_after=copy.deepcopy(marker))
        self.assertEqual(result['state'], 'cancellation-intent-held')
        self.assertFalse(result['cancellation_confirmed'])

    def test_cancellation_foreign(self):
        for key, value in (('caller', 'root@pam'), ('generation', 'e' * 32),
                           ('intent', 'delete')):
            with self.subTest(key=key):
                row = dict(PINS, schema=contract.SCHEMA, intent='cancel')
                row[key] = value
                marker = snapshot(row, 20)
                result = transition(cancel_before=marker, cancel_after=marker)
                self.assertEqual(result['state'],
                                 'cancellation-unknown-held')

    def test_invalid_pins(self):
        for pins in (dict(PINS, caller='root'), dict(PINS, job='../bad'),
                     dict(PINS, node='a/b'), dict(PINS, generation='x' * 32)):
            with self.subTest(pins=pins), self.assertRaises(ValueError):
                transition(pins=pins)


class SupportPollingTests(unittest.TestCase):
    """Check marker creation and projected polling without persistence."""

    def test_cancel_create_only(self):
        marker = cancellation()
        for prior in (record(), running()):
            with self.subTest(prior=prior):
                result = contract.review_cancellation(
                    PINS, prior, copy.deepcopy(prior), ABSENT, marker,
                    copy.deepcopy(marker), copy.deepcopy(prior))
                self.assertEqual(result['state'], 'cancellation-intent-held')
                self.assertFalse(result['cancellation_confirmed'])
                self.assertFalse(result['cleanup_allowed'])

    def test_cancel_conflict_and_terminal(self):
        marker = cancellation()
        for prior, initial, expected in (
                (running(), marker, 'cancellation-conflict-held'),
                (running(), None, 'cancellation-conflict-held'),
                (record('failed', 2, 13, WORKER), ABSENT, 'terminal-held')):
            with self.subTest(expected=expected, initial=initial):
                result = contract.review_cancellation(
                    PINS, prior, prior, initial, marker, marker, prior)
                self.assertEqual(result['state'], expected)

    def test_cancel_readback(self):
        marker = cancellation()
        changed = copy.deepcopy(marker)
        changed['metadata']['ino'] += 1
        for readback in (changed, ABSENT, None):
            with self.subTest(readback=readback):
                result = contract.review_cancellation(
                    PINS, running(), running(), ABSENT, marker, readback,
                    running())
                self.assertEqual(result['state'], 'cancellation-unknown-held')
        result = contract.review_cancellation(
            PINS, running(), running(2), ABSENT, marker, marker,
            running(2))
        self.assertEqual(result['state'], 'changed-held')
        for final in (running(2), None, running(1, 33)):
            with self.subTest(final=final):
                result = contract.review_cancellation(
                    PINS, running(), running(), ABSENT, marker, marker,
                    final)
                self.assertEqual(result['state'],
                                 'cancellation-unknown-held')

    def test_poll_projection(self):
        row = record('completed', 2, 13, WORKER, archive_sha256='d' * 64)
        result = contract.review_poll(PINS, row, row, ABSENT, ABSENT)
        self.assertEqual(result['reported_state'], 'completed')
        self.assertFalse(result['publication_allowed'])
        for value in (*PINS.values(), 'd' * 64, WORKER['boot_id']):
            self.assertNotIn(value, json.dumps(result))

    def test_poll_withholds_ambiguous(self):
        for final, first, last, expected in (
                (running(2), ABSENT, ABSENT, 'changed-held'),
                (None, ABSENT, ABSENT, 'invalid-held'),
                (running(), ABSENT, cancellation(),
                 'cancellation-unknown-held'),
                (running(), cancellation(), cancellation(),
                 'cancellation-intent-held')):
            with self.subTest(expected=expected):
                result = contract.review_poll(PINS, running(), final,
                                              first, last)
                self.assertEqual(result['state'], expected)
                self.assertNotIn('reported_state', result)
