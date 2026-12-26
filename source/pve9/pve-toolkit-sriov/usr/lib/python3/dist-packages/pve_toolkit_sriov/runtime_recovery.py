"""Durable evidence for interrupted reviewed VF restoration; no automatic rollback."""
import copy
import json
import math
import os
from pathlib import Path
import re
import stat
import time
import uuid
ROOT=Path('/var/lib/pve-toolkit-sriov/runtime-recovery')
PCI=re.compile(r'[a-f0-9]{2}:[a-f0-9]{2}\.[0-7]\Z')


def path(pci):
    pci=pci.lower().removeprefix('0000:')
    if not PCI.fullmatch(pci):raise ValueError('Invalid recovery PF')
    return ROOT/(pci+'.json')


def _validate(data: dict, pci: str) -> None:
    """Require an identity-bound record, including retained VERIFIED records."""
    expected = pci.lower().removeprefix('0000:')
    fields = {'schema', 'id', 'node', 'pci', 'desired', 'original',
              'created_at', 'updated_at', 'phase', 'error'}
    if (not isinstance(data, dict) or set(data) != fields
            or type(data['schema']) is not int or data['schema'] != 1
            or data['pci'] != expected or not isinstance(data['id'], str)
            or not re.fullmatch(r'[a-f0-9]{32}', data['id'])
            or not isinstance(data['node'], str) or not data['node']
            or data['phase'] not in ('PREPARED', 'WRITING', 'FAILED', 'VERIFIED')
            or not isinstance(data['error'], str) or len(data['error']) > 8192):
        raise ValueError('Unknown runtime recovery evidence')
    for key in ('created_at', 'updated_at'):
        value = data[key]
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise ValueError('Invalid runtime recovery timestamp')
    _validate_scope(data, expected)


def _validate_scope(data: dict, pci: str) -> None:
    """Reject a marker belonging to another adapter or malformed VF scope."""
    from .state import PersistedAdapterConfig
    desired, original = data['desired'], data['original']
    if not isinstance(desired, dict) or not isinstance(original, dict):
        raise ValueError('Invalid runtime recovery scope')
    try:
        config = PersistedAdapterConfig(**desired)
        config.validate()
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError('Invalid runtime recovery desired state') from exc
    if (type(config.vf_count) is not int or type(config.reset_vfs) is not bool
            or not isinstance(config.pci, str)
            or config.pci.lower().removeprefix('0000:') != pci
            or str(original.get('pci', '')).lower().removeprefix('0000:') != pci):
        raise ValueError('Invalid runtime recovery adapter identity')
    vfs = original.get('vfs')
    if (not isinstance(vfs, list) or len(vfs) > 255
            or any(not isinstance(v, str) or not PCI.fullmatch(v) for v in vfs)
            or len(set(vfs)) != len(vfs)):
        raise ValueError('Invalid runtime recovery VF identity')


def read(pci):
    """Read bounded regular-file evidence without following the target link."""
    target = path(pci)
    if ROOT.is_symlink():
        raise ValueError('Unsafe runtime recovery directory')
    try:
        fd = os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_nlink != 1 or info.st_mode & 0o077
                or info.st_size > 262144):
            raise ValueError('Unsafe runtime recovery evidence')
        payload = stream.read(262145)
    if len(payload) > 262144:
        raise ValueError('Runtime recovery evidence exceeds limit')
    data = json.loads(payload)
    _validate(data, pci)
    return data


def write(data):
    _validate(data, data['pci'])
    target=path(data['pci']);ROOT.mkdir(parents=True,exist_ok=True,mode=0o700)
    if ROOT.is_symlink() or target.is_symlink():raise ValueError('Unsafe runtime recovery directory')
    payload=(json.dumps(data,sort_keys=True)+'\n').encode()
    if len(payload)>262144:raise ValueError('Runtime recovery evidence exceeds limit')
    temporary=ROOT/('.'+uuid.uuid4().hex+'.tmp');fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    try:
        with os.fdopen(fd,'wb') as out:out.write(payload);out.flush();os.fsync(out.fileno())
        os.replace(temporary,target)
        directory=os.open(ROOT,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(directory)
        finally:os.close(directory)
    finally:temporary.unlink(missing_ok=True)


def pending(pci,node,desired):
    data=read(pci)
    if not data:return None
    # A finished restore of this node does not limit later configurations.
    if data.get('node')==node and data.get('phase')=='VERIFIED':return None
    if data.get('node')!=node or data.get('desired')!=desired or not isinstance(data.get('original'),dict) or not isinstance(data['original'].get('vfs'),list) or any(not PCI.fullmatch(str(v)) for v in data['original']['vfs']):
        raise ValueError('Interrupted VF restore identity or desired configuration changed; manual recovery required')
    return data


def begin(node,data,row):
    old=pending(row['pci'],node,data)
    record=copy.deepcopy(old) if old else {'schema':1,'id':uuid.uuid4().hex,'node':node,'pci':row['pci'].lower().removeprefix('0000:'),'desired':data,'original':row,'created_at':time.time()}
    record.update(phase='WRITING',updated_at=time.time(),error='');write(record);return record


def finish(record,success,error=''):
    current = read(record['pci'])
    if current != record or record.get('phase') != 'WRITING':
        raise ValueError('Runtime recovery receipt changed; preserve current evidence')
    updated = dict(record, phase='VERIFIED' if success else 'FAILED',
                   updated_at=time.time(), error=str(error)[:8192])
    write(updated)
