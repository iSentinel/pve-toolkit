#!/usr/bin/python3
"""Root-only recovery of a missing QA reservation; never replay a launch or VM action."""
from pathlib import Path
from datetime import datetime,timezone
import argparse,json,os,re,socket,subprocess
HEX=re.compile(r"[a-f0-9]{32}\Z")
ADMISSION=Path('/etc/pve/priv/pve-toolkit/qa-admission/current.json')
STATE=Path('/var/lib/pve-toolkit/optional-support/qa-support')
PROC=Path('/proc')


def recover(campaign,round_id,job,confirmation):
    if any(not HEX.fullmatch(v) for v in (campaign,round_id,job)) or confirmation!='REFUSE '+job:raise ValueError('Exact reservation confirmation required')
    node=socket.gethostname().split('.')[0]
    if ADMISSION.is_symlink():raise ValueError('Unsafe admission')
    record=json.loads(ADMISSION.read_text());entry=record.get('jobs',{}).get(node,{})
    if record.get('retired') or record.get('campaign')!=campaign or record.get('round')!=round_id or entry.get('job')!=job:raise ValueError('Exact current reservation is unknown')
    folder=STATE/'jobs';target=folder/(job+'.json');progress=STATE/'progress'/(job+'.json')
    if target.exists() or target.is_symlink() or progress.exists() or progress.is_symlink():raise ValueError('Existing job/progress evidence requires ordinary verification; keep it')
    for process in PROC.iterdir():
        if not process.name.isdigit() or int(process.name) in {os.getpid(),os.getppid()}:continue
        try:argv=(process/'cmdline').read_bytes().split(b'\0')
        except FileNotFoundError:continue
        except PermissionError:raise ValueError('Process inventory is unknown') from None
        if any(job.encode() in a for a in argv):raise ValueError('An exact reservation worker/runner may still be alive')
    meta=record.get('compatibility');coordinator=record.get('coordinator')
    if not isinstance(meta,dict) or not coordinator or node not in record.get('nodes',[]):raise ValueError('Reservation provenance/scope is unknown')
    data={'ok':True,'kind':'qualification','job':job,'campaign_id':campaign,'admission_round':round_id,'compatibility':meta,
        'status':'error','phase':'complete','progress':100,'prewrite_refused':True,'role':'coordinator' if node==coordinator else 'observer',
        'coordinator':coordinator,'created_utc':datetime.now(timezone.utc).isoformat(),'advance':False,'browser_confirmed':False,'browser_note':'',
        'error':'Explicitly reconciled missing reservation: no exact worker, runner or progress artifact. Launch was not replayed.'}
    if record.get('automation'):data['automation']=record['automation']
    folder.mkdir(parents=True,exist_ok=True,mode=0o700)
    if folder.is_symlink():raise ValueError('Unsafe job directory')
    fd=os.open(target,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w') as output:json.dump(data,output,sort_keys=True);output.flush();os.fsync(output.fileno())
    return {'ok':True,'job':job,'scope':node,'launch_replayed':False,'guest_mutations':False,'next_action':'Use the ordinary explicit campaign reset on all admitted nodes before upgrading'}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('campaign','round','job','confirmation'):p.add_argument('--'+key,required=True)
    p.add_argument('--inside-lock',action='store_true',help=argparse.SUPPRESS);args=p.parse_args()
    try:
        if os.geteuid()!=0:raise PermissionError('Pinned root executor required')
        if args.inside_lock:data=recover(args.campaign,args.round,args.job,args.confirmation)
        else:
            payload=json.dumps(vars(args));result=subprocess.run(['/usr/bin/perl',str(Path(__file__).with_name('qa_recover_reservation.pl')),payload],capture_output=True,text=True,check=True,timeout=30)
            data=json.loads(result.stdout)
        print(json.dumps(data));return 0
    except Exception as exc:print(json.dumps({'ok':False,'error':str(exc)}));return 1


if __name__=='__main__':raise SystemExit(main())
