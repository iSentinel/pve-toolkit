"""Review normalized guest startup claims; never install or authorize a hook."""
from __future__ import annotations

import re

from tools.sriov_boot_impact import _devices, assess

DIGEST = re.compile(r'[0-9a-f]{64}')
SNIPPET = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]*:snippets/[A-Za-z0-9][A-Za-z0-9_.-]*')


def _pci_claim(claim: dict) -> tuple[set[str], bool]:
    """Validate a resolved scope; native mapping resolution is external."""
    if not isinstance(claim, dict) or set(claim) != {'devices', 'complete'}:
        raise ValueError('Invalid PCI scope claim')
    if type(claim['complete']) is not bool:
        raise ValueError('Invalid PCI completeness')
    return _devices(claim['devices']), claim['complete']


def guest_scope(vmid: int, current: dict, pending: dict | None) -> dict:
    """Union current and effective pending PCI claims, never discard known risk.

    Pending must describe the effective pending configuration, not a raw delta.
    None means pending state was not established, not that it is absent.
    """
    if type(vmid) is not int or not 100 <= vmid <= 999999999:
        raise ValueError('Invalid VMID')
    devices, complete = _pci_claim(current)
    if pending is None:
        complete = False
    else:
        pending_devices, pending_complete = _pci_claim(pending)
        devices |= pending_devices
        complete = complete and pending_complete
    return {'vmid': vmid, 'pci_devices': sorted(devices),
            'pci_scope_complete': complete}


def _hook_claim(claim: dict, expected_volid: str, expected_sha256: str) -> str:
    """Classify a hook claim; matching bytes are not ownership authority."""
    if not isinstance(claim, dict) or set(claim) != {'known', 'volid', 'sha256'}:
        raise ValueError('Invalid hook claim')
    known, volid, digest = claim['known'], claim['volid'], claim['sha256']
    if type(known) is not bool:
        raise ValueError('Invalid hook observation')
    if not known:
        if volid is not None or digest is not None:
            raise ValueError('Contradictory hook observation')
        return 'unknown-held'
    if volid is None:
        if digest is not None:
            raise ValueError('Digest without hook')
        return 'absent-observed'
    if not isinstance(volid, str) or not SNIPPET.fullmatch(volid):
        raise ValueError('Invalid snippet identity')
    if digest is not None and (not isinstance(digest, str) or not DIGEST.fullmatch(digest)):
        raise ValueError('Invalid hook digest')
    if volid != expected_volid:
        return 'foreign-held'
    if digest != expected_sha256:
        return 'unverified-held'
    return 'candidate-match-held'


def review_hooks(current: dict, pending: dict, *, expected_volid: str,
                 expected_sha256: str) -> dict:
    """Review both effective hook claims without adopting or replacing either."""
    if not isinstance(expected_volid, str) or not SNIPPET.fullmatch(expected_volid):
        raise ValueError('Invalid pinned snippet identity')
    if not isinstance(expected_sha256, str) or not DIGEST.fullmatch(expected_sha256):
        raise ValueError('Invalid pinned snippet digest')
    return {'current': _hook_claim(current, expected_volid, expected_sha256),
            'pending': _hook_claim(pending, expected_volid, expected_sha256),
            'ownership_verified': False, 'install_allowed': False,
            'replace_allowed': False, 'remove_allowed': False,
            'start_allowed': False}


def review_guest(pfs: list[dict], vmid: int, current_pci: dict,
                 pending_pci: dict | None, *, scope_complete: bool) -> dict:
    """Combine effective PCI scope with advisory boot impact assessment."""
    scope = guest_scope(vmid, current_pci, pending_pci)
    return assess(pfs, [scope], scope_complete=scope_complete)
