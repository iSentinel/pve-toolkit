#!/usr/bin/python3
"""Disabled host acceptance until native SAN evidence is qualified."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def evaluate_host(manifest: dict, index_text: str, storage_text: str) -> dict:
    """Reject legacy host inputs without probing a host."""
    return {"ok": False, "host_ok": False, "complete": False,
            "code": "NATIVE_SAN_QUALIFICATION_PENDING"}


def evaluate(manifest: dict, index_text: str, storage_text: str) -> dict:
    """Keep the old import entrypoint fail closed."""
    return evaluate_host(manifest, index_text, storage_text)


def browser_result(confirmed: bool, note: str) -> dict:
    """Do not accept a boolean or historical browser claim."""
    return {"required": True, "verified": False, "method": "pending"}


def final_result(host: dict, browser: dict) -> dict:
    """A caller cannot promote arbitrary host or browser dictionaries."""
    return {"ok": False, "host_ok": False, "browser_verified": False,
            "complete": False, "code": "NATIVE_SAN_QUALIFICATION_PENDING"}


def node_evidence_name(platform: str, node: str) -> str:
    """Return a pseudonymous filename for the supported platform."""
    if platform != "pve9" or not node:
        raise ValueError("Unsupported platform or missing node")
    digest = hashlib.sha256(node.encode()).hexdigest()[:12]
    return f"{platform}-node-{digest}-native-storage.json"


def main() -> int:
    """Report pending without reading or writing evidence."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--browser-confirmed", action="store_true")
    parser.add_argument("--browser-note", default="")
    parser.parse_args()
    print(json.dumps(final_result({}, {})))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
