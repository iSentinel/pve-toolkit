"""Synthetic boot failure impact tests; no native VM or adapter access."""
import unittest

from tools.sriov_boot_impact import assess


def pf(**changes):
    """One failed adapter with a VF that disappeared across reboot."""
    return dict({'pf': '01:00.0', 'state': 'failed',
                 'current_vfs': ['01:00.2'], 'retained_vfs': ['01:00.1'],
                 'identity_complete': True}, **changes)


def vm(vmid=101, devices=None, complete=True):
    """Return a synthetic, externally resolved PCI configuration claim."""
    return {'vmid': vmid, 'pci_devices': [] if devices is None else devices,
            'pci_scope_complete': complete}


class BootImpact(unittest.TestCase):
    """Check conservative scope classification and refusal to grant authority."""

    def test_current_and_disappeared_vfs(self):
        guests = [vm(101, ['01:00.1']), vm(102, ['0000:01:00.2']),
                  vm(103, ['01:00.0']), vm(104, ['02:00.0']), vm(105)]
        result = assess([pf()], guests, scope_complete=True)
        self.assertEqual([r['observation'] for r in result['guests']],
                         ['affected-held'] * 3 + ['no-intersection-observed',
                                                  'no-pci-observed'])
        for key in ('start_allowed', 'release_allowed', 'authority_verified',
                    'global_guest_block_allowed'):
            self.assertIs(result[key], False)

    def test_incomplete_scope(self):
        for row, complete in [(pf(identity_complete=False), True), (pf(), False)]:
            with self.subTest(row=row, complete=complete):
                result = assess([row], [vm(101, ['02:00.0']), vm(102)],
                                scope_complete=complete)
                self.assertEqual([r['observation'] for r in result['guests']],
                                 ['unknown-held', 'no-pci-observed'])

    def test_unresolved_guest_mapping(self):
        result = assess([pf()], [vm(complete=False)], scope_complete=True)
        self.assertEqual(result['guests'][0]['observation'], 'unknown-held')

    def test_nonfailed_pf(self):
        result = assess([pf(state='observed-match')], [vm(devices=['01:00.1'])],
                        scope_complete=True)
        self.assertEqual(result['guests'][0]['observation'], 'no-intersection-observed')
        self.assertFalse(result['start_allowed'])

    def test_each_held_state(self):
        for state in ('failed', 'unknown', 'not-attempted', 'held'):
            with self.subTest(state=state):
                result = assess([pf(state=state)], [vm(devices=['01:00.1'])],
                                scope_complete=True)
                self.assertEqual(result['guests'][0]['observation'], 'affected-held')

    def test_bad_pf_claims(self):
        for rows in ([pf(), pf(pf='0000:01:00.0')], [pf(state='OK')],
                     [pf(current_vfs=['01:00.0'])], [pf(current_vfs=['mapping=x'])],
                     [pf(identity_complete=1)]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                assess(rows, [], scope_complete=True)

    def test_bad_guest_claims(self):
        for guests in ([vm(), vm()], [vm(vmid=True)], [vm(devices=['01:00'])],
                       [vm(devices=['01:00.1', '0000:01:00.1'])], [vm(complete=1)]):
            with self.subTest(guests=guests), self.assertRaises(ValueError):
                assess([pf()], guests, scope_complete=True)
