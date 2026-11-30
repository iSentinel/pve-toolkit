"""Pinned signed evidence and artifact hashes; manual booleans never attest UI PASS."""
from __future__ import annotations
import hashlib
from pathlib import Path, PurePosixPath
import re
import time
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from qa_automation_contract import canonical, digest, secure_json, HEX32, HEX64

STORE = Path("/var/lib/pve-toolkit/qa-evidence")
BROWSER_ASSERTIONS = ("installation", "node_proxy_qa", "native_storage_add", "native_storage_edit", "native_storage_error", "native_san_inventory", "sriov_selection", "timesync", "virtual_nvme", "progress", "cancel", "partial_launch")


def verify_signed(reference, policy, *, kind, campaign, round_id, action_id=None, now=None, admitted_at=None):
    now=time.time() if now is None else now
    if not HEX64.fullmatch(str(reference)) or not HEX32.fullmatch(str(campaign)) or not HEX32.fullmatch(str(round_id)):
        raise ValueError("Invalid signed evidence reference/scope")
    directory=STORE/reference
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Signed evidence is not staged on this node")
    data=secure_json(directory/"report.json")
    required={"schema","kind","key_id","signature","campaign","round","policy_sha256","provenance","nodes","created_at","expires_at","realm","assertions","artifacts"}
    if kind=="prepared":required|={"action_id","outcome","restored"}
    if set(data)!=required or data["schema"]!="pve-toolkit/qa-evidence/2" or data["kind"]!=kind or data["realm"]!="live-pve":
        raise ValueError("Unsupported, mocked or malformed evidence")
    body={k:v for k,v in data.items() if k!="signature"}
    if digest(body)!=reference or data["campaign"]!=campaign or data["round"]!=round_id or data["policy_sha256"]!=digest(policy) or data["provenance"]!=policy["provenance"] or data["nodes"]!=policy["nodes"]:
        raise ValueError("Evidence belongs to another campaign/round/policy/build/cohort")
    created=data["created_at"];expiry=data["expires_at"]
    checked=now if admitted_at is None else admitted_at
    if admitted_at is not None and (type(admitted_at) is not int or admitted_at>now):raise ValueError("Invalid protected admission verification time")
    if type(created) is not int or type(expiry) is not int or not created<=checked<expiry or expiry-created>3600 or expiry>policy["expires_at"]:
        raise ValueError("Evidence is stale, future or outside policy validity")
    if kind=="prepared" and checked-created>300:raise ValueError("Preparation receipt is stale for this action")
    keys=policy["trust"]["browser_keys" if kind=="browser" else "prepared_keys"]
    if data["key_id"] not in keys or not isinstance(data["signature"],str) or not re.fullmatch(r"[a-f0-9]{128}",data["signature"]):
        raise ValueError("Untrusted evidence signer")
    Ed25519PublicKey.from_public_bytes(bytes.fromhex(keys[data["key_id"]])).verify(bytes.fromhex(data["signature"]),canonical(body))
    assertions=data["assertions"]
    expected=set(BROWSER_ASSERTIONS) if kind=="browser" else {"exact_resource_identity","prepared_preconditions","independent_recovery","actual_state_verified"}
    if not isinstance(assertions,dict) or set(assertions)!=expected or any(v is not True for v in assertions.values()):
        raise ValueError("Required real assertions did not pass")
    if kind=="prepared" and (data["action_id"]!=action_id or data["outcome"]!="verified" or data["restored"] is not True):
        raise ValueError("Preparation is unknown, un-restored or for another action")
    files=data["artifacts"]
    if not isinstance(files,list) or not 1<=len(files)<=128:
        raise ValueError("Missing evidence artifacts")
    seen=set();total=0;has_image=False
    for row in files:
        if not isinstance(row,dict) or set(row)!={"path","sha256"} or not isinstance(row["path"],str) or not HEX64.fullmatch(str(row["sha256"])):
            raise ValueError("Invalid artifact identity")
        relative=PurePosixPath(row["path"])
        if relative.is_absolute() or ".." in relative.parts or str(relative)!=row["path"] or row["path"] in seen or row["path"]=="report.json":
            raise ValueError("Unsafe or duplicate evidence artifact")
        seen.add(row["path"]);path=directory/relative
        if any(p.is_symlink() for p in [path,*path.parents] if p!=directory.parent and p.is_relative_to(directory)) or not path.is_file():
            raise ValueError("Evidence artifact is missing or symlinked")
        total+=path.stat().st_size
        if total>64*1024*1024:raise ValueError("Evidence artifact budget exceeded")
        if hashlib.sha256(path.read_bytes()).hexdigest()!=row["sha256"]:raise ValueError("Evidence artifact hash mismatch")
        if path.suffix.lower()==".png":
            if path.read_bytes()[:8]!=b"\x89PNG\r\n\x1a\n":raise ValueError("Browser artifact is not a PNG screenshot")
            has_image=True
    if kind=="browser" and not has_image:raise ValueError("Browser screenshots are required")
    return {"verified":True,"reference":reference,"kind":kind,"campaign":campaign,"round":round_id,"created_at":created,"expires_at":expiry,"artifact_count":len(files),"signer":data["key_id"],"verified_at":int(checked)}
