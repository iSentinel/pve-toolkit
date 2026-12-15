#!/usr/bin/python3
"""Transactional single-owner integration with versioned PVE anchor adapters."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

VERSION = "0.1.0"
UI = Path("/usr/share/pve-manager/index.html.tpl")
OPTIONAL_UI_DIR = Path("/usr/share/pve-manager/js")
SCAN = Path("/usr/share/perl5/PVE/API2/Storage/Scan.pm")
HTTP = Path("/usr/share/perl5/PVE/APIServer/AnyEvent.pm")
QEMU = Path("/usr/share/perl5/PVE/API2/Qemu.pm")
PLATFORM = Path("/usr/share/pve-toolkit/platform.json")
BACKUP_ROOT = Path("/var/lib/pve-toolkit/integration-backups")
MAX_BACKUP_BYTES = 512 * 1024 * 1024
MAX_BACKUP_AGE = 30 * 24 * 60 * 60
MIN_SNAPSHOT_FREE = 512 * 1024 * 1024
MAX_WRITE_GROWTH = 1024 * 1024
MAX_ANCHOR_INDENT = 64
REPAIRED_ANCHOR_INDENT = "    "
MAX_ORPHAN_TEMP_BYTES = 512 * 1024 * 1024
INTEGRATION_LOCK = Path("/run/lock/pve-toolkit-integration.lock")
LOCK_TIMEOUT = 60
ANCHOR_LIMITS = {
    UI: 8 * 1024 * 1024,
    SCAN: 8 * 1024 * 1024,
    HTTP: 16 * 1024 * 1024,
    QEMU: 32 * 1024 * 1024,
}
UI_BEGIN, UI_END = "<!-- PVE-TOOLKIT BEGIN -->", "<!-- PVE-TOOLKIT END -->"
SCAN_BEGIN, SCAN_END = "# PVE-TOOLKIT BEGIN", "# PVE-TOOLKIT END"
HTTP_BEGIN = "# >>> PVE-TOOLKIT request dispatcher"
HTTP_END = "# <<< PVE-TOOLKIT request dispatcher"
QEMU_BEGIN = "# >>> PVE-TOOLKIT VM pre-start hook"
QEMU_END = "# <<< PVE-TOOLKIT VM pre-start hook"
NATIVE_GUARDS = ("migrate_vm", "snapshot", "clone_vm", "rollback", "delsnapshot", "move_vm_disk", "remote_migrate_vm", "update_vm", "template")


def _native_guard_markers(action):
    return ("# >>> PVE-TOOLKIT native guard " + action,
            "# <<< PVE-TOOLKIT native guard " + action)


def _strip_native_guards(text):
    # Also remove future/unknown guards retained after downgrade, never arbitrary Perl code.
    while True:
        marker = re.search(r"# >>> PVE-TOOLKIT native guard ([A-Za-z0-9_]+)", text)
        if not marker:
            return text
        action = marker.group(1)
        begin, finish = _native_guard_markers(action)
        left = text.rfind("\n", 0, marker.start()) + 1
        entry = text[:left]
        legacy_entry = re.search(r"my\s*\(\$param(?:,\s*\$sync)?\)\s*=\s*@_;\n$", entry)
        text = strip_block(text, begin, finish)
        if legacy_entry:
            # Canonical upstream entries have one blank line; avoid adding trailing LF on reinstall.
            text = text[:left] + re.sub(r"^\n{2,}", "\n", text[left:])


def native_guard_entry(text, action):
    if action == "update_vm":
        pattern = r"my\s+\$update_vm_api\s*=\s*sub\s*\{\s*my\s*\(\$param,\s*\$sync\)\s*=\s*@_;"
        entry = re.search(pattern, text)
        if not entry or 'code => $update_vm_api' not in text or not re.search(r'[&]\$update_vm_api\(\$param,\s*1\)', text):
            raise RuntimeError("PVE Qemu.pm shared update adapter missing")
        return entry.end()
    anchor = re.search(r"name\s*=>\s*['\"]" + action + r"['\"]", text)
    if not anchor:
        raise RuntimeError("PVE Qemu.pm native operation anchor missing: " + action)
    next_method = text.find("__PACKAGE__->register_method", anchor.end())
    end = next_method if next_method >= 0 else len(text)
    entry = re.search(r"code\s*=>\s*sub\s*\{\s*my\s*\(\$param\)\s*=\s*@_;", text[anchor.end():end])
    if not entry:
        raise RuntimeError("PVE Qemu.pm native code adapter missing: " + action)
    return anchor.end() + entry.end()


def native_guard_valid(text, action):
    begin, finish = _native_guard_markers(action)
    if text.count(begin) != 1 or text.count(finish) != 1:
        return False
    try:
        entry = native_guard_entry(text, action)
    except RuntimeError:
        return False
    start, end = text.index(begin), text.index(finish)
    return bool(entry < start < end and not text[entry:start].strip()
                and "guard_native('" + action + "'" in text[start:end])


def pre_start_valid(text):
    if text.count(QEMU_BEGIN) != 1 or text.count(QEMU_END) != 1:
        return False
    try:
        match = re.search(_adapter()["qemu"], text, re.M)
    except RuntimeError:
        return False
    start, end = text.index(QEMU_BEGIN), text.index(QEMU_END) + len(QEMU_END)
    return bool(match and start < end <= match.start() and not text[end:match.start()].strip()
                and "QemuHook::before_start" in text[start:end])


def _install_native_guards(text):
    for action in NATIVE_GUARDS:
        position = native_guard_entry(text, action)
        begin, finish = _native_guard_markers(action)
        block = ("\n        " + begin + "\n        if (-f '/usr/share/perl5/PVE/PVEToolkit/QemuHook.pm' "
                 + "|| -f '/usr/share/perl5/PVE/VirtualNVMe/Activation.pm') { "
                 + "eval { require PVE::PVEToolkit::QemuHook; "
                 + "PVE::PVEToolkit::QemuHook::guard_native('" + action + "', $param); 1; } "
                 + "or die \"PVE Toolkit native operation guard failed: $@\"; }\n        " + finish)
        text = text[:position] + block + text[position:]
    return text
ADAPTERS = {
    "pve9": {"ui": "pvemanagerlib.js", "http": r"^(?P<indent>[ \t]*)if \(\$path =~ m/\^\\Q\$base_uri\\E/\) \{",
             "qemu": r"^(?P<indent>[ \t]*)(?P<anchor>PVE::QemuServer::vm_start\([^\n]*\);)"},
}


def strip_block(text: str, begin: str, end: str) -> str:
    """Remove complete marker blocks without retaining their line indentation."""
    while begin in text:
        start = text.index(begin)
        finish = text.find(end, start + len(begin))
        if finish < 0:
            raise RuntimeError(f"unterminated integration marker: {begin}")
        left = text.rfind("\n", 0, start) + 1
        if text[left:start].strip():
            left = start
        right = finish + len(end)
        newline = text.find("\n", right)
        if newline >= 0 and not text[right:newline].strip():
            right = newline + 1
        text = text[:left] + text[right:]
    return text


def _validate_anchor(path: Path) -> None:
    """Reject a missing or abnormally large Proxmox integration anchor."""
    limit = ANCHOR_LIMITS.get(path)
    size = path.stat().st_size
    if limit and size > limit:
        raise RuntimeError(
            f"refusing integration refresh: {path} is {size} bytes; "
            f"expected <= {limit} bytes. Repair the Proxmox-owned file first")


def _read_anchor(path: Path) -> str:
    """Read one validated PVE anchor without following a growth cascade."""
    _validate_anchor(path)
    with path.open(encoding="utf-8", newline="") as source:
        return source.read()


def _validate_replacement(path: Path, text: str) -> None:
    """Reject unexpectedly large generated PVE integration output."""
    current = path.stat().st_size
    encoded = len(text.encode("utf-8"))
    limit = ANCHOR_LIMITS.get(path, current + MAX_WRITE_GROWTH)
    if encoded > limit or encoded > current + MAX_WRITE_GROWTH:
        raise RuntimeError(f"refusing abnormal integration growth for {path}: {current} -> {encoded} bytes")


def _fsync_directory(path: Path) -> None:
    """Flush one directory entry update after an atomic replacement."""
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def write_atomic(path: Path, text: str) -> None:
    """Replace a PVE-owned file atomically and remove failed temp files."""
    _validate_anchor(path)
    _validate_replacement(path, text)
    info = path.stat()
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent,
            prefix="." + path.name + ".", delete=False,
        ) as handle:
            temporary = Path(handle.name)
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        shutil.copystat(path, temporary, follow_symlinks=False)
        try:
            os.chown(temporary, info.st_uid, info.st_gid)
        except PermissionError:
            pass
        os.replace(temporary, path)
        temporary = None
        _fsync_directory(path.parent)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _platform_flavor() -> str:
    """Return the installed PVE adapter flavor."""
    try:
        return str(json.loads(PLATFORM.read_text()).get("flavor") or "pve9")
    except (OSError, ValueError, TypeError):
        return "pve9"


def _adapter() -> dict[str, str]:
    """Return integration anchors for the installed PVE major."""
    flavor = _platform_flavor()
    if flavor not in ADAPTERS:
        raise RuntimeError(f"unsupported integration adapter: {flavor}")
    return ADAPTERS[flavor]


def _normalize_anchor_indent(text: str, pattern: str, label: str):
    """Repair pathological generated indentation and return a fresh regex match."""
    match = re.search(pattern, text, re.M)
    if not match:
        return text, None
    indent = match.group("indent")
    if len(indent) <= MAX_ANCHOR_INDENT:
        return text, match
    start, finish = match.span("indent")
    text = text[:start] + REPAIRED_ANCHOR_INDENT + text[finish:]
    match = re.search(pattern, text, re.M)
    if not match:
        raise RuntimeError(f"failed to repair {label} integration indentation")
    return text, match




def _ui_block() -> str:
    """Return synchronous Core and optional native-storage browser assets."""
    lines = [
        UI_BEGIN,
        f'    <script type="text/javascript" src="/pve2/js/pve-toolkit.js?ver={VERSION}"></script>',
    ]
    for asset in sorted(OPTIONAL_UI_DIR.glob("pve-toolkit-pve-optional-*.js")):
        lines.append(
            f'    <script type="text/javascript" src="/pve2/js/{asset.name}?ver={VERSION}"></script>'
        )
    if (OPTIONAL_UI_DIR.parent/'css/pve-toolkit-storage.css').is_file():
        lines.append(f'    <link rel="stylesheet" href="/pve2/css/pve-toolkit-storage.css?ver={VERSION}" />')
    lines.append(UI_END)
    return "\n".join(lines)


def install_ui(path: Path) -> None:
    """Install browser assets required before native PVE menus are built."""
    text = strip_block(_read_anchor(path), UI_BEGIN, UI_END)
    marker = _adapter()["ui"]
    anchors = [line for line in text.splitlines(keepends=True)
               if marker in line]
    if len(anchors) != 1 or not anchors[0].endswith("\n"):
        raise RuntimeError("expected one complete PVE UI bootstrap line")
    anchor = anchors[0]
    write_atomic(path, text.replace(anchor, anchor + _ui_block() + "\n", 1))


def install_scan(path: Path) -> None:
    """Keep the final Perl success statement and its line endings intact."""
    text = strip_block(_read_anchor(path), SCAN_BEGIN, SCAN_END)
    final = re.search(r"(?m)^1;[ \t]*(?:\r?\n)*\Z", text)
    if not final or "package PVE::API2::Storage::Scan;" not in text:
        raise RuntimeError("unexpected Storage/Scan.pm layout")
    # Both line breaks belong to the removable block. An extra leading
    # newline here would accumulate on every dpkg refresh.
    block = (
        f"{SCAN_BEGIN}\n"
        "eval { require PVE::API2::Storage::PVEToolkitScan; 1; } "
        'or warn "PVE Toolkit scan integration unavailable: $@";\n'
        f"{SCAN_END}\n"
    )
    index = final.start()
    write_atomic(path, text[:index] + block + text[index:])


def _http_block(indent: str) -> str:
    """Return a minimal call into the package-owned HTTP adapter."""
    lines = [HTTP_BEGIN,
             "my $pvetk_handled = eval { require PVE::PVEToolkit::Proxy; PVE::PVEToolkit::Proxy::handle($self, $reqstate, $method, $r->uri, $path); };",
             "die \"PVE Toolkit proxy error: $@\" if $@; return if $pvetk_handled;",
             HTTP_END]
    return "\n".join(indent + line for line in lines) + "\n"


def install_http(path: Path) -> None:
    """Install one minimal dispatcher before API/static path branching."""
    text = strip_block(_read_anchor(path), HTTP_BEGIN, HTTP_END)
    text, match = _normalize_anchor_indent(text, _adapter()["http"], "AnyEvent.pm")
    if not match or text.rfind("sub handle_request", 0, match.start()) < 0:
        raise RuntimeError("PVE AnyEvent handle_request adapter anchor not found")
    write_atomic(path, text[:match.start()] + _http_block(match.group("indent")) + text[match.start():])


def _qemu_block(indent: str) -> str:
    """Return a minimal call into the package-owned pre-start adapter."""
    line = ("eval { require PVE::PVEToolkit::QemuHook; PVE::PVEToolkit::QemuHook::before_start($vmid); 1; } "
            "or die \"PVE Toolkit pre-start hook failed for VM $vmid: $@\";")
    return f"{indent}{QEMU_BEGIN}\n{indent}{line}\n{indent}{QEMU_END}\n"


def install_qemu(path: Path) -> None:
    """Install one minimal VM pre-start hook before native vm_start."""
    text = _strip_native_guards(strip_block(_read_anchor(path), QEMU_BEGIN, QEMU_END))
    text, match = _normalize_anchor_indent(text, _adapter()["qemu"], "Qemu.pm")
    if not match:
        raise RuntimeError("PVE Qemu.pm vm_start adapter anchor not found")
    write_atomic(path, _install_native_guards(text[:match.start()] + _qemu_block(match.group("indent")) + text[match.start():]))


def remove(path: Path, begin: str, end: str) -> None:
    """Remove only one explicitly marked Core block."""
    if not path.exists():
        return
    text = strip_block(_read_anchor(path), begin, end)
    write_atomic(path, text)


def _digest(path: Path) -> str:
    """Return one file SHA-256 digest."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _anchor_temp_files(path: Path) -> list[Path]:
    """Return regular atomic-write siblings belonging to one PVE anchor."""
    prefix = f".{path.name}."
    rows = []
    for candidate in path.parent.glob(prefix + "*"):
        suffix = candidate.name[len(prefix):]
        if not re.fullmatch(r"[A-Za-z0-9_-]{6,32}", suffix):
            continue
        if candidate.is_symlink() or not candidate.is_file():
            continue
        rows.append(candidate)
    return rows


def _guard_orphan_temps(paths: tuple[Path, ...]) -> None:
    """Block refresh before a large orphan atomic-write file grows again."""
    offenders = []
    for anchor in paths:
        for candidate in _anchor_temp_files(anchor):
            try:
                size = candidate.stat().st_size
            except OSError:
                continue
            if size >= MAX_ORPHAN_TEMP_BYTES:
                offenders.append(f"{candidate} ({size} bytes)")
    if offenders:
        joined = "; ".join(offenders)
        raise RuntimeError(
            "refusing integration refresh: oversized orphan atomic-write "
            f"temporary file(s): {joined}. Use Performance > Disk usage safe cleanup")


@contextmanager
def _integration_lock():
    """Serialize mutating integration operations with a bounded wait."""
    INTEGRATION_LOCK.parent.mkdir(parents=True, exist_ok=True)
    with INTEGRATION_LOCK.open("a+") as handle:
        deadline = time.monotonic() + LOCK_TIMEOUT
        while True:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("another PVE Toolkit PVE integration refresh is still running") from None
                time.sleep(0.25)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _ensure_snapshot_space(paths: tuple[Path, ...]) -> None:
    """Require bounded anchor sizes and enough free space for rollback data."""
    for path in paths:
        _validate_anchor(path)
    required = sum(path.stat().st_size for path in paths) + MIN_SNAPSHOT_FREE
    free = shutil.disk_usage(BACKUP_ROOT.parent).free
    if free < required:
        raise RuntimeError(f"insufficient free space for integration rollback: need {required}, have {free} bytes")


def _snapshot(paths: tuple[Path, ...]) -> Path:
    """Create a bounded rollback snapshot before mutating PVE-owned files."""
    _ensure_snapshot_space(paths)
    BACKUP_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = BACKUP_ROOT / f"{int(time.time())}-{os.getpid()}"
    target.mkdir(mode=0o700)
    rows = []
    try:
        for index, path in enumerate(paths):
            copy = target / f"{index}.bak"
            shutil.copy2(path, copy)
            rows.append({"path": str(path), "copy": copy.name, "sha256": _digest(path)})
        payload = {"version": VERSION, "files": rows}
        (target / "manifest.json").write_text(json.dumps(payload, indent=2) + "\n")
    except Exception:
        shutil.rmtree(target, ignore_errors=True)
        raise
    return target


def _restore(snapshot: Path) -> None:
    """Restore every file captured in one rollback snapshot."""
    data = json.loads((snapshot / "manifest.json").read_text())
    for row in data["files"]:
        source, target = snapshot / row["copy"], Path(row["path"])
        shutil.copy2(source, target)


def _perl_check(path: Path) -> None:
    """Fail on Perl syntax errors while preserving unexpected warnings."""
    result = subprocess.run(["perl", "-T", "-I/usr/share/perl5", "-c", str(path)], text=True, capture_output=True, timeout=30)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f"Perl validation failed: {path}")
    warnings = [line for line in result.stderr.splitlines() if " syntax OK" not in line]
    if path == QEMU:
        expected = re.compile(r"^Subroutine assert_scsi_feature_compatibility redefined at .*/PVE/API2/Qemu\.pm line \d+\.$")
        warnings = [line for line in warnings if not expected.match(line)]
    for line in warnings:
        print(line)
    print(f"{path} syntax OK")


def verify_installed() -> None:
    """Verify marker count, adapter placement, and Perl syntax."""
    checks = ((UI, UI_BEGIN), (SCAN, SCAN_BEGIN), (HTTP, HTTP_BEGIN), (QEMU, QEMU_BEGIN))
    for path, marker in checks:
        if _read_anchor(path).count(marker) != 1:
            raise RuntimeError(f"integration marker drift: {path}")
    qemu = _read_anchor(QEMU)
    for action in NATIVE_GUARDS:
        begin, finish = _native_guard_markers(action)
        if not native_guard_valid(qemu, action):
            raise RuntimeError("native operation guard drift: " + action)
    if not pre_start_valid(qemu):
        raise RuntimeError("VM pre-start hook placement drift")
    http = _read_anchor(HTTP)
    branch = re.search(_adapter()["http"], http, re.M)
    if not branch or http.index(HTTP_BEGIN) > branch.start():
        raise RuntimeError("PVE Toolkit HTTP hook is after PVE API/static branching")
    for path in (SCAN, HTTP, QEMU):
        _perl_check(path)
    _perl_check(Path("/usr/share/perl5/PVE/PVEToolkit/Proxy.pm"))
    _perl_check(Path("/usr/share/perl5/PVE/PVEToolkit/QemuHook.pm"))


def _tree_bytes(path: Path) -> int:
    """Return allocated payload bytes for a small package-owned backup tree."""
    total = 0
    for item in path.rglob("*"):
        try:
            total += item.stat().st_size if item.is_file() else 0
        except OSError:
            continue
    return total


def _prune_backups(keep: int = 5) -> None:
    """Bound rollback snapshots by count, age, and total payload bytes."""
    if not BACKUP_ROOT.exists():
        return
    now = time.time()
    rows = sorted(
        (p for p in BACKUP_ROOT.iterdir() if p.is_dir()),
        key=lambda p: p.name, reverse=True)
    kept_bytes = 0
    for index, path in enumerate(rows):
        size = _tree_bytes(path)
        too_old = now - path.stat().st_mtime > MAX_BACKUP_AGE
        overflow = kept_bytes + size > MAX_BACKUP_BYTES
        if index >= keep or too_old or overflow:
            shutil.rmtree(path, ignore_errors=True)
        else:
            kept_bytes += size


def install_all() -> None:
    """Install all hooks transactionally and roll back on validation failure."""
    paths = (UI, SCAN, HTTP, QEMU)
    _guard_orphan_temps(paths)
    snapshot = _snapshot(paths)
    try:
        install_ui(UI)
        install_scan(SCAN)
        install_http(HTTP)
        install_qemu(QEMU)
        verify_installed()
    except Exception:
        try:
            _restore(snapshot)
        finally:
            shutil.rmtree(snapshot, ignore_errors=True)
        raise
    _prune_backups()


def remove_all() -> None:
    """Remove only Core-owned markers; package-owned modules stay untouched."""
    paths = (UI, SCAN, HTTP, QEMU)
    _guard_orphan_temps(paths)
    snapshot = _snapshot(paths)
    try:
        remove(UI, UI_BEGIN, UI_END)
        remove(SCAN, SCAN_BEGIN, SCAN_END)
        remove(HTTP, HTTP_BEGIN, HTTP_END)
        remove(QEMU, QEMU_BEGIN, QEMU_END)
        write_atomic(QEMU, _strip_native_guards(_read_anchor(QEMU)))
    except Exception:
        _restore(snapshot)
        raise
    finally:
        shutil.rmtree(snapshot, ignore_errors=True)


def rollback_latest() -> None:
    """Restore the newest recorded integration snapshot."""
    rows = sorted((p for p in BACKUP_ROOT.glob("*") if p.is_dir()), key=lambda p: p.name)
    if not rows:
        raise RuntimeError("no integration rollback snapshot is available")
    _restore(rows[-1])


def record_integration_status(ok: bool, error: str | None = None) -> None:
    """Create or replace diagnostics independently of existing PVE anchors."""
    path = BACKUP_ROOT.parent / "integration-status.json"
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if path.parent.is_symlink():
            raise OSError("integration state directory is a symlink")
        data = dict(ok=ok, version=VERSION, updated_at=time.time())
        if error is not None:
            data["error"] = error
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                         prefix=".integration-status-", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(json.dumps(data) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        _fsync_directory(path.parent)
    except OSError as exc:
        print(f"PVE Toolkit: cannot record integration status: {exc}", file=sys.stderr)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main() -> int:
    """Refuse direct host integration until native anchor qualification."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "verify", "remove", "rollback"))
    parser.parse_args()
    parser.error("Private development checkpoint: Core integration is not qualified")


if __name__ == "__main__":
    raise SystemExit(main())
