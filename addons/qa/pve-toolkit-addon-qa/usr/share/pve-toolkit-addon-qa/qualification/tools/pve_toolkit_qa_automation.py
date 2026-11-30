#!/usr/bin/python3
"""Restart-safe, root/pinned-agent QA orchestration via public PVE routes only."""
from __future__ import annotations
import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import subprocess
import time
import uuid
from qa_automation_contract import SCHEMA, PHASES, PROVENANCE, HEX32, NODE, digest, read_policy, secure_json, validate_policy
from qa_browser_evidence import verify_signed

STATE_ROOT=Path("/var/lib/pve-toolkit-qa-automation")  # Outside removable Suite/QA payloads.
ACTIVE={"queued","running","starting"}
TERMINAL={"done","error","cancelled","deferred"}
ENDPOINTS={"status":"pve-toolkit-qa-automation-capabilities","prerequisites":"pve-toolkit-qa-prerequisites","job":"pve-toolkit-qa-run-status","start":"pve-toolkit-qa-run-start","cancel":"pve-toolkit-qa-run-cancel","archive":"pve-toolkit-qa-cluster-archive","archive-request":"pve-toolkit-qa-archive-request-status"}


def private_directory(path,create=False):
    import stat
    if create:path.mkdir(parents=True,exist_ok=True,mode=0o700)
    info=path.lstat()
    if path.is_symlink() or not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.geteuid() or info.st_mode&0o022:raise ValueError("Automation directory is not private/trusted")


def save(path,data):
    private_directory(path.parent.parent,create=True)
    private_directory(path.parent,create=True)
    fd,temp=__import__("tempfile").mkstemp(prefix=".state-",dir=path.parent)
    try:
        with os.fdopen(fd,"w") as out:json.dump(data,out,sort_keys=True,indent=2);out.flush();os.fsync(out.fileno())
        os.replace(temp,path)
        fd=os.open(path.parent,os.O_DIRECTORY|os.O_RDONLY)
        try:os.fsync(fd)
        finally:os.close(fd)
    finally:
        Path(temp).unlink(missing_ok=True)


@contextmanager
def lock(path):
    private_directory(path.parent.parent,create=True)
    private_directory(path.parent,create=True)
    fd=os.open(path,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
    try:
        info=os.fstat(fd)
        if not __import__("stat").S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_nlink!=1 or info.st_mode&0o022:raise ValueError("Unsafe automation lock")
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield
    finally:os.close(fd)


class Backend:
    def call(self,node,operation,params=None):
        if not NODE.fullmatch(node) or operation not in ENDPOINTS:raise ValueError("Unsupported PVE action")
        method="create" if operation in {"start","cancel","archive"} else "get"
        argv=["/usr/bin/pvesh",method,f"/nodes/{node}/scan/{ENDPOINTS[operation]}","--output-format","json"]
        for key,value in (params or {}).items():argv.extend(["--"+key,str(int(value)) if type(value) is bool else str(value)])
        result=subprocess.run(argv,capture_output=True,text=True,timeout=15,check=False)
        if result.returncode:raise RuntimeError(result.stderr[-2048:] or "Native PVE request failed")
        data=json.loads(result.stdout)
        if not isinstance(data,dict) or data.get("ok") is False:raise ValueError("Invalid PVE QA response")
        return data


class HTTPBackend:
    """Full API token identity, verified TLS and fixed routes; never log token values."""
    def __init__(self,url,token_file,actor,ca_file=None):
        import ssl
        from urllib.parse import urlsplit
        data=secure_json(token_file,secret=True);parsed=urlsplit(url)
        if parsed.scheme!="https" or not parsed.hostname or parsed.username or parsed.password or parsed.path not in {"","/"} or parsed.query or parsed.fragment:
            raise ValueError("Use an explicit HTTPS PVE base URL without credentials/path")
        if set(data)!={"actor","secret"} or data["actor"]!=actor or "!" not in actor or not isinstance(data["secret"],str) or not 1<=len(data["secret"])<=512 or any(c in data["secret"] for c in "\r\n"):
            raise ValueError("Token file does not match the full approved service identity")
        self.url=url.rstrip("/");self.actor=actor;self._secret=data["secret"]
        self.context=ssl.create_default_context(cafile=ca_file)
        import hashlib
        self.transport={"mode":"https-token","url":self.url,"actor":actor,"ca_sha256":hashlib.sha256(Path(ca_file).read_bytes()).hexdigest() if ca_file else "system-trust"}

    def call(self,node,operation,params=None):
        from urllib.parse import urlencode
        from urllib.request import Request,urlopen
        if not NODE.fullmatch(node) or operation not in ENDPOINTS:raise ValueError("Unsupported PVE action")
        write=operation in {"start","cancel","archive"};values={k:int(v) if type(v) is bool else v for k,v in (params or {}).items()}
        url=self.url+f"/api2/json/nodes/{node}/scan/{ENDPOINTS[operation]}"
        if values and not write:url+="?"+urlencode(values)
        request=Request(url,data=urlencode(values).encode() if write else None,method="POST" if write else "GET",headers={"Authorization":"PVEAPIToken="+self.actor+"="+self._secret,"Content-Type":"application/x-www-form-urlencoded"})
        try:
            with urlopen(request,timeout=15,context=self.context) as response:
                raw=response.read(2*1024*1024+1)
                if len(raw)>2*1024*1024:raise ValueError("PVE response size limit")
                data=json.loads(raw).get("data")
        except Exception as exc:raise RuntimeError("Verified PVE API request failed: "+type(exc).__name__) from None
        if not isinstance(data,dict) or data.get("ok") is False:raise ValueError("Invalid PVE QA API response")
        return data


class Controller:
    """Each tick journals intent before one effect; lost launch is reconciled, never replayed."""
    def __init__(self,request,policy,actor,backend=None,root=None,clock=None):
        if not HEX32.fullmatch(request):raise ValueError("Invalid automation request ID")
        self.clock=clock or time.time
        validate_policy(policy,now=self.clock(),allow_expired=True)
        if actor not in policy["actors"]:raise PermissionError("Actor not approved by lab policy")
        self.policy=policy;self.actor=actor;self.backend=backend or Backend()
        self.transport=getattr(self.backend,"transport",{"mode":"local-pvesh","actor":"root@pam"})
        if self.transport.get("actor")!=actor:raise ValueError("Transport does not authenticate the exact approved actor")
        self.root=(Path(root) if root else STATE_ROOT)/request
        self.path=self.root/"state.json";self.lockfile=self.root/".lock";self.request=request

    def initialize(self):
        with lock(self.lockfile):
            if self.path.exists():return self.read()
            validate_policy(self.policy,now=self.clock())
            now=self.clock();state={"schema":SCHEMA,"request_id":self.request,"campaign":uuid.uuid4().hex,"round":uuid.uuid4().hex,
                "transport":self.transport,"policy_id":self.policy["policy_id"],"policy_sha256":digest(self.policy),"actor":self.actor,"nodes":self.policy["nodes"],
                "provenance":self.policy["provenance"],"phase":"discover","index":0,"jobs":{},"outcomes":{},"intent":None,"history":[],
                "created_at":now,"deadline":min(now+self.policy["limits"]["timeout_seconds"],self.policy["expires_at"]),"round_count":1,
                "advance":False,"browser_evidence":"","prepared_evidence":"","unchanged":0,"qualification_pass":False,"release_published":False}
            self.write(state);return state

    def read(self):
        private_directory(self.root.parent);private_directory(self.root)
        s=secure_json(self.path,limit=16*1024*1024)
        if s.get("schema")!=SCHEMA or s.get("request_id")!=self.request or s.get("phase") not in PHASES or s.get("actor")!=self.actor or s.get("policy_id")!=self.policy["policy_id"] or s.get("policy_sha256")!=digest(self.policy) or s.get("nodes")!=self.policy["nodes"] or s.get("provenance")!=self.policy["provenance"] or s.get("transport")!=self.transport:
            raise ValueError("Retained automation identity/policy/build changed; keep receipts")
        for key in ("campaign","round"):
            if not HEX32.fullmatch(str(s.get(key))):raise ValueError("Retained campaign/round invalid")
        if not isinstance(s.get("jobs"),dict) or any(n not in s["nodes"] or not HEX32.fullmatch(str(j)) for n,j in s["jobs"].items()):raise ValueError("Invalid retained node jobs")
        return s

    def write(self,s):
        s["updated_at"]=self.clock();save(self.path,s)

    def blocked(self,s,reason,detail,*,resume=None):
        s.update(phase="blocked",reason_code=reason,explanation=str(detail)[:2048],resume_phase=resume);self.write(s);return s

    def matching(self,data,s,node):
        if any(data.get(k)!=s["provenance"][k] for k in PROVENANCE):raise ValueError(node+": wrong build/provenance")

    def exact_job(self,job,s,node):
        if job.get("job")!=s["jobs"][node] or job.get("campaign_id")!=s["campaign"] or job.get("admission_round")!=s["round"] or job.get("automation",{}).get("policy_sha256")!=s["policy_sha256"] or job.get("automation",{}).get("actor")!=s["actor"]:
            raise ValueError(node+": exact retained job identity is unknown")
        self.matching(job.get("compatibility",{}),s,node)
        expected="coordinator" if node==s["nodes"][0] else "observer"
        if job.get("role")!=expected or job.get("status") not in ACTIVE|TERMINAL:raise ValueError(node+": job role/state unknown")
        return job

    def submit_params(self,s):
        params={"campaign":s["campaign"],"round":s["round"],"advance":s["advance"] and s["nodes"][s["index"]]==s["nodes"][0],"lab_policy":s["policy_id"]}
        if s["browser_evidence"]:params["browser_evidence"]=s["browser_evidence"]
        if s.get('admission_prepared'):params['prepared_evidence']=s['admission_prepared']
        return params

    def resume(self,*,browser="",prepared=""):
        with lock(self.lockfile):
            s=self.read()
            if s["phase"]!="blocked" or not s.get("resume_phase"):raise ValueError("No resumable retained action")
            if browser:
                target_round=s.get("next_round",s["round"])
                verify_signed(browser,self.policy,kind="browser",campaign=s["campaign"],round_id=target_round,now=self.clock())
                s["next_browser_evidence" if s.get("next_round") else "browser_evidence"]=browser
                s["next_browser_verified_at" if s.get("next_round") else "browser_verified_at"]=int(self.clock())
            if prepared:
                action=s.get("next_action") or {}
                verify_signed(prepared,self.policy,kind="prepared",campaign=s["campaign"],round_id=s["round"],action_id=action.get("action_id"),now=self.clock())
                s["prepared_evidence"]=prepared
            s["phase"]=s["resume_phase"];s.pop("reason_code",None);self.write(s);return s

    def attach_browser(self,reference):
        with lock(self.lockfile):
            s=self.read()
            if s["phase"] not in {"discover","prerequisites","admit","launch"} or s["jobs"] or s.get("intent"):
                raise ValueError("Browser evidence must be attached before launching this round")
            verify_signed(reference,self.policy,kind="browser",campaign=s["campaign"],round_id=s["round"],now=self.clock(),admitted_at=s.get("browser_verified_at"))
            s["browser_evidence"]=reference;s["browser_verified_at"]=int(self.clock());self.write(s);return s

    def tick(self):
        with lock(self.lockfile):
            s=self.read()
            if s["phase"] in {"blocked","complete"}:return s
            if s["phase"] not in {"cancel","reconcile"} and self.clock()>=s["deadline"]:return self.blocked(s,"AUTOMATION_DEADLINE","Deadline reached; retained jobs require explicit cancel/reconcile")
            if s["phase"] not in {"cancel","reconcile"} and self.policy["external_interlock_required"]:return self.blocked(s,"CVC_INTERLOCK_UNAVAILABLE","A shared certified CVC/Suite conflict ledger is required")
            phase=s["phase"];nodes=s["nodes"];node=nodes[min(s["index"],len(nodes)-1)]
            try:
                if phase=="discover":
                    reply=self.backend.call(node,"status");self.matching(reply.get("compatibility",{}),s,node)
                    if reply.get("active") or reply.get("archive_active") or reply.get("admission") and not reply["admission"].get("retired"):
                        return self.blocked(s,"EXISTING_CAMPAIGN_OR_ARCHIVE","Another retained/active campaign owns admission")
                    s["index"]+=1
                    if s["index"]==len(nodes):s.update(phase="prerequisites",index=0)
                elif phase=="prerequisites":
                    reply=self.backend.call(node,"prerequisites")
                    if reply.get("runtime_ready") is not True:return self.blocked(s,"PREREQUISITES_UNMET",node+": prepare explicit prerequisites; readiness is not PASS",resume="prerequisites")
                    s["index"]+=1
                    if s["index"]==len(nodes):s.update(phase="admit",index=0)
                elif phase=="admit":
                    if not set(self.policy["allowed_operations"]) & {"capture-evidence","capture-prepared"}:return self.blocked(s,"OBSERVE_ONLY_POLICY","Read-only policy cannot launch qualification")
                    s.update(phase="launch",index=0)
                elif phase=="launch":
                    if not s["browser_evidence"]:return self.blocked(s,"BROWSER_EVIDENCE_REQUIRED","Attest the planned exact live campaign/round before launch",resume="launch")
                    verify_signed(s["browser_evidence"],self.policy,kind="browser",campaign=s["campaign"],round_id=s["round"],now=self.clock(),admitted_at=s.get("browser_verified_at"))
                    # Crash/lost HTTP reply leaves this durable intent; no second POST is authorized.
                    s.update(phase="reconcile",intent={"node":node,"campaign":s["campaign"],"round":s["round"],"params":self.submit_params(s)})
                    self.write(s)
                    reply=self.backend.call(node,"start",s["intent"]["params"])
                    job=reply.get("job")
                    if not HEX32.fullmatch(str(job)):raise ValueError("Missing launch job receipt")
                    s["jobs"][node]=job;self.exact_job(reply,s,node);s["intent"]=None;s["index"]+=1
                    if s["index"]==len(nodes):s.update(phase="observe",index=0)
                    else:s["phase"]="launch"
                elif phase=="reconcile":
                    intent=s.get("intent") or {};node=intent.get("node")
                    if node not in nodes:raise ValueError("Retained launch intent unknown")
                    reply=self.backend.call(node,"status");admission=reply.get("admission") or {}
                    if admission.get("campaign")!=s["campaign"] or admission.get("round")!=s["round"] or admission.get("nodes")!=nodes:raise ValueError("Lost launch has no exact admission receipt")
                    entry=(admission.get("jobs") or {}).get(node) or {};job=entry.get("job")
                    if not HEX32.fullmatch(str(job)):raise ValueError("Reserved launch outcome is unknown")
                    s["jobs"][node]=job;self.exact_job(self.backend.call(node,"job",{"job":job,"automation_summary":True}),s,node)
                    s["intent"]=None;s["index"]=nodes.index(node)+1
                    if s.get("cancel_requested"):
                        s.update(phase="cancel",index=0);self.write(s);return s
                    if s["index"]==len(nodes):s.update(phase="observe",index=0)
                    else:s["phase"]="launch"
                elif phase=="observe":
                    job=self.exact_job(self.backend.call(node,"job",{"job":s["jobs"][node],"automation_summary":True}),s,node)
                    s["outcomes"][node]=job
                    if job["status"] in ACTIVE:
                        s["index"]=(s["index"]+1)%len(nodes)
                    elif job["status"]!="done" or job.get("ok") is not True:
                        return self.blocked(s,"JOB_FAILED_OR_CANCELLED",node+": inspect retained per-node result")
                    else:
                        s["index"]=(s["index"]+1)%len(nodes)
                        if len(s["outcomes"])==len(nodes) and all(v.get("status")=="done" for v in s["outcomes"].values()):s.update(phase="verify",index=0)
                elif phase=="verify":
                    # Server-fetched exact terminal receipts, never observer delegated==PASS.
                    for n in nodes[1:]:
                        if s["outcomes"][n].get("qualification_status")!="delegated":raise ValueError("Observer did not return delegated evidence")
                    coordinator=s["outcomes"][nodes[0]];report=coordinator.get("qualification") or {}
                    identity=report.get("automation") or {}
                    if identity.get("campaign")!=s["campaign"] or identity.get("round")!=s["round"] or identity.get("policy_sha256")!=s["policy_sha256"]:raise ValueError("Current coordinator report identity missing")
                    if identity.get("actor")!=s["actor"] or report.get("suite_version")!=s["provenance"]["suite_version"] or report.get("local_platform")!=self.policy["platform"] or report.get("qualification_mode")!=self.policy["qualification_mode"] or report.get("controller_mode")!="embedded" or report.get("local_node")!=nodes[0]:raise ValueError("Coordinator report scope/mode/build/actor is wrong")
                    if coordinator.get("qualification_status")=="pass":
                        browser=report.get("browser_evidence") or {}
                        if coordinator.get("qualification_exit")!=0 or report.get("complete") is not True or report.get("live_pass") is not True or not browser.get("verified") or browser.get("reference")!=s["browser_evidence"]:raise ValueError("Job done is not exact live qualification PASS")
                        verify_signed(s["browser_evidence"],self.policy,kind="browser",campaign=s["campaign"],round_id=s["round"],now=self.clock(),admitted_at=s.get("browser_verified_at"))
                        s.update(phase="finalize",qualification_pass=True)
                    elif coordinator.get("qualification_status")=="pending" and coordinator.get("qualification_exit")==2:
                        action=report.get("automation_next")
                        if not isinstance(action,dict) or action.get("schema")!=SCHEMA:raise ValueError("Missing typed next action")
                        fingerprint=digest({"progress":report.get("progress"),"target":action.get("target"),"class":action.get("action_class")})
                        s["unchanged"]=s["unchanged"]+1 if s.get("fingerprint")==fingerprint else 0;s["fingerprint"]=fingerprint
                        s["next_action"]=action;s["phase"]="prepare-action";s["next_round"]=uuid.uuid4().hex
                        if s["unchanged"]>=self.policy["limits"]["max_unchanged"]:return self.blocked(s,"NO_PROGRESS","No verified semantic progress; retained evidence is not PASS")
                    else:raise ValueError("Coordinator terminal result is not pending or PASS")
                elif phase=="prepare-action":
                    action=s["next_action"];operation=action.get("operation")
                    if operation not in self.policy["allowed_operations"]:return self.blocked(s,action.get("reason_code","ACTION_NOT_AUTHORIZED"),action.get("explanation","Action requires external preparation"),resume="prepare-action")
                    if operation=="capture-prepared":
                        if not s["prepared_evidence"]:return self.blocked(s,"VERIFIED_PREPARATION_REQUIRED","Stage an exact signed preparation receipt",resume="prepare-action")
                        verify_signed(s["prepared_evidence"],self.policy,kind="prepared",campaign=s["campaign"],round_id=s["round"],action_id=action["action_id"],now=self.clock())
                    elif operation!="capture-evidence":raise ValueError("Unknown action operation")
                    s["phase"]="execute-action"
                elif phase=="execute-action":
                    # Only the existing guarded runner captures evidence in the next admitted round.
                    s["phase"]="capture"
                elif phase=="capture":s["phase"]="advance"
                elif phase=="advance":
                    if s["round_count"]>=self.policy["limits"]["max_rounds"]:return self.blocked(s,"ROUND_LIMIT","Finite round budget reached")
                    s["history"].append({"round":s["round"],"jobs":s["jobs"],"outcomes":{n:{k:v.get(k) for k in ("job","status","qualification_status","completed_utc")} for n,v in s["outcomes"].items()},"next_action":s["next_action"],"prepared_evidence":s["prepared_evidence"]})
                    s.update(round=s.pop("next_round"),round_count=s["round_count"]+1,advance=True,jobs={},outcomes={},index=0,phase="prerequisites",admission_prepared=s["prepared_evidence"],prepared_evidence="",browser_evidence=s.pop("next_browser_evidence",""),browser_verified_at=s.pop("next_browser_verified_at",None))
                elif phase=="finalize":
                    members=[{"node":n,"job":s["jobs"][n]} for n in nodes];fingerprint=digest(members)
                    request=s.get("archive_request")
                    if not request:
                        s["archive_request"]=uuid.uuid4().hex;s["archive_intent"]={"members_sha256":fingerprint};self.write(s)
                        job=self.backend.call(nodes[0],"archive",{"members":json.dumps(members,separators=(",",":")),"request":s["archive_request"]})
                    elif not s.get("archive_job"):
                        reply=self.backend.call(nodes[0],"archive-request",{"request":request})
                        if reply.get("request_id")!=request:raise ValueError("Unknown exact archive request")
                        job=reply.get("job") or {}
                    else:job=self.backend.call(nodes[0],"job",{"job":s["archive_job"]})
                    if not HEX32.fullmatch(str(job.get("job"))) or job.get("kind")!="cluster-archive" or job.get("request_id")!=s["archive_request"] or job.get("request_members_sha256")!=fingerprint or s.get("archive_job") and job["job"]!=s["archive_job"]:raise ValueError("Archive scope/outcome is unknown; never replay")
                    self.matching(job.get("compatibility",{}),s,nodes[0]);s["archive_job"]=job["job"];s["archive_result"]=job
                    if s.get("cancel_requested"):
                        s["archive_cancel_intent"]={"job":job["job"]};self.write(s)
                        self.backend.call(nodes[0],"cancel",{"job":job["job"]})
                        return self.blocked(s,"CANCEL_REQUESTED","Exact archive cancellation requested; qualification verdict retained")
                    if job.get("status") in ACTIVE:pass
                    elif job.get("status")=="done" and job.get("ok") is True and job.get("file"):
                        s.update(phase="complete",reason_code="QUALIFICATION_PASS_EVIDENCE_CLOSED",evidence_closed=True,release_published=False)
                    else:return self.blocked(s,"ARCHIVE_NOT_CLOSED","Qualification verdict retained; exact cluster archive needs recovery",resume="finalize")
                elif phase=="cancel":
                    if node in s["jobs"]:
                        s.setdefault("cancel_intents",{})[node]={"job":s["jobs"][node],"requested_at":self.clock()};self.write(s)
                        self.backend.call(node,"cancel",{"job":s["jobs"][node]})
                    s["index"]+=1
                    if s["index"]==len(nodes):
                        if s.get("archive_job"):
                            s["archive_cancel_intent"]={"job":s["archive_job"]};self.write(s)
                            self.backend.call(nodes[0],"cancel",{"job":s["archive_job"]})
                        if s.get("archive_request") and not s.get("archive_job"):
                            return self.blocked(s,"CANCEL_ARCHIVE_OUTCOME_UNKNOWN","Reconcile exact archive request before further cancellation",resume="finalize")
                        return self.blocked(s,"PARTIAL_CANCEL_UNKNOWN_LAUNCH" if s.get("intent") else "CANCEL_REQUESTED","Known exact jobs cancellation requested; unknown launch remains a blocker",resume="reconcile" if s.get("intent") else None)
                else:raise ValueError("Unsupported state transition")
                self.write(s);return s
            except Exception as exc:
                # One restart/read-only reconcile can recover lost launch; all ambiguity retains blocker.
                resume="finalize" if s.get("archive_request") and phase=="finalize" else "reconcile" if s.get("intent",{} ) and s["intent"].get("operation")!="cancel" else None
                return self.blocked(s,"LAUNCH_OUTCOME_UNKNOWN" if resume else "OBSERVATION_UNAVAILABLE",exc,resume=resume)

    def cancel(self):
        with lock(self.lockfile):
            s=self.read()
            if s["phase"]=="complete":return s
            s.update(phase="cancel",index=0,cancel_requested=True);self.write(s);return s


def main():
    parser=argparse.ArgumentParser(prog="pve-toolkit-qa-automation",description=__doc__)
    parser.add_argument("operation",choices=("plan","run","status","resume","cancel"));parser.add_argument("--request",required=True);parser.add_argument("--policy",required=True);parser.add_argument("--actor",default="root@pam");parser.add_argument("--browser-evidence",default="");parser.add_argument("--prepared-evidence",default="");parser.add_argument("--api-url");parser.add_argument("--token-file");parser.add_argument("--ca-file")
    parser.parse_args()
    print(json.dumps({"ok": False, "complete": False, "schema": SCHEMA,
                      "reason_code": "QA_MIGRATION_PENDING"}))
    return 2


if __name__=="__main__":raise SystemExit(main())
