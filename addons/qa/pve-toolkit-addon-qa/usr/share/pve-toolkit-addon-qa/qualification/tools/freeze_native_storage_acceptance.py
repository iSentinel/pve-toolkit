#!/usr/bin/python3
"""Freeze a privacy-safe native-storage field acceptance summary."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def platform_summary(row: dict) -> dict:
    """Return host-agnostic evidence for one platform verdict."""
    host_hashes = sorted(
        str(item.get("sha256") or "")
        for item in row.get("host_evidence", [])
        if item.get("sha256")
    )
    browser = row.get("browser_evidence") or {}
    return {
        "ok": bool(row.get("ok")),
        "host_ok": bool(row.get("host_ok")),
        "host_count": len(host_hashes),
        "host_evidence_sha256": host_hashes,
        "browser_verified": bool(row.get("browser_verified")),
        "browser_evidence_sha256": str(browser.get("sha256") or ""),
    }


def sanitize(report: dict, suite_version: str) -> dict:
    """Return a durable report without node names, paths, or image filenames."""
    if report.get("kind") != "pve-toolkit-native-storage-cluster-acceptance":
        raise ValueError("unexpected native-storage acceptance kind")
    platforms = {
        name: platform_summary(report.get("platforms", {}).get(name, {}))
        for name in ("pve8", "pve9")
    }
    ok = bool(report.get("ok")) and all(row["ok"] for row in platforms.values())
    return {
        "schema": 1,
        "kind": "pve-toolkit-native-storage-field-acceptance",
        "suite_version": suite_version,
        "ok": ok,
        "platforms": platforms,
    }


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
