#!/usr/bin/python3
"""Held QA automation entry points; no native dispatch or state publication."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from qa_automation_contract import SCHEMA, read_policy

STATE_ROOT=Path("/var/lib/pve-toolkit-qa-automation")  # Outside removable Suite/QA payloads.
ACTIVE={"queued","running","starting"}
TERMINAL={"done","error","cancelled","deferred"}
ENDPOINTS={"status":"pve-toolkit-qa-automation-capabilities","prerequisites":"pve-toolkit-qa-prerequisites","job":"pve-toolkit-qa-run-status","start":"pve-toolkit-qa-run-start","cancel":"pve-toolkit-qa-run-cancel","archive":"pve-toolkit-qa-cluster-archive","archive-request":"pve-toolkit-qa-archive-request-status"}


def private_directory(path,create=False):
    """Refuse the unqualified automation path before I/O."""
    raise PermissionError("QA automation is held pending qualification")


def save(path,data):
    """Refuse the unqualified automation path before I/O."""
    raise PermissionError("QA automation is held pending qualification")


def lock(path):
    """Refuse the unqualified automation path before I/O."""
    raise PermissionError("QA automation is held pending qualification")


class Backend:
    def call(self,node,operation,params=None):
        """Refuse the unqualified automation path before I/O."""
        raise PermissionError("QA automation is held pending qualification")


class HTTPBackend:
    """Held HTTP transport; never acquire credentials or CA files."""
    def __init__(self,url,token_file,actor,ca_file=None):
        """Refuse the unqualified automation path before I/O."""
        raise PermissionError("QA automation is held pending qualification")

    def call(self,node,operation,params=None):
        """Refuse the unqualified automation path before I/O."""
        raise PermissionError("QA automation is held pending qualification")


class Controller:
    """Held controller; preserve historical method names without effects."""
    def __init__(self,request,policy,actor,backend=None,root=None,clock=None):
        """Refuse the unqualified automation path before I/O."""
        raise PermissionError("QA automation is held pending qualification")

    def initialize(self):
        """Refuse the unqualified automation path before I/O."""
        raise PermissionError("QA automation is held pending qualification")

    def read(self):
        """Refuse the unqualified automation path before I/O."""
        raise PermissionError("QA automation is held pending qualification")

    def write(self,s):
        """Refuse the unqualified automation path before I/O."""
        raise PermissionError("QA automation is held pending qualification")

    def blocked(self,s,reason,detail,*,resume=None):
        """Refuse the unqualified automation path before I/O."""
        raise PermissionError("QA automation is held pending qualification")

    def matching(self,data,s,node):
        """Refuse the unqualified automation path before I/O."""
        raise PermissionError("QA automation is held pending qualification")

    def exact_job(self,job,s,node):
        """Refuse the unqualified automation path before I/O."""
        raise PermissionError("QA automation is held pending qualification")

    def submit_params(self,s):
        """Refuse the unqualified automation path before I/O."""
        raise PermissionError("QA automation is held pending qualification")

    def resume(self,*,browser="",prepared=""):
        """Refuse the unqualified automation path before I/O."""
        raise PermissionError("QA automation is held pending qualification")

    def attach_browser(self,reference):
        """Refuse the unqualified automation path before I/O."""
        raise PermissionError("QA automation is held pending qualification")

    def tick(self):
        """Refuse the unqualified automation path before I/O."""
        raise PermissionError("QA automation is held pending qualification")

    def cancel(self):
        """Refuse the unqualified automation path before I/O."""
        raise PermissionError("QA automation is held pending qualification")


def main():
    parser=argparse.ArgumentParser(prog="pve-toolkit-qa-automation",description=__doc__)
    parser.add_argument("operation",choices=("plan","run","status","resume","cancel"));parser.add_argument("--request",required=True);parser.add_argument("--policy",required=True);parser.add_argument("--actor",default="root@pam");parser.add_argument("--browser-evidence",default="");parser.add_argument("--prepared-evidence",default="");parser.add_argument("--api-url");parser.add_argument("--token-file");parser.add_argument("--ca-file")
    parser.parse_args()
    print(json.dumps({"ok": False, "complete": False, "schema": SCHEMA,
                      "reason_code": "QA_MIGRATION_PENDING"}))
    return 2


if __name__=="__main__":raise SystemExit(main())
