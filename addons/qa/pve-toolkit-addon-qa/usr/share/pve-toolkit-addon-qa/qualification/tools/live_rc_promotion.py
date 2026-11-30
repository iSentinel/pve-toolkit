#!/usr/bin/python3
"""Create a deterministic release-signoff record from a passing live RC campaign."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import tarfile
from typing import Any


def load_sibling(filename: str, name: str):
    """Import one sibling verifier without relying on process sys.path."""
    path = Path(__file__).with_name(filename)
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load helper: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ACCEPTANCE = load_sibling("live_rc_acceptance.py", "pve_toolkit_live_rc_promotion_acceptance")
PREFLIGHT = load_sibling("live_rc_preflight.py", "pve_toolkit_live_rc_promotion_write")


def canonical(data: Any) -> bytes:
    """Return stable JSON bytes used by promotion digests."""
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode()


def sha256_file(path: Path) -> str:
    """Return SHA-256 for one file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def bundle_records(path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """Load BUNDLE.json and ACCEPTANCE.json from one sealed evidence archive."""
    with tarfile.open(path, "r:gz") as archive:
        members = [member for member in archive.getmembers() if member.isfile()]
        bundle = [member for member in members if member.name.endswith("/BUNDLE.json")]
        acceptance = [member for member in members if member.name.endswith("/ACCEPTANCE.json")]
        if len(bundle) != 1 or len(acceptance) != 1:
            raise ValueError("sealed evidence archive is missing unique metadata records")
        bundle_data = json.loads(archive.extractfile(bundle[0]).read())
        acceptance_data = json.loads(archive.extractfile(acceptance[0]).read())
    return bundle_data, acceptance_data


def package_versions(root: Path) -> dict[str, dict[str, str]]:
    """Return exact six-package identities from both workspace manifests."""
    result = {}
    for platform in ("pve8", "pve9"):
        _, versions = ACCEPTANCE.manifest_versions(root / platform / "manifest.json")
        result[platform] = versions
    return result


def promotion(root: Path, evidence: Path) -> dict[str, Any]:
    """Build one deterministic signoff-ready record after complete live PASS."""
    accepted = ACCEPTANCE.acceptance(root)
    if not accepted.get("ok"):
        raise ValueError(f"live RC acceptance is blocked: {accepted.get('failed_sections')}")
    bundle, bundled_acceptance = bundle_records(evidence)
    suite_version = str(next(iter({row["suite_version"] for row in accepted["platforms"].values()})))
    if not bundle.get("acceptance_ok") or bundle.get("suite_version") != suite_version:
        raise ValueError("sealed evidence bundle metadata does not match live acceptance")
    if bundled_acceptance != accepted:
        raise ValueError("sealed evidence acceptance differs from current workspace acceptance")
    return {
        "schema": 1,
        "kind": "pve-toolkit-live-rc-promotion",
        "status": "ready-for-release-signoff",
        "suite_version": suite_version,
        "evidence_bundle": {"sha256": sha256_file(evidence), "name": evidence.name},
        "acceptance_sha256": hashlib.sha256(canonical(accepted)).hexdigest(),
        "packages": package_versions(root),
        "native_storage_ok": bool(accepted.get("native_storage", {}).get("ok")),
        "external_steps": ["production signing", "publication authorization", "release publication"],
    }


def markdown(record: dict[str, Any]) -> str:
    """Render a compact release-signoff handoff summary."""
    lines = [
        "# PVE Toolkit live RC promotion",
        "",
        f"Status: **{record['status']}**",
        f"Suite: `{record['suite_version']}`",
        f"Evidence SHA-256: `{record['evidence_bundle']['sha256']}`",
        "",
        "External steps still required:",
    ]
    lines.extend(f"- {item}" for item in record["external_steps"])
    return "\n".join(lines) + "\n"


def parser() -> argparse.ArgumentParser:
    """Build the promotion CLI."""
    root = argparse.ArgumentParser(description=__doc__)
    root.add_argument("--root", type=Path, required=True)
    root.add_argument("--evidence-bundle", type=Path, required=True)
    root.add_argument("--output", type=Path, required=True)
    root.add_argument("--markdown", type=Path)
    return root


def main() -> int:
    """Write a signoff-ready promotion record only after verified live PASS."""
    args = parser().parse_args()
    try:
        record = promotion(args.root.resolve(), args.evidence_bundle.resolve())
        payload = json.dumps(record, indent=2, sort_keys=True) + "\n"
        PREFLIGHT.atomic_write(args.output, payload)
        if args.markdown:
            PREFLIGHT.atomic_write(args.markdown, markdown(record))
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError, tarfile.TarError) as exc:
        record = {"ok": False, "error": str(exc)}
    print(json.dumps(record, indent=2, sort_keys=True))
    return 0 if record.get("status") == "ready-for-release-signoff" else 1


if __name__ == "__main__":
    raise SystemExit(main())
