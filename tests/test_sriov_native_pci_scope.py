"""Synthetic normalized native resolver results; no PCI or VM mutations."""
import unittest

from tools.sriov_guest_start_review import review_guest
from tools.sriov_native_pci_scope import project


def claim(slots=None, **changes):
    """Construct an observation of an effective guest config."""
    result = {'node': 'lab1', 'slots_complete': True, 'args_absent': True,
              'overrides_absent': True, 'slots': [] if slots is None else slots}
    result.update(changes)
    return result


def slot(alternatives, name='hostpci0', resolved=True):
    """Construct native parser alternatives for one present slot."""
    return {'slot': name, 'resolved': resolved, 'alternatives': alternatives}


class NativePciScope(unittest.TestCase):
    """Check conservative projection of native parser claims."""

    def test_union_alternatives_and_multifunction(self):
        result = project(claim([slot([['01:00.0', '01:00.1'], ['02:00.0']])]),
                         target_node='lab1')
        self.assertEqual(result, {'devices': ['0000:01:00.0', '0000:01:00.1',
                                              '0000:02:00.0'], 'complete': True})

    def test_unselected_alternative_still_affected(self):
        pci = project(claim([slot([['02:00.0'], ['01:00.1']])]), target_node='lab1')
        pf = {'pf': '01:00.0', 'state': 'failed', 'current_vfs': [],
              'retained_vfs': ['01:00.1'], 'identity_complete': True}
        result = review_guest([pf], 100, pci, pci, scope_complete=True)
        self.assertEqual(result['guests'][0]['observation'], 'affected-held')
        self.assertFalse(result['start_allowed'])

    def test_unresolved_slot_preserves_other_slots(self):
        pci = project(claim([slot([], resolved=False),
                             slot([['02:00.0']], name='hostpci1')]), target_node='lab1')
        self.assertEqual(pci, {'devices': ['0000:02:00.0'], 'complete': False})

    def test_incomplete_empty_scope_is_unknown(self):
        for flag in ('slots_complete', 'args_absent', 'overrides_absent'):
            with self.subTest(flag=flag):
                pci = project(claim(**{flag: False}), target_node='lab1')
                result = review_guest([], 100, pci, pci, scope_complete=True)
                self.assertEqual(result['guests'][0]['observation'], 'unknown-held')

    def test_destination_needs_own_resolution(self):
        pci = project(claim([slot([['01:00.0']])]), target_node='lab2')
        self.assertEqual(pci, {'devices': [], 'complete': False})

    def test_malformed_slots_rejected(self):
        for rows in ([slot([])], [slot([[]])], [slot([['01:00.0']], resolved=False)],
                     [slot([['01:00.0']], name='hostpci16')],
                     [slot([['01:00.0']]), slot([['02:00.0']])],
                     [slot([['mapping=nic']])]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                project(claim(rows), target_node='lab1')

    def test_invalid_flags_and_node(self):
        for bad in (claim(slots_complete=1), claim(node='../../node'),
                    claim(args_absent=None)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                project(bad, target_node='lab1')
