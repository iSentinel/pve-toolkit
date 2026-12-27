#!/usr/bin/python3
"""Bounded native PVE peer SSH diagnosis. Repair publishes only verified local keys after explicit preview; no keyscan."""
from __future__ import annotations
import argparse
import base64
import os
import time
import uuid
from maintenance_history import archive_history
from maintenance_state import digest, read, write
import hashlib
import json
from pathlib import Path
import re
import socket
import subprocess
from support_redaction import redact_text

NODES = Path('/etc/pve/nodes')
BRIDGE = Path(__file__).with_name('cluster_bridge.pl')
NODE_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,62}')


def run(argv: list[str], timeout: int = 8) -> subprocess.CompletedProcess:
    """No shell, bounded duration, batch environment; no untrusted argv commands."""
    from perf_process import run as bounded_run
    return bounded_run(argv, timeout)


def pin_hash(node: str) -> str:
    """Hash public native pin metadata without emitting the key or touching it."""
    try:
        with (NODES / node / 'ssh_known_hosts').open('rb') as stream:
            data = stream.read(65537)
        if len(data) > 65536 or not data.strip():
            return ''
        return hashlib.sha256(data).hexdigest()
    except OSError:
        return ''


def inventory() -> dict:
    """Read current cluster membership and pin presence, without SSH authentication."""
    source = socket.gethostname().split('.')[0]
    result = run(['/usr/bin/pvesh', 'get', '/cluster/resources', '--type', 'node', '--output-format', 'json'])
    if result.returncode:
        raise RuntimeError('Cluster API inventory unavailable: ' + redact_text(result.stderr[:4000]))
    rows = json.loads(result.stdout)
    if not isinstance(rows, list) or not rows or any(not isinstance(r, dict) or not isinstance(r.get('node'), str) or not NODE_RE.fullmatch(r['node']) for r in rows):
        raise ValueError('Invalid cluster node inventory')
    if source not in [r['node'] for r in rows] or len({r['node'] for r in rows}) != len(rows):
        raise ValueError('Local identity or cluster membership is inconsistent')
    peers = []
    for row in sorted(rows, key=lambda r: r['node']):
        node = row['node']
        if node == source:
            continue
        pin = pin_hash(node)
        online = row.get('status') == 'online'
        payload = {'source': source, 'peer': node, 'online': online, 'pin_sha256': pin}
        peers.append({**payload, 'fingerprint': hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest(),
                      'state': 'Unknown' if online else 'Unavailable',
                      'pin': 'Present' if pin else 'Legacy or unavailable',
                      'reason': 'Not tested. Native pin presence does not prove authentication.' if online else 'Peer is offline; no SSH probe permitted.'})
    return {'ok': True, 'source': source, 'read_only': True, 'peers': peers,
            'guidance': 'Run an explicit directed check. Reverse trust requires a separate check from the peer. No keys are edited.'}


def classify_error(message: str) -> tuple[str, str]:
    """Classify proven failures; ambiguous authentication never invents server policy."""
    text = message.lower()
    if 'remote host identification has changed' in text or 'host key verification failed' in text or 'offending' in text and 'key' in text:
        return 'host-key', 'Verify the peer identity and native PVE host-key pin before repair. Do not delete keys or accept an unverified key.'
    if 'permission denied' in text or 'authentication failed' in text:
        return 'authentication', 'Public-key authentication was rejected. Check the selected key, authorized_keys and effective root login policy on the peer; the client cannot distinguish these causes.'
    if any(v in text for v in ('no route to host', 'connection timed out', 'connection refused', 'network is unreachable', 'could not resolve hostname', 'timeout')):
        return 'unreachable', 'Check the cluster peer address, routing, firewall and SSH listener before retrying.'
    return 'unknown', 'Inspect retained SSH task details and peer SSH service logs; no repair or retry was performed.'


def probe(peer: str, expected: str) -> dict:
    """Authenticate only to a current online PVE peer and run fixed /bin/true."""
    if not isinstance(peer, str) or not NODE_RE.fullmatch(peer) or peer == 'localhost' or not re.fullmatch(r'[a-f0-9]{64}', expected or ''):
        raise ValueError('Invalid peer or expected inventory fingerprint')
    current = inventory()
    matches = [r for r in current['peers'] if r['peer'] == peer]
    if len(matches) != 1 or not matches[0]['online'] or matches[0]['fingerprint'] != expected:
        raise ValueError('Peer identity/state changed; refresh SSH inventory before a new check')
    bridge = run(['/usr/bin/perl', str(BRIDGE), 'ssh-command', peer])
    if bridge.returncode:
        return {'ok': False, 'source': current['source'], 'peer': peer, 'state': 'Unknown', 'code': 'native-identity',
                'error': 'Native PVE SSH command resolution failed: ' + redact_text(bridge.stderr[:4000]),
                'guidance': 'Check native cluster membership/address/SSHInfo availability. SSH was not attempted.'}
    command = json.loads(bridge.stdout)
    if not isinstance(command, list) or not command or command[0] != '/usr/bin/ssh' or any(not isinstance(v, str) or '\x00' in v for v in command):
        raise ValueError('Invalid native SSH command')
    # Native bridge owns the peer/IP/pin; extra client options precede its destination.
    command[1:1] = ['-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes', '-o', 'PreferredAuthentications=publickey',
                    '-o', 'PasswordAuthentication=no', '-o', 'KbdInteractiveAuthentication=no', '-o', 'NumberOfPasswordPrompts=0',
                    '-o', 'ConnectionAttempts=1', '-o', 'ConnectTimeout=5']
    try:
        result = run(command + ['/bin/true'], 12)
        message = redact_text((result.stderr or result.stdout)[:8000])
        success = result.returncode == 0
    except subprocess.TimeoutExpired:
        message, success = 'SSH probe timed out after 12 seconds', False
    code, guidance = ('healthy', 'This direction passed at the time of the check; run a separate reverse check from the peer.') if success else classify_error(message)
    return {'ok': success, 'source': current['source'], 'peer': peer, 'state': 'Healthy' if success else 'Unavailable',
            'code': code, 'error': '' if success else message, 'guidance': guidance, 'read_only_remote_command': '/bin/true',
            'configuration_changed': False, 'host_keys_accepted': False}


PVE = Path('/etc/pve')
ROOT_SSH = Path('/root/.ssh')
HOST_PRIVATE = Path('/etc/ssh/ssh_host_rsa_key')
RECEIPTS = PVE / 'priv/pve-toolkit/ssh-repair'


def public_key(path):
    raw = path.read_text().strip().split()
    if len(raw)<2 or raw[0]!='ssh-rsa':
        raise ValueError('Native PVE RSA public key unavailable or malformed')
    blob = base64.b64decode(raw[1], validate=True)
    if not 256<=len(blob)<=16384 or blob[:11] != b'\x00\x00\x00\x07ssh-rsa':
        raise ValueError('Invalid RSA key encoding')
    return ' '.join(raw[:2])


def _checked_key(private):
    public = public_key(Path(str(private)+'.pub'))
    result = run(['/usr/bin/ssh-keygen', '-y', '-P', '', '-f', str(private)], 8)
    if result.returncode or result.stdout.strip()!=public:
        raise ValueError('Public key does not match the existing local private key')
    return public


def _bounded_bytes(path):
    if path.is_symlink():
        raise ValueError('Unexpected symlink: '+str(path))
    if not path.exists():
        return b''
    with path.open('rb') as stream:
        value=stream.read(1048577)
    if len(value)>1048576:
        raise ValueError('SSH metadata exceeds limit')
    return value


def repair_preview(verifier):
    current=inventory(); node=current['source']
    if not NODE_RE.fullmatch(verifier or '') or verifier==node:
        raise ValueError('Select an explicit different cluster verifier')
    peers={r['peer']:r for r in current['peers']}
    if verifier not in peers or not peers[verifier]['online']:
        raise ValueError('Verifier is not an online cluster peer')
    members=read(PVE/'.members')
    if members.get('nodename')!=node or members.get('cluster',{}).get('quorate')!=1 or any(members.get('nodelist',{}).get(n,{}).get('online')!=1 for n in (node,verifier)):
        raise ValueError('Authoritative cluster identity/quorum unavailable')
    if not (ROOT_SSH/'authorized_keys').is_symlink() or (ROOT_SSH/'authorized_keys').resolve()!= (PVE/'priv/authorized_keys').resolve():
        raise ValueError('Native shared authorized_keys symlink is required; it will not be replaced')
    host=_checked_key(HOST_PRIVATE); auth=_checked_key(ROOT_SSH/'id_rsa')
    sshd=run(['/usr/sbin/sshd','-T'],8)
    if sshd.returncode or 'hostkey '+str(HOST_PRIVATE) not in sshd.stdout.splitlines():
        raise ValueError('Effective sshd configuration does not enable the verified RSA host key')
    pin=_bounded_bytes(NODES/node/'ssh_known_hosts'); keys=_bounded_bytes(PVE/'priv/authorized_keys')
    plan={'node':node,'verifier':verifier,'host_key':host,'auth_key':auth,
          'members':members,'verifier_pin':peers[verifier]['pin_sha256'],
          'pin_before':pin.decode(),'authorized_before':keys.decode()}
    for line in keys.decode().splitlines():
        if auth.split()[1] in line.split() and line.strip().split()[:2]!=auth.split():
            raise ValueError('Existing authorization for this key has restrictions; repair will not bypass them')
    if len(json.dumps(plan, sort_keys=True).encode())>524288:
        raise ValueError("SSH repair evidence exceeds safe size; no keys were changed")
    fingerprint=digest(plan)
    pending=read(RECEIPTS/(node+'.json')) if (RECEIPTS/(node+'.json')).exists() else None
    pending=bool(pending and pending.get('phase') not in {'VERIFIED'})
    return {'ok':True,'node':node,'verifier':verifier,'fingerprint':fingerprint,
            'host_fingerprint':key_fingerprint(host),'auth_fingerprint':key_fingerprint(auth),
            'pin_change':pin.decode().strip()!=node+' '+host,
            'auth_change':not any(line.strip().split()[:2]==auth.split() for line in keys.decode().splitlines()),
            'eligible':not pending,'pending_verification':pending,'plan':plan}


def key_fingerprint(key):
    return 'SHA256:'+base64.b64encode(hashlib.sha256(base64.b64decode(key.split()[1])).digest()).decode().rstrip('=')


def _atomic_metadata(path, payload):
    # pmxcfs ownership/modes are managed by PVE, as for native SSH pin publication.
    temporary=path.with_name('.swssh-'+uuid.uuid4().hex)
    with temporary.open('x') as stream:
        stream.write(payload); stream.flush(); os.fsync(stream.fileno())
    try:
        os.replace(temporary,path)
    finally:
        temporary.unlink(missing_ok=True)


def repair_write(verifier, expected):
    """Called only by the fixed bridge inside the native cluster domain lock."""
    preview=repair_preview(verifier)
    if not preview['eligible'] or expected!=preview['fingerprint']:
        raise ValueError('Repair preview changed or a previous repair still needs verification')
    plan=preview['plan']; node=preview['node']; path=RECEIPTS/(node+'.json')
    previous=read(path) if path.exists() else None
    if previous and previous.get('phase')=='VERIFIED' and previous.get('verifier')==verifier and not preview['pin_change'] and not preview['auth_change']:
        return {'ok':True,'node':node,'phase':'VERIFIED','operation_id':previous['operation_id'],'unchanged':True}

    record={'operation_id':uuid.uuid4().hex,'node':node,'verifier':verifier,'phase':'WRITE_STARTED',
            'created_at':time.time(),'plan':plan,'fingerprint':expected}
    if path.exists():write(RECEIPTS/'history'/(node+'-'+record['operation_id']+'.json'),read(path))
    write(path,record)
    try:
        if preview['pin_change']:
            if _bounded_bytes(NODES/node/'ssh_known_hosts').decode()!=plan['pin_before']: raise ValueError('Native pin changed concurrently')
            _atomic_metadata(NODES/node/'ssh_known_hosts',node+' '+plan['host_key']+'\n')
        if preview['auth_change']:
            old=plan['authorized_before']
            if _bounded_bytes(PVE/'priv/authorized_keys').decode()!=old: raise ValueError('Shared authorized_keys changed concurrently')
            _atomic_metadata(PVE/'priv/authorized_keys',old+('\n' if old and not old.endswith('\n') else '')+plan['auth_key']+' pve-toolkit-verified-'+node+'\n')
        record['phase']='APPLIED_UNVERIFIED'
    except Exception as exc:
        record.update(phase='PARTIAL_OR_UNKNOWN',error=redact_text(str(exc)))
        raise
    finally:
        write(path,record)
    return {'ok':True,'node':node,'phase':record['phase'],'operation_id':record['operation_id'],'history':archive_history(RECEIPTS/'history',lambda r:r.get('phase')=='VERIFIED')}


def reverse_check(peer):
    current=inventory(); row=next((r for r in current['peers'] if r['peer']==peer),None)
    if not row:
        raise ValueError('Reverse peer is not a current member')
    return probe(peer,row['fingerprint'])


def repair_verify(verifier):
    """Verify both directed authentications; no writes to trust on retry."""
    current=inventory(); node=current['source']; path=RECEIPTS/(node+'.json')
    record=read(path)
    if record.get('node')!=node or record.get('verifier')!=verifier:
        raise ValueError('Retained repair verifier does not match')
    preview=repair_preview(verifier); plan=record['plan']
    if preview['plan']['host_key']!=plan['host_key'] or preview['plan']['auth_key']!=plan['auth_key']:
        raise ValueError('Local keys changed after repair; preserve evidence and investigate')
    if preview['pin_change'] or preview['auth_change']:
        raise ValueError('Expected local keys are not both published; retained partial repair needs review')
    forward=reverse_check(verifier); backward={'ok':False,'error':'Forward direction is not healthy'}
    if forward['ok']:
        cmd=run(['/usr/bin/perl',str(BRIDGE),'ssh-command',verifier])
        if cmd.returncode:
            raise RuntimeError('Native SSH command resolution failed')
        argv=json.loads(cmd.stdout)
        result=run(argv+['/usr/bin/python3','/usr/share/pve-toolkit/ssh_trust.py','reverse-check','--peer',node],25)
        if not result.returncode:
            backward=json.loads(result.stdout)
            if backward.get('source')!=verifier or backward.get('peer')!=node:
                raise ValueError('Reverse SSH response identity mismatch')
        else:
            backward={'ok':False,'error':redact_text(result.stderr[:4000])}
    ok=forward['ok'] is True and backward.get('ok') is True
    record.update(phase='VERIFIED' if ok else 'APPLIED_UNVERIFIED',checked_at=time.time(),forward=forward,reverse=backward)
    write(path,record)
    return {'ok':ok,'node':node,'verifier':verifier,'phase':record['phase'],'forward':forward,'reverse':backward,
            'operation_id':record['operation_id'],'error':'' if ok else 'SSH repair is applied but reciprocal verification failed; no automatic key rollback or retry.'}


def repair(verifier,expected):
    preview=repair_preview(verifier)
    if preview['fingerprint']!=expected or not preview['eligible']:
        raise ValueError('Refresh repair preview and confirm the current target')
    result=run(['/usr/bin/perl',str(BRIDGE),'ssh-repair',verifier,expected],40)
    if result.returncode:
        raise RuntimeError(redact_text(result.stderr[:8000]))
    return repair_verify(verifier)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('inventory')
    for action in ['repair-preview','repair','repair-write','repair-verify']:
        item=sub.add_parser(action); item.add_argument('--verifier',required=True)
        if action in {'repair','repair-write'}: item.add_argument('--expected',required=True)
    reverse=sub.add_parser('reverse-check');reverse.add_argument('--peer',required=True)
    test = sub.add_parser('probe'); test.add_argument('--peer', required=True); test.add_argument('--expected', required=True)
    args = parser.parse_args()
    try:
        if args.action=='inventory': data=inventory()
        elif args.action=='probe': data=probe(args.peer,args.expected)
        elif args.action=='reverse-check': data=reverse_check(args.peer)
        elif args.action=='repair-preview':
            data=repair_preview(args.verifier);data.pop('plan')
        else:
            if os.geteuid()!=0: raise ValueError('root is required for repair')
            data={'repair':repair,'repair-write':repair_write,'repair-verify':repair_verify}[args.action](args.verifier,*([args.expected] if hasattr(args,'expected') else []))
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        data = {'ok': False, 'error': redact_text(str(exc)), 'code': 'inventory-or-proxy', 'configuration_changed': False}
    print(json.dumps(data))
    return 1 if args.action=='repair-write' and not data.get('ok') else 0


if __name__ == '__main__':
    raise SystemExit(main())
