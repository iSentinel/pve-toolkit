"""Durable evidence for interrupted reviewed VF restoration; no automatic rollback."""
import copy
import json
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


def read(pci):
    target=path(pci)
    if not target.exists() and not target.is_symlink():return None
    if ROOT.is_symlink() or target.is_symlink():raise ValueError('Unsafe runtime recovery directory')
    fd=os.open(target,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd) as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_nlink!=1 or info.st_mode&0o077 or info.st_size>262144:raise ValueError('Unsafe runtime recovery evidence')
        data=json.load(stream)
    if not isinstance(data,dict) or data.get('schema')!=1 or data.get('pci')!=pci.lower().removeprefix('0000:') or not re.fullmatch(r'[a-f0-9]{32}',str(data.get('id',''))) or data.get('phase') not in {'PREPARED','WRITING','FAILED','VERIFIED'}:
        raise ValueError('Unknown runtime recovery evidence')
    return data


def write(data):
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
    if not data or data['phase']=='VERIFIED':return None
    if data.get('node')!=node or data.get('desired')!=desired or not isinstance(data.get('original'),dict) or not isinstance(data['original'].get('vfs'),list) or any(not PCI.fullmatch(str(v)) for v in data['original']['vfs']):
        raise ValueError('Interrupted VF restore identity or desired configuration changed; manual recovery required')
    return data


def begin(node,data,row):
    old=pending(row['pci'],node,data)
    record=copy.deepcopy(old) if old else {'schema':1,'id':uuid.uuid4().hex,'node':node,'pci':row['pci'].lower().removeprefix('0000:'),'desired':data,'original':row,'created_at':time.time()}
    record.update(phase='WRITING',updated_at=time.time(),error='');write(record);return record


def finish(record,success,error=''):
    record.update(phase='VERIFIED' if success else 'FAILED',updated_at=time.time(),error=str(error)[:8192]);write(record)
