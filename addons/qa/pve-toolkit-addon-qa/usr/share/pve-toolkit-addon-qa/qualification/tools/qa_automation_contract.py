"""Versioned QA automation contract. No shell commands or physical executors."""
from __future__ import annotations
from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import stat
import time

SCHEMA = "pve-toolkit/qa-automation/2"
POLICY_SCHEMA = "pve-toolkit/qa-lab-policy/2"
PROVENANCE = ("suite_version", "flavor", "package_version", "core_version", "manifest_sha256", "runner_sha256", "qualification_payload_sha256")
HEX32 = re.compile(r"[a-f0-9]{32}\Z")
HEX64 = re.compile(r"[a-f0-9]{64}\Z")
NODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,62}\Z")
ACTOR = re.compile(r"[A-Za-z0-9_.-]+@[A-Za-z0-9_.-]+(?:![A-Za-z0-9_.-]+)?\Z")
POLICY_DIR = Path("/etc/pve/priv/pve-toolkit/qa-lab-policies")
OPERATIONS = {"observe", "capture-evidence", "capture-prepared"}
PHYSICAL = {"reboot", "power", "network-fault", "path-fault", "clone", "storage-move", "offline-migrate", "restore-vm", "lifecycle"}
PHASES = ("discover", "prerequisites", "admit", "launch", "reconcile", "observe", "prepare-action", "execute-action", "verify", "capture", "advance", "finalize", "cancel", "blocked", "complete")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def exact_object(pairs):
    value={}
    for key,item in pairs:
        if key in value:raise ValueError("Duplicate private QA JSON key")
        value[key]=item
    return value


def reject_constant(value):
    raise ValueError("Non-finite private QA JSON value: "+value)


def _identity(info: os.stat_result) -> tuple:
    """Identify a file without including access time."""
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid,
            info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


@contextmanager
def _directory_chain(path: Path):
    """Open each ancestor without following links; corroborate names on exit."""
    path = path.absolute()
    if '..' in path.parts or len(path.parts) > 64:
        raise ValueError('Invalid private QA path')
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    fds = [os.open('/', flags)]
    try:
        for name in path.parts[1:]:
            fds.append(os.open(name, flags, dir_fd=fds[-1]))
        identities = [_identity(os.fstat(fd))[:5] for fd in fds]
        yield fds[-1]
        for index, name in enumerate(path.parts[1:]):
            current = os.stat(name, dir_fd=fds[index], follow_symlinks=False)
            if _identity(current)[:5] != identities[index + 1]:
                raise ValueError('Private QA ancestor changed')
    finally:
        for fd in reversed(fds):
            os.close(fd)


def _read_entry(fd: int, name: str, limit: int, secret: bool) -> tuple:
    """Capture a bounded regular file and corroborate bytes and metadata."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    with os.fdopen(os.open(name, flags, dir_fd=fd), 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
                info.st_uid != os.geteuid() or info.st_mode & 0o022 or
                secret and info.st_mode & 0o077 or not 0 < info.st_size <= limit):
            raise ValueError('Untrusted or oversized private QA file')
        before = _identity(info)
        raw = stream.read(info.st_size + 1)
        stream.seek(0)
        if (len(raw) != info.st_size or stream.read(info.st_size + 1) != raw or
                _identity(os.fstat(stream.fileno())) != before or
                _identity(os.stat(name, dir_fd=fd, follow_symlinks=False)) != before):
            raise ValueError('Private QA file changed')
    return raw, before


def secure_bytes(path: Path, limit: int, *, secret: bool = False) -> tuple:
    """Return bounded bytes and parent/leaf identity, not native authority."""
    path = Path(path)
    if type(limit) is not int or not 0 < limit <= 64 * 1024 * 1024:
        raise ValueError('Invalid private QA limit')
    with _directory_chain(path.parent) as fd:
        parent = _identity(os.fstat(fd))
        raw, identity = _read_entry(fd, path.name, limit, secret)
        if _identity(os.fstat(fd)) != parent:
            raise ValueError('Private QA directory changed')
    return raw, identity, parent


def _finite_float(value: str) -> float:
    """Reject numeric overflow during JSON decoding."""
    result = float(value)
    if not math.isfinite(result):
        raise ValueError('Non-finite private QA JSON number')
    return result


def secure_identity(path: Path) -> tuple:
    """Corroborate the captured parent and leaf identity without reading bytes."""
    path = Path(path)
    with _directory_chain(path.parent) as fd:
        parent = _identity(os.fstat(fd))
        identity = _identity(os.stat(path.name, dir_fd=fd, follow_symlinks=False))
        if _identity(os.fstat(fd)) != parent:
            raise ValueError('Private QA directory changed')
    return identity, parent


def decode_json(raw: bytes) -> dict:
    """Decode one bounded strict JSON object."""
    try:
        value = json.loads(raw, object_pairs_hook=exact_object,
                           parse_constant=reject_constant, parse_float=_finite_float)
    except (UnicodeError, RecursionError) as exc:
        raise ValueError('Invalid private QA JSON') from exc
    if not isinstance(value, dict):
        raise ValueError('QA JSON must be an object')
    return value


def secure_json(path: Path, limit: int = 262144, *, secret: bool = False) -> dict:
    """Read a private JSON object using bounded stable acquisition."""
    return decode_json(secure_bytes(path, limit, secret=secret)[0])


def verification_time(now: float | None) -> float:
    """Reject booleans, nonfinite and out-of-range verification times."""
    value = time.time() if now is None else now
    if (type(value) not in (int, float) or not 0 <= value <= 4294967295 or
            not math.isfinite(value)):
        raise ValueError('Invalid verification time')
    return value


def integer(value, low, high, field):
    if type(value) is not int or not low <= value <= high:
        raise ValueError("Invalid " + field)
    return value


def validate_policy(p, *, now=None, allow_expired=False):
    now = verification_time(now)
    required = {"schema", "policy_id", "platform", "qualification_mode", "nodes", "actors", "issued_at", "expires_at", "allowed_operations", "resources", "limits", "provenance", "trust", "faults", "lifecycle", "publish", "external_interlock_required"}
    if not isinstance(p, dict) or set(p) != required or p["schema"] != POLICY_SCHEMA or not isinstance(p["policy_id"], str) or not HEX32.fullmatch(p["policy_id"]):
        raise ValueError("Unsupported lab policy schema/fields")
    if p["platform"] != "pve9" or p["qualification_mode"] not in {"strict", "adaptive"}:
        raise ValueError("Invalid platform or qualification mode")
    for field, pattern, maximum in (("nodes",NODE,32),("actors",ACTOR,32)):
        values = p[field]
        if not isinstance(values,list) or not 1 <= len(values) <= maximum or any(not isinstance(v,str) or not pattern.fullmatch(v) for v in values) or values != sorted(set(values)):
            raise ValueError("Invalid " + field)
    issued = integer(p["issued_at"],0,4294967295,"issued_at")
    expiry = integer(p["expires_at"],0,4294967295,"expires_at")
    if issued > now or expiry <= issued or (not allow_expired and now >= expiry) or expiry-issued > 7*86400:
        raise ValueError("Lab policy expired, future or exceeds seven days")
    ops=p["allowed_operations"]
    if not isinstance(ops,list) or not ops or any(not isinstance(v,str) or v not in OPERATIONS for v in ops) or len(set(ops)) != len(ops) or "observe" not in ops:
        raise ValueError("Unknown or unauthorized operation")
    if (not isinstance(p["faults"], dict) or set(p["faults"]) != {"enabled"}
            or p["faults"]["enabled"] is not False or p["lifecycle"] is not False
            or p["publish"] is not False):
        raise ValueError("Physical/lifecycle/publication executors are not certified by this contract")
    if type(p["external_interlock_required"]) is not bool:
        raise ValueError("Invalid external interlock flag")
    resources=p["resources"]
    if not isinstance(resources,dict) or set(resources) != {"vmids","vm_uuids","max_total_gib","timesync_vmids","timesync_modes","virtual_nvme_vmid","storages","lab_tag","pf_pcis","nics","wwids"}:
        raise ValueError("Explicit lab resources required")
    for key in ("vmids","timesync_vmids"):
        ids=resources[key]
        if not isinstance(ids,list) or len(ids)>16 or any(type(v) is not int or not 100 <= v <= 999999999 for v in ids) or ids != sorted(set(ids)):
            raise ValueError("Invalid approved VM IDs")
    if not resources["vmids"] or not set(resources["timesync_vmids"]) <= set(resources["vmids"]):
        raise ValueError("Selected Time Sync VMs outside disposable allowlist")
    modes=resources["timesync_modes"]
    if not isinstance(modes,dict) or set(modes)!={str(v) for v in resources["timesync_vmids"]} or any(v not in {"vmclock","kvm","hardware"} for v in modes.values()):
        raise ValueError("Explicit Time Sync modes required")
    if resources["virtual_nvme_vmid"] is not None and (type(resources["virtual_nvme_vmid"]) is not int or resources["virtual_nvme_vmid"] not in resources["vmids"]):
        raise ValueError("Virtual NVMe VM outside disposable allowlist")
    import uuid
    identities=resources["vm_uuids"]
    if not isinstance(identities,dict) or set(identities)!={str(v) for v in resources["vmids"]}:
        raise ValueError("Every approved VM requires an exact UUID")
    for value in identities.values():
        if not isinstance(value,str) or str(uuid.UUID(value))!=value:raise ValueError("Invalid VM UUID")
    integer(resources["max_total_gib"],1,65536,"max_total_gib")
    patterns={"storages":r"[A-Za-z][A-Za-z0-9_-]{0,63}","lab_tag":r"pve-toolkit-qa-disposable(?:-[a-z0-9-]{1,32})?", "pf_pcis":r"(?:[a-f0-9]{4}:)?[a-f0-9]{2}:[a-f0-9]{2}\.[0-7]", "nics":r"[A-Za-z0-9_.:-]{1,15}", "wwids":r"[A-Za-z0-9_.:-]{1,128}"}
    for key,pattern in patterns.items():
        values=[resources[key]] if key=="lab_tag" else resources[key]
        if not isinstance(values,list) or len(values)>128 or any(not isinstance(v,str) or not re.fullmatch(pattern,v) for v in values) or len(set(values))!=len(values):
            raise ValueError("Invalid lab resource " + key)
    if not resources["storages"]:
        raise ValueError("Explicit disposable storage allowlist required")
    limits=p["limits"]
    if not isinstance(limits,dict) or set(limits)!={"max_rounds","timeout_seconds","poll_seconds","max_unchanged"}:
        raise ValueError("Invalid automation limits")
    for key,low,high in (("max_rounds",1,256),("timeout_seconds",60,86400),("poll_seconds",5,60),("max_unchanged",1,10)):
        integer(limits[key],low,high,key)
    meta=p["provenance"]
    if not isinstance(meta,dict) or set(meta)!=set(PROVENANCE) or any(not isinstance(v,str) or not v for v in meta.values()) or meta["flavor"]!=p["platform"] or any(not HEX64.fullmatch(meta[k]) for k in PROVENANCE if k.endswith("sha256")):
        raise ValueError("Exact build provenance required")
    trust=p["trust"]
    if not isinstance(trust,dict) or set(trust)!={"browser_keys","prepared_keys"}:
        raise ValueError("Invalid evidence trust pins")
    for keys in trust.values():
        if not isinstance(keys,dict) or len(keys)>16 or any(not re.fullmatch(r"[a-z0-9-]{1,32}",k) or not isinstance(v,str) or not HEX64.fullmatch(v) for k,v in keys.items()):
            raise ValueError("Invalid Ed25519 public key pin")
    return p


def read_policy(policy_id, *, actor=None, meta=None, nodes=None, allow_expired=False):
    if not isinstance(policy_id, str) or not HEX32.fullmatch(policy_id):
        raise ValueError("Invalid lab policy reference")
    p=validate_policy(secure_json(POLICY_DIR/(policy_id+".json")),allow_expired=allow_expired)
    if p["policy_id"]!=policy_id or actor is not None and actor not in p["actors"]:
        raise ValueError("Service identity is not authorized by this lab policy")
    if meta is not None and any(meta.get(k)!=p["provenance"][k] for k in PROVENANCE):
        raise ValueError("Lab policy belongs to another build")
    if nodes is not None and nodes!=p["nodes"]:
        raise ValueError("Lab cohort changed; policy does not authorize it")
    return p


def typed_next(row, *, campaign="", round_id="", scope=None):
    """Translate a trusted internal plan into enum data; never expose executable text."""
    row=row or {};section=str(row.get("section") or "");kind="unavailable";operation=None;reason="ACTION_UNSUPPORTED";phase=""
    if row.get("external_controller_required") or row.get("campaign")=="lifecycle":
        kind="external-controller-required";reason="INDEPENDENT_LIFECYCLE_REQUIRED"
    elif row.get("action_class") in {"operator-required","unsupported-topology"}:
        kind=row["action_class"];reason="PHYSICAL_PREPARATION_REQUIRED"
    elif section.endswith("-config"):
        kind="resource-configuration";reason="EXPLICIT_RESOURCES_REQUIRED"
    elif row.get("campaign")=="modules" and section in {"modules/sriov","modules/timesync","modules/virtual-nvme"}:
        try:parts=shlex.split(str(row.get("command") or ""))
        except ValueError:parts=[]
        phase=parts[parts.index("--phase")+1] if "--phase" in parts and parts.index("--phase")+1<len(parts) else ""
        if phase=="baseline":kind="capture-ready";operation="capture-evidence";reason="BASELINE_CAPTURE"
        elif phase in {"after-reboot","after-storage-move","after-offline-migration","after-restore","after-interrupted-operation"}:
            kind="external-preparation";operation="capture-prepared";reason="VERIFIED_PREPARATION_REQUIRED"
    elif row.get("action_class") in {"setup-ready","capture-ready"} or row.get("action")=="verify-session":
        kind="capture-ready";operation="capture-evidence";reason="PREPARED_EVIDENCE_AVAILABLE"
    identity={"campaign":campaign,"round":round_id,"section":section,"case":row.get("case"),"step":row.get("step_index"),"class":kind,"scope":scope or {}}
    return {"schema":SCHEMA,"action_id":digest(identity),"resource_scope":scope or {},"target":{"section":section,"case":row.get("case"),"step":row.get("step_index"),"phase":phase},"action_class":kind,"operation":operation,"reason_code":reason,
            "preconditions":["exact-current-campaign-round-provenance","approved-disposable-resources","fresh-preparation"],"freshness_seconds":300,"timeout_seconds":900,
            "evidence_capture_operation":operation,"explanation":str(row.get("operator_instruction") or row.get("operator_action") or reason)[:1024]}


def capabilities(q):
    """Project one local status observation without admitting automation."""
    state = q.status()
    meta = state['compatibility']
    topology = q.cluster_node_state()
    def summary(value):
        return {k: value.get(k) for k in ("job", "campaign_id", "admission_round",
                "kind", "status", "phase")} if value else None
    quorum = True
    try:
        q.require_quorum(topology["configured"])
    except (RuntimeError, ValueError):
        quorum = False
    return {"schema": SCHEMA, "ok": True, "feature_version": 1,
            "platform": meta.get("flavor"), "provenance": {k: meta.get(k) for k in PROVENANCE},
            "compatibility": meta, "admission": state['admission'],
            "active": summary(state['active']), "archive_active": summary(state['archive_active']),
            "configured_cohort": topology["configured"], "online": topology["online"],
            "readiness": False, "qualification_pass": False, "execution_held": True,
            "operations": sorted(OPERATIONS), "phases": list(PHASES),
            "limits": {"nodes": 32, "disposable_vms": 16, "max_rounds": 256},
            "reason_code": "QUORUM_REQUIRED" if not quorum else "QA_EXECUTION_HELD",
            "next_action": "review-held-qualification",
            "physical_providers": {name: {"supported": False, "reason_code":
                "CERTIFIED_EXTERNAL_PROVIDER_REQUIRED"} for name in sorted(PHYSICAL)},
            "cvc_interlock": {"supported": False, "reason_code": "SHARED_EXTERNAL_LEDGER_REQUIRED"},
            "publication": {"supported": False, "reason_code": "SEPARATE_AUTHORIZATION_REQUIRED"}}
