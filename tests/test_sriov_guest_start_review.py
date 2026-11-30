"""Synthetic guest startup claims; no hook installation or VM actions."""
import unittest

from tools.sriov_guest_start_review import guest_scope, review_guest, review_hooks

VOLID = 'local:snippets/pve-toolkit-guard.py'
DIGEST = 'a' * 64


def pci(devices=(), complete=True):
    """An externally resolved effective PCI claim."""
    return {'devices': list(devices), 'complete': complete}


def hook(volid=None, digest=None, known=True):
    """An externally observed effective hook claim."""
    return {'known': known, 'volid': volid, 'sha256': digest}


def pf(address='01:00.0', current=('01:00.2',), retained=('01:00.1',)):
    """A failed adapter and observed VF identities."""
    return {'pf': address, 'state': 'failed', 'current_vfs': list(current),
            'retained_vfs': list(retained), 'identity_complete': True}


class GuestStartupReview(unittest.TestCase):
    """Conservative handling of native startup observation claims."""

    def test_union_current_and_effective_pending(self):
        result = guest_scope(101, pci(['01:00.1']), pci(['0000:01:00.1', '02:00.0']))
        self.assertEqual(result['pci_devices'], ['0000:01:00.1', '0000:02:00.0'])
        self.assertTrue(result['pci_scope_complete'])

    def test_pending_removal_does_not_hide_current_risk(self):
        result = review_guest([pf()], 101, pci(['01:00.1']), pci(), scope_complete=True)
        self.assertEqual(result['guests'][0]['observation'], 'affected-held')
        self.assertFalse(result['start_allowed'])

    def test_pending_addition_is_observed(self):
        result = review_guest([pf()], 101, pci(), pci(['01:00.2']), scope_complete=True)
        self.assertEqual(result['guests'][0]['observation'], 'affected-held')

    def test_unresolved_pending_never_reports_no_pci(self):
        for pending in (None, pci(complete=False)):
            with self.subTest(pending=pending):
                result = review_guest([pf()], 101, pci(), pending, scope_complete=True)
                self.assertEqual(result['guests'][0]['observation'], 'unknown-held')

    def test_no_pci_observation(self):
        result = review_guest([pf()], 101, pci(), pci(), scope_complete=True)
        self.assertEqual(result['guests'][0]['observation'], 'no-pci-observed')
        self.assertFalse(result['start_allowed'])

    def test_conflicting_topology_is_rejected(self):
        for other in (pf('02:00.0', ['01:00.1'], []), pf('01:00.1', [], [])):
            with self.subTest(other=other), self.assertRaises(ValueError):
                review_guest([pf(), other], 101, pci(), pci(), scope_complete=True)

    def test_hook_observations_never_grant_authority(self):
        for claim, expected in (
            (hook(), 'absent-observed'),
            (hook(known=False), 'unknown-held'),
            (hook('local:snippets/other.py', DIGEST), 'foreign-held'),
            (hook(VOLID), 'unverified-held'),
            (hook(VOLID, 'b' * 64), 'unverified-held'),
            (hook(VOLID, DIGEST), 'candidate-match-held'),
        ):
            with self.subTest(expected=expected):
                result = review_hooks(claim, hook(), expected_volid=VOLID,
                                      expected_sha256=DIGEST)
                self.assertEqual(result['current'], expected)
                self.assertEqual(result['pending'], 'absent-observed')
                for key in ('ownership_verified', 'install_allowed', 'replace_allowed',
                            'remove_allowed', 'start_allowed'):
                    self.assertIs(result[key], False)

    def test_pending_foreign_hook_is_retained_in_review(self):
        result = review_hooks(hook(VOLID, DIGEST), hook('local:snippets/other.py'),
                              expected_volid=VOLID, expected_sha256=DIGEST)
        self.assertEqual(result['pending'], 'foreign-held')
        self.assertFalse(result['replace_allowed'])

    def test_malformed_claims_rejected(self):
        for claim in (hook(digest=DIGEST), hook(VOLID, known=False),
                      hook('local:snippets/../bad'), hook(VOLID, 'invalid')):
            with self.subTest(claim=claim), self.assertRaises(ValueError):
                review_hooks(claim, hook(), expected_volid=VOLID, expected_sha256=DIGEST)
        with self.assertRaises(ValueError):
            guest_scope(101, pci(['mapping=nic']), pci())
