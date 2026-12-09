"""Read-only review of the fixed VM117 offline installation boundary."""
from __future__ import annotations

import hashlib
import json
import re

SCHEMA = 'pve-toolkit/qa-offline-install-admission/1'
VM_DISK = '/dev/pve/vm-117-disk-0'
ISO = '/var/lib/vz/template/iso/proxmox-ve_9.3-1.iso'
DISK_BYTES = 32 * 1024**3
CONFIG = 'db673f7fba37d9fd4ec103f7ac93f1731cb35ffce055910cd546e7efc955d62f'
ARGV = 'aba694a3525613ad90bbe9f365be7539ca1bde22cf5a10693635313c95ed8192'
MEDIA = 'cc4fc97b9ac3a5712ad5b665195753571923a18e11f5c2ebb113fdc29a50bd36'
EULA = '29d22bca021a8ab0f18b360137a69775026769a027c7ec8cd3b1d447b5cded5b'
PARENT = 'b55a81b8a27733c1d732da87b06d4f5dfa04161d42eab305f1774d4c0dc0e75f'
NIC = 'hubport,id=pvetkqa117,hubid=117'
NET_DEVICE = ('virtio-net-pci,id=pvetkqa117nic,netdev=pvetkqa117,'
              'mac=02:00:00:00:01:17')


def _args(tokens: list, flag: str) -> list:
    return [tokens[i + 1] for i, value in enumerate(tokens) if value == flag]


def _block(raw: str, node: str, path: str, read_only: bool) -> bool:
    top = json.loads(raw)
    middle = top['file']
    leaf = middle['file']
    return (top['node-name'] == node and top['driver'] == 'throttle'
            and middle['driver'] == 'raw'
            and leaf['driver'] == ('file' if read_only else 'host_device')
            and leaf['filename'] == path and 'file' not in leaf
            and all(part['read-only'] is read_only
                    for part in (top, middle, leaf)))


def _topology(tokens: list) -> bool:
    if (type(tokens) is not list or len(tokens) > 1024
            or not all(type(t) is str and len(t) < 16384 for t in tokens)):
        return False
    blocks = _args(tokens, '-blockdev')
    devices = _args(tokens, '-device')
    attachments = [v for v in devices if re.search(r'(?:^|,)drive=', v)]
    return (len(blocks) == 2 and not _args(tokens, '-drive')
            and _block(blocks[0], 'drive-ide2', ISO, True)
            and _block(blocks[1], 'drive-scsi0', VM_DISK, False)
            and len(attachments) == 2
            and attachments[0].startswith('ide-cd,')
            and ',drive=drive-ide2,' in attachments[0]
            and attachments[1].startswith('scsi-hd,')
            and ',drive=drive-scsi0,' in attachments[1]
            and _args(tokens, '-cpu') == ['host,+kvm_pv_eoi,+kvm_pv_unhalt']
            and _args(tokens, '-netdev') == [NIC]
            and [v for v in devices if 'netdev=' in v] == [NET_DEVICE]
            and not any(v in tokens for v in ('-net', '-nic', '-hda', '-hdb',
                                              '-cdrom', '-snapshot'))
            and tokens.count('-nodefaults') == 1)


def _held(state: str) -> dict:
    return dict(schema=SCHEMA, state=state, execution_allowed=False,
                eula_accepted=False, disk_write_allowed=False,
                credential_delivery_verified=False, native_verified=False,
                publication_allowed=False)


def review(sample: dict) -> dict:
    """Review exact pinned observations; never authorize a guest operation."""
    expected = dict(config_sha256=CONFIG, parent_sha256=PARENT,
                    iso_sha256=MEDIA, eula_sha256=EULA, eula_bytes=4468,
                    vmid=117, stopped=True, pending=False,
                    target_runtime_absent=True, conflicting_tasks=False,
                    disk_bytes=DISK_BYTES, disk_is_block=True, disk_ro=False,
                    disk_path=VM_DISK, target_volume_count=1)
    try:
        if type(sample) is not dict or sample.keys() != expected.keys() | {'argv'}:
            raise ValueError('shape')
        if not all(type(sample[k]) is type(v) and sample[k] == v
                   for k, v in expected.items()):
            raise ValueError('claim')
        argv = sample['argv']
        if not _topology(argv):
            raise ValueError('topology')
        if hashlib.sha256(json.dumps(argv, separators=(',', ':')).encode()
                          ).hexdigest() != ARGV:
            raise ValueError('argv pin')
    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
        return _held('invalid-admission-held')
    return _held('exact-admission-claims-match-held')
