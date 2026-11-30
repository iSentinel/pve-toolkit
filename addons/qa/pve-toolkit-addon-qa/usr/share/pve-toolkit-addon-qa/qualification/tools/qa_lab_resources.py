"""Read-only disposable identity checks; never clone, start, stop or repair VMs."""
from pathlib import Path

def validate_resources(query, policy):
    """Refuse resource admission pending independent disposable-VM qualification."""
    raise PermissionError("Disposable VM admission is not qualified for this checkpoint")


def require_authority(policy,actor,run):
    import json
    scope={"actor":actor,"flavor":policy["platform"],"nodes":policy["nodes"],"vmids":policy["resources"]["vmids"],"storages":policy["resources"]["storages"]}
    result=run(["/usr/bin/perl",str(Path(__file__).with_name("qa_authority.pl")),json.dumps(scope)],capture_output=True,text=True,check=False,timeout=8)
    if result.returncode:raise PermissionError("Current QA service identity/expiry/resource ACL refused: "+result.stderr[-1024:])
    data=json.loads(result.stdout)
    if data.get("ok") is not True or data.get("actor")!=actor:raise PermissionError("Native QA authority is unknown")
