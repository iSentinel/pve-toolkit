#!/usr/bin/python3
"""Disabled cluster acceptance until native SAN evidence is qualified."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

PLATFORMS = ("pve9",)


def load_evidence(path: Path) -> dict:
    """Refuse old evidence without reading arbitrary files."""
    raise ValueError("Native SAN qualification is pending")


def platform_result(rows: list[dict], expected_nodes: int,
                    browser_verified: bool, browser_note: str,
                    browser_evidence: dict | None = None) -> dict:
    """Do not elevate unqualified observations into acceptance."""
    return {"ok": False, "host_ok": False, "browser_verified": False,
            "complete": False, "code": "NATIVE_SAN_QUALIFICATION_PENDING"}


def aggregate(rows: list[dict], expected_nodes: int,
              confirmations: dict[str, tuple[bool, str]],
              browser_evidence: dict[str, dict] | None = None) -> dict:
    """Return a pending verdict regardless of historical input."""
    result = platform_result([], expected_nodes, False, "")
    return {**result, "platforms": {"pve9": result.copy()}}


def main() -> int:
    """Report pending without opening or writing evidence."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, action="append", required=True)
    parser.add_argument("--expected-nodes", type=int, default=2)
    parser.add_argument("--pve9-browser-confirmed", action="store_true")
    parser.add_argument("--pve9-browser-note", default="")
    parser.add_argument("--pve9-browser-evidence", type=Path)
    parser.add_argument("--output", type=Path)
    parser.parse_args()
    print(json.dumps(aggregate([], 0, {})))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
