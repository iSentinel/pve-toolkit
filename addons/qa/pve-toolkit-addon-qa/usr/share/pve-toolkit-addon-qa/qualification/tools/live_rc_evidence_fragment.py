#!/usr/bin/python3
"""Export and import deterministic platform evidence fragments for live RC workspaces."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import tarfile
from typing import Any

PLATFORMS = ("pve8", "pve9")


def sha256_bytes(payload: bytes) -> str:
    """Return SHA-256 for one byte payload."""
    return hashlib.sha256(payload).hexdigest()


def workspace_version(root: Path) -> str:
    """Return the configured Suite version from one workspace."""
    data = json.loads((root / "workspace.json").read_text())
    version = str(data.get("suite_version") or "")
    if not version:
        raise ValueError("workspace Suite version is missing")
    return version


def evidence_files(root: Path, platform: str) -> list[Path]:
    """Return machine-readable evidence owned by one platform directory."""
    base = root / platform
    return sorted(path for path in base.rglob("*.json") if path.is_file())


def fragment_manifest(root: Path, platform: str, files: list[Path]) -> dict[str, Any]:
    """Build deterministic fragment metadata and file hashes."""
    base = root / platform
    rows = []
    for path in files:
        rows.append({"path": path.relative_to(base).as_posix(), "sha256": sha256_bytes(path.read_bytes())})
    return {"schema": 1, "kind": "pve-toolkit-live-rc-evidence-fragment",
            "suite_version": workspace_version(root), "platform": platform, "files": rows}


def add_bytes(tar: tarfile.TarFile, name: str, payload: bytes) -> None:
    """Add one normalized file to a deterministic tar archive."""
    info = tarfile.TarInfo(name)
    info.size = len(payload)
    info.mode = 0o644
    info.mtime = 0
    info.uid = info.gid = 0
    info.uname = info.gname = "root"
    tar.addfile(info, io.BytesIO(payload))


def export_fragment(root: Path, platform: str, output: Path) -> dict[str, Any]:
    """Export one platform's JSON evidence into a deterministic archive."""
    files = evidence_files(root, platform)
    manifest = fragment_manifest(root, platform, files)
    prefix = f"pve-toolkit-{manifest['suite_version']}-{platform}-evidence-fragment"
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as zipped:
            with tarfile.open(fileobj=zipped, mode="w", format=tarfile.PAX_FORMAT) as archive:
                add_bytes(archive, f"{prefix}/FRAGMENT.json",
                          (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode())
                base = root / platform
                for path in files:
                    add_bytes(archive, f"{prefix}/evidence/{path.relative_to(base).as_posix()}", path.read_bytes())
    return {"ok": True, "platform": platform, "files": len(files),
            "output": str(output), "sha256": sha256_bytes(output.read_bytes())}


def safe_relative(value: str) -> Path:
    """Reject absolute or traversal paths from fragment metadata."""
    path = Path(value)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise ValueError(f"unsafe fragment path: {value}")
    return path


def read_fragment(archive: Path) -> tuple[dict[str, Any], dict[str, bytes]]:
    """Read and validate one evidence fragment archive in memory."""
    with tarfile.open(archive, "r:gz") as handle:
        members = [member for member in handle.getmembers() if member.isfile()]
        manifest_members = [member for member in members if member.name.endswith("/FRAGMENT.json")]
        if len(manifest_members) != 1:
            raise ValueError("fragment must contain exactly one FRAGMENT.json")
        manifest = json.loads(handle.extractfile(manifest_members[0]).read())
        prefix = manifest_members[0].name.rsplit("/", 1)[0]
        payloads = {}
        for row in manifest.get("files", []):
            relative = safe_relative(str(row.get("path") or ""))
            member = handle.getmember(f"{prefix}/evidence/{relative.as_posix()}")
            payload = handle.extractfile(member).read()
            if sha256_bytes(payload) != row.get("sha256"):
                raise ValueError(f"fragment digest mismatch: {relative}")
            payloads[relative.as_posix()] = payload
    return manifest, payloads


def import_fragment(root: Path, archive: Path) -> dict[str, Any]:
    """Merge one verified platform fragment without overwriting differing evidence."""
    manifest, payloads = read_fragment(archive)
    platform = str(manifest.get("platform") or "")
    if platform not in PLATFORMS:
        raise ValueError("fragment platform is unsupported")
    if str(manifest.get("suite_version") or "") != workspace_version(root):
        raise ValueError("fragment Suite version differs from workspace")
    written, existing = [], []
    base = root / platform
    for name, payload in sorted(payloads.items()):
        target = base / safe_relative(name)
        if target.exists():
            if target.read_bytes() != payload:
                raise ValueError(f"existing evidence differs: {target}")
            existing.append(str(target))
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
        written.append(str(target))
    return {"ok": True, "platform": platform, "written": written, "existing": existing}


def parser() -> argparse.ArgumentParser:
    """Build the distributed evidence fragment CLI."""
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export")
    export.add_argument("--root", type=Path, required=True)
    export.add_argument("--platform", choices=PLATFORMS, required=True)
    export.add_argument("--output", type=Path, required=True)
    import_cmd = commands.add_parser("import")
    import_cmd.add_argument("--root", type=Path, required=True)
    import_cmd.add_argument("--archive", type=Path, required=True)
    return root


def main() -> int:
    """Export or import one platform evidence fragment."""
    args = parser().parse_args()
    try:
        if args.command == "export":
            report = export_fragment(args.root.resolve(), args.platform, args.output.resolve())
        else:
            report = import_fragment(args.root.resolve(), args.archive.resolve())
    except (OSError, ValueError, KeyError, RuntimeError, json.JSONDecodeError, tarfile.TarError) as exc:
        report = {"ok": False, "error": str(exc)}
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
