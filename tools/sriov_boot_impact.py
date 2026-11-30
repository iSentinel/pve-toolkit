"""Offline, advisory guest impact assessment after an SR-IOV restore failure."""
from __future__ import annotations

import re

PCI = re.compile(r'(?:(?:[0-9a-f]{4}):)?[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]')
PF_STATES = ('observed-match', 'failed', 'unknown', 'not-attempted', 'held')


def _devices(values: list[str]) -> set[str]:
    """Normalize exact PCI identities; unresolved mappings are not identities."""
    if not isinstance(values, list) or len(values) > 4096:
        raise ValueError('Invalid PCI observation list')
    result = set()
    for value in values:
        if not isinstance(value, str) or not PCI.fullmatch(value):
            raise ValueError('Invalid PCI identity')
        result.add(value if len(value) == 12 else '0000:' + value)
    if len(result) != len(values):
        raise ValueError('Duplicate PCI identity')
    return result


def _affected(pfs: list[dict], scope_complete: bool) -> tuple[set[str], bool]:
    """Union current and retained VF identities for every uncertain PF."""
    if type(scope_complete) is not bool or not isinstance(pfs, list):
        raise ValueError('Invalid PF scope')
    if len(pfs) > 4096:
        raise ValueError('PF scope exceeds limit')
    affected, seen, vf_owners = set(), set(), {}
    complete = scope_complete
    for row in pfs:
        if not isinstance(row, dict) or set(row) != {
                'pf', 'state', 'current_vfs', 'retained_vfs', 'identity_complete'}:
            raise ValueError('Invalid PF observation')
        pf = _devices([row['pf']]).pop()
        if pf in seen or row['state'] not in PF_STATES:
            raise ValueError('Invalid or duplicate PF state')
        seen.add(pf)
        if type(row['identity_complete']) is not bool:
            raise ValueError('Invalid PF completeness')
        identities = _devices(row['current_vfs']) | _devices(row['retained_vfs'])
        if pf in identities:
            raise ValueError('PF listed as its own VF')
        for vf in identities:
            if vf in vf_owners and vf_owners[vf] != pf:
                raise ValueError('Conflicting VF ownership')
            vf_owners[vf] = pf
        complete = complete and row['identity_complete']
        if row['state'] != 'observed-match' or not row['identity_complete']:
            affected.update(identities | {pf})
    if seen & vf_owners.keys():
        raise ValueError('Conflicting PF/VF identities')
    return affected, complete


def assess(pfs: list[dict], guests: list[dict], *, scope_complete: bool) -> dict:
    """Classify claims only; never authorize guest start or change boot policy."""
    affected, complete = _affected(pfs, scope_complete)
    if not isinstance(guests, list) or len(guests) > 100000:
        raise ValueError('Invalid guest scope')
    rows, seen = [], set()
    for guest in guests:
        if not isinstance(guest, dict) or set(guest) != {
                'vmid', 'pci_devices', 'pci_scope_complete'}:
            raise ValueError('Invalid guest observation')
        vmid = guest['vmid']
        if type(vmid) is not int or not 100 <= vmid <= 999999999 or vmid in seen:
            raise ValueError('Invalid or duplicate VMID')
        seen.add(vmid)
        if type(guest['pci_scope_complete']) is not bool:
            raise ValueError('Invalid guest completeness')
        devices = _devices(guest['pci_devices'])
        matches = sorted(devices & affected)
        if matches:
            result = 'affected-held'
        elif not guest['pci_scope_complete'] or (devices and not complete):
            result = 'unknown-held'
        elif not devices:
            result = 'no-pci-observed'
        else:
            result = 'no-intersection-observed'
        rows.append({'vmid': vmid, 'observation': result, 'matches': matches})
    return {'affected_pci': sorted(affected), 'pf_scope_complete': complete,
            'guests': sorted(rows, key=lambda row: row['vmid']),
            'authority_verified': False, 'start_allowed': False,
            'release_allowed': False, 'global_guest_block_allowed': False}
