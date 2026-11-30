"""Lossless, bounded archival of terminal history; never touch current or recovery records."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import stat
KEEP=100
BATCH=32
LIMIT=16*1024*1024


def _bytes(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,'rb') as source:
        info=os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_uid!=os.geteuid() or info.st_mode&0o022 or info.st_size>1048576:raise ValueError('Unsafe history file')
        return source.read(1048577)


def archive_history(directory,terminal):
    directory=Path(directory)
    result={'archived':0,'preserved_unknown':0,'limited':False}
    try:
        if not directory.exists():return result
        if directory.is_symlink():raise ValueError('Unsafe history directory')
        candidates=[]
        for index,target in enumerate(sorted(directory.glob('*.json'))):
            if index>=512:result['limited']=True;return result
            try:
                raw=_bytes(target);data=json.loads(raw)
                if not isinstance(data,dict) or not terminal(data):result['preserved_unknown']+=1;continue
                candidates.append((float(data.get('updated_at') or data.get('created_at') or 0),target,raw))
            except (OSError,ValueError,TypeError):result['preserved_unknown']+=1
        candidates.sort(key=lambda row:(row[0],row[1].name),reverse=True)
        old=candidates[KEEP:KEEP+BATCH]
        if not old:return result
        archive=directory/'archive'
        if archive.is_symlink():raise ValueError('Unsafe history archive')
        archive.mkdir(mode=0o700,exist_ok=True)
        used=0
        for index,entry in enumerate(archive.iterdir()):
            if index>=512 or entry.is_symlink() or not entry.is_file():result['limited']=True;return result
            used+=entry.stat().st_size
        for _,target,raw in old:
            dest=archive/(target.name+'.gz');payload=gzip.compress(raw,mtime=0)
            if used+len(payload)>LIMIT:result['limited']=True;break
            if dest.exists() or dest.is_symlink():
                stored=_bytes(dest)
                import io
                with gzip.GzipFile(fileobj=io.BytesIO(stored)) as stream:
                    if stream.read(1048577)!=raw:raise ValueError('Conflicting history archive; original retained')
            else:
                fd=os.open(dest,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
                with os.fdopen(fd,'wb') as out:out.write(payload);out.flush();os.fsync(out.fileno())
                used+=len(payload)
            if hashlib.sha256(_bytes(target)).digest()!=hashlib.sha256(raw).digest():raise ValueError('History changed; original retained')
            target.unlink();result['archived']+=1
        return result
    except (OSError,ValueError,TypeError) as exc:
        # Current committed operation must never be retried because archival failed.
        result['error']=str(exc);return result
