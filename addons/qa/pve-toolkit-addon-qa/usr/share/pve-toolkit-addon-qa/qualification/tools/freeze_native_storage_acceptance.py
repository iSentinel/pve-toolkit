#!/usr/bin/python3
"""Freeze a privacy-safe native-storage field acceptance summary."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def platform_summary(row: dict) -> dict:
    """Return held status without trusting or exposing input claims."""
    return {"ok": False, "host_ok": False, "host_count": None,
            "browser_verified": False, "native_verified": False}


def sanitize(report: dict, suite_version: str) -> dict:
    """Return only a fixed held PVE9 projection, never field acceptance."""
    if (type(report) is not dict or
            report.get("kind") != "pve-toolkit-native-storage-cluster-acceptance"
            or suite_version != "0.1.0"):
        raise ValueError("Invalid PVE9 summary scope")
    return {"schema": 1, "kind": "pve-toolkit-native-storage-field-acceptance",
            "suite_version": "0.1.0", "ok": False, "complete": False,
            "code": "NATIVE_SAN_QUALIFICATION_PENDING",
            "platforms": {"pve9": platform_summary({})},
            "publication_allowed": False}


def parse_args() -> argparse.Namespace:
    """Parse the cluster report and sanitized output path."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--suite-version", required=True)
    parser.add_argument("--output", type=Path, required=True)
    return parser.parse_args()


def main() -> int:
    """Refuse legacy qualification while native acceptance is migrated."""
    parse_args()
    print(json.dumps({"ok": False, "complete": False,
                      "code": "NATIVE_SAN_QUALIFICATION_PENDING"}))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
