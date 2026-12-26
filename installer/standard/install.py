#!/usr/bin/python3
"""Manifest-driven PVE Toolkit installer for bounded PVE platform flavors."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
import time
from pathlib import Path
import uuid



APT_LOCK_TIMEOUT = 600
# Private installer state, readable by root only. The receipt names the
# exact packages of the current run, so a later run can tell whether an
# interrupted dpkg transaction was started by this installer.
STATE_DIR = Path('/var/lib/pve-toolkit-installer')
RECEIPT = STATE_DIR / 'receipt.json'
INSTALLER_LOCK = Path('/run/lock/pve-toolkit-installer.lock')

MIN_INSTALL_FREE = 1024 * 1024 * 1024
ORPHAN_TEMP_BLOCK_BYTES = 512 * 1024 * 1024
PVE_ANCHOR_LIMITS = {
    Path('/usr/share/pve-manager/index.html.tpl'): 8 * 1024 * 1024,
    Path('/usr/share/perl5/PVE/API2/Nodes.pm'): 8 * 1024 * 1024,
    Path('/usr/share/perl5/PVE/API2/Storage/Scan.pm'): 8 * 1024 * 1024,
    Path('/usr/share/perl5/PVE/APIServer/AnyEvent.pm'): 16 * 1024 * 1024,
    Path('/usr/share/perl5/PVE/API2/Qemu.pm'): 32 * 1024 * 1024,
    Path('/usr/share/perl5/PVE/VZDump/QemuServer.pm'): 8 * 1024 * 1024,
}


def _oversized_anchor_temps() -> list[tuple[Path, int]]:
    """Return strict atomic-write siblings large enough to make refresh unsafe."""
    rows = []
    for anchor in PVE_ANCHOR_LIMITS:
        prefix = f'.{anchor.name}.'
        for path in anchor.parent.glob(prefix + '*'):
            suffix = path.name[len(prefix):]
            if path.is_symlink() or not re.fullmatch(r'[A-Za-z0-9_-]{6,32}', suffix):
                continue
            try:
                size = path.stat().st_size
            except OSError:
                continue
            if path.is_file() and size >= ORPHAN_TEMP_BLOCK_BYTES:
                rows.append((path, size))
    return rows


def _host_storage_preflight() -> None:
    """Fail before dpkg mutation when root space or PVE integration state is unsafe."""
    usage = shutil.disk_usage('/')
    if usage.free < MIN_INSTALL_FREE:
        raise RuntimeError(
            f'Insufficient free space on /: {usage.free} bytes available; '
            f'at least {MIN_INSTALL_FREE} bytes are required')
    for path, limit in PVE_ANCHOR_LIMITS.items():
        if path.exists() and path.stat().st_size > limit:
            raise RuntimeError(
                f'Refusing installation: Proxmox anchor {path} is {path.stat().st_size} bytes; '
                f'expected <= {limit}. Repair the Proxmox-owned file first')
    temps = _oversized_anchor_temps()
    if temps:
        detail = '; '.join(f'{path} ({size} bytes)' for path, size in temps)
        raise RuntimeError(
            'Refusing installation: oversized orphan integration temporary file(s): ' + detail +
            '. Use Performance > Disk usage safe cleanup before retrying')


def _recovery_commands(paths: list[str]) -> list[list[str]]:
    """Return the verified local-DEB recovery sequence for interrupted dpkg.

    Only the Suite packages are configured, never other packages that
    happen to wait for configuration (``dpkg --configure -a`` would).
    """
    packages = [_package_name(path) for path in paths]
    return [['dpkg', '--unpack', *paths], ['dpkg', '--configure', *packages]]


def _recover_interrupted_suite(paths: list[str]) -> None:
    """Replace stale package scripts before asking dpkg to finish configuration."""
    print('Repairing interrupted Suite transaction with verified local DEBs...', flush=True)
    for command in _recovery_commands(paths):
        subprocess.run(command, check=True)


def load_manifest(root: Path) -> dict:
    """Load the installer manifest."""
    return json.loads((root / 'manifest.json').read_text(encoding='utf-8'))


def package_paths(root: Path, manifest: dict, selected: list[str]) -> list[str]:
    """Validate package names and SHA256, then return absolute DEB paths."""
    return list(verified_packages(root, manifest, selected))


def verified_packages(root: Path, manifest: dict, selected: list[str]) -> dict[str, str]:
    """Check each DEB against SHA256SUMS; return {absolute path: verified SHA-256}.

    The digest is kept for the whole run, so a file replaced after this
    check is found when its staged copy is compared again.
    """
    names = [manifest['core_package']] + [
        manifest['modules'][key]['file'] for key in dict.fromkeys(selected)
    ]
    sums = {}
    for line in (root / 'checksums/SHA256SUMS').read_text().splitlines():
        digest, name = line.split(maxsplit=1)
        sums[name.removeprefix('*')] = digest
    paths = {}
    for name in names:
        if Path(name).name != name or not name.endswith('.deb'):
            raise ValueError('Invalid package filename in manifest')
        rel = 'packages/' + name
        path = root / rel
        if path.is_symlink() or not path.is_file():
            raise ValueError(f'Missing or unsafe package: {rel}')
        with path.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        if sums.get(rel) != digest:
            raise ValueError(f'SHA256 verification failed: {rel}')
        paths[str(path.resolve())] = digest
    return paths


def verify_deb_metadata(paths: list[str]) -> None:
    """Check internal control identity before giving local DEBs to APT."""
    for raw in paths:
        path = Path(raw)
        result = subprocess.run(['dpkg-deb','--field',raw,'Package','Version','Architecture'],
                                capture_output=True,text=True,check=True,timeout=15)
        fields = dict(line.split(': ',1) for line in result.stdout.splitlines() if ': ' in line)
        wanted = f"{fields.get('Package')}_{fields.get('Version')}_{fields.get('Architecture')}.deb"
        if path.name != wanted or fields.get('Architecture') != 'all':
            raise ValueError('DEB control identity differs from verified manifest: '+path.name)


def package_matrix(manifest: dict) -> list[tuple[str,str,str]]:
    """Implement the package matrix operation used by this module."""
    packages = [('core',manifest['core_package'])] + [(key,item['file']) for key,item in manifest['modules'].items()]
    rows=[]
    for label,file in packages:
        package=file.split('_',1)[0]
        result=subprocess.run(['dpkg-query','-W','-f=${Status}\t${Version}',package],
                              capture_output=True,text=True,check=False,timeout=10)
        status,_,version=result.stdout.strip().partition('\t')
        rows.append((label, status if result.returncode == 0 else 'not installed',version or '-'))
    return rows



def _candidate_package_versions(manifest: dict, selected: list[str] | None = None) -> dict[str, tuple[str, str]]:
    """Return package/version carried by this installer for each Suite label."""
    rows = {"core": manifest["core_package"]}
    keys = list(manifest["modules"]) if selected is None else list(dict.fromkeys(selected))
    rows.update({key: manifest["modules"][key]["file"] for key in keys})
    result = {}
    for label, filename in rows.items():
        package, version, _arch = filename.rsplit("_", 2)
        result[label] = (package, version)
    return result


def _dpkg_inventory() -> dict[str, tuple[str, str]]:
    """Return dpkg status and version for every package instance.

    Keys keep the architecture as dpkg prints it (``libfoo:i386``), so two
    instances of a multiarch package never hide each other. A failed query
    or a malformed or repeated row stops the installer: an incomplete
    inventory must not decide whether recovery is safe.
    """
    command = ["dpkg-query", "-W", "-f=${binary:Package}\t${Status}\t${Version}\n"]
    result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=20)
    if result.returncode:
        raise RuntimeError("dpkg-query inventory failed: " + result.stderr.strip())
    rows: dict[str, tuple[str, str]] = {}
    for line in result.stdout.splitlines():
        fields = line.split("\t")
        if (len(fields) != 3 or not fields[0] or fields[0] in rows
                or not _valid_status_row(*fields[1:])):
            raise RuntimeError("dpkg-query inventory has a malformed or repeated row: " + line)
        rows[fields[0]] = (fields[1], fields[2])
    if not rows:
        raise RuntimeError("dpkg-query inventory is empty")
    return rows


# The three words of a dpkg status: what is wanted, error flag, state.
DPKG_WANT = {"unknown", "install", "hold", "deinstall", "purge"}
DPKG_ERROR = {"ok", "reinstreq"}
DPKG_STATE = {"not-installed", "config-files", "half-installed", "unpacked",
              "half-configured", "triggers-awaited", "triggers-pending", "installed"}


def _valid_status_row(status: str, version: str) -> bool:
    """Return True for a well-formed dpkg status with a version where one is due.

    Only a package that is not installed at all may have no version.
    """
    words = status.split(" ")
    if len(words) != 3 or words[0] not in DPKG_WANT or words[1] not in DPKG_ERROR \
            or words[2] not in DPKG_STATE:
        return False
    return bool(version) or words[2] == "not-installed"


USABLE_DPKG_STATES = {
    "install ok installed", "install ok triggers-pending", "install ok triggers-awaited",
    "hold ok installed", "hold ok triggers-pending", "hold ok triggers-awaited",
}


def _unfinished_inventory(inventory: dict[str, tuple[str, str]]) -> dict[str, tuple[str, str]]:
    """Return wanted-installed packages whose dpkg state is not usable yet."""
    return {package: row for package, row in inventory.items()
            if row[0].split(" ", 1)[0] in {"install", "hold"}
            and row[0] not in USABLE_DPKG_STATES}


def _audit_packages(text: str, known: set[str]) -> set[str]:
    """Extract only real known package names from human-readable dpkg audit text."""
    packages = set()
    for line in text.splitlines():
        token = line.strip().split(None, 1)[0] if line.strip() else ""
        # Keep "libfoo:i386" as it is; fall back to the plain name.
        for name in (token, token.split(":", 1)[0]):
            if name in known:
                packages.add(name)
                break
    return packages


def _version_can_repair(candidate: str, installed: str) -> bool:
    """Return whether a verified local DEB is equal to or newer than installed."""
    result = subprocess.run(
        ["dpkg", "--compare-versions", candidate, "ge", installed],
        check=False, timeout=10,
    )
    return result.returncode == 0


def _audit_has_blocker(audited: set[str], unfinished: dict[str, tuple[str, str]],
                       inventory: dict[str, tuple[str, str]]) -> bool:
    """Reject audit entries only when their machine-readable state is unusable."""
    for package in audited:
        if package in unfinished:
            continue
        status = inventory.get(package, ("", ""))[0]
        if status not in USABLE_DPKG_STATES:
            return True
    return False


def _recoverable_suite_state(manifest: dict, selected: list[str] | None, broken,
                             unfinished: dict[str, tuple[str, str]], audit_text: str,
                             inventory: dict[str, tuple[str, str]]) -> bool:
    """Allow resume only when every unfinished dpkg package belongs to this Suite run."""
    allowed = {"install ok unpacked", "install ok half-configured"}
    if not broken or any(row[1] not in allowed for row in broken):
        return False
    candidates = _candidate_package_versions(manifest, selected)
    if any(label not in candidates for label, _status, _version in broken):
        return False
    package_names = {candidates[label][0] for label, _status, _version in broken}
    if set(unfinished) != package_names:
        return False
    audited = _audit_packages(audit_text, set(inventory))
    if _audit_has_blocker(audited, unfinished, inventory):
        return False
    return all(_version_can_repair(candidates[label][1], version)
               for label, _status, version in broken)

def check_dpkg_state(manifest: dict, selected: list[str] | None = None) -> None:
    """Reject unrelated dpkg damage while allowing a verified interrupted Suite run."""
    rows = package_matrix(manifest)
    good = {'not installed', *USABLE_DPKG_STATES}
    broken = [row for row in rows if row[1] not in good]
    inventory = _dpkg_inventory()
    unfinished = _unfinished_inventory(inventory)
    audit = subprocess.run(['dpkg', '--audit'], capture_output=True, text=True,
                           check=False, timeout=15)
    if audit.returncode:
        raise RuntimeError('dpkg --audit failed: ' + audit.stderr.strip())
    if not broken and not unfinished and not audit.stdout.strip():
        return False
    if _recoverable_suite_state(manifest, selected, broken, unfinished,
                                audit.stdout, inventory):
        # The caller prints the resume message once the receipt matches.
        return True
    details='; '.join(label+': '+status+' '+version for label,status,version in broken)
    raise RuntimeError('dpkg has unfinished package operations: '+(details or audit.stdout.strip())+
                       '. Inspect dpkg --audit and repair them before rerunning Suite.')


def print_package_matrix(manifest: dict) -> None:
    """Implement the print package matrix operation used by this module."""
    print('Suite package state after failure:',file=sys.stderr)
    for label,status,version in package_matrix(manifest):
        print(f'  {label:14} {status:28} {version}',file=sys.stderr)
    engine=subprocess.run(['/usr/bin/pve-toolkit-vnvme','--version'],capture_output=True,text=True,check=False,timeout=10)
    print('  Virtual NVMe engine: '+(engine.stdout.strip() or engine.stderr.strip() or 'unavailable'),file=sys.stderr)


def expand_selection(value: str, manifest: dict) -> list[str]:
    """Expand comma-separated module selection or the all alias."""
    items = [item.strip().lower() for item in value.split(',')]
    if 'all' in items:
        if len(items) != 1:
            raise ValueError("Use 'all' by itself, not together with other modules")
        return list(manifest['modules'])
    if not items or any(item not in manifest['modules'] for item in items):
        raise ValueError('Select one or more valid modules, or use all')
    return list(dict.fromkeys(items))


def toggle_tui_selection(selected: set[str], key: str) -> set[str]:
    """Toggle one TUI item while keeping All mutually exclusive."""
    updated = set(selected)
    if key == 'all':
        return set() if updated == {'all'} else {'all'}
    updated.discard('all')
    if key in updated:
        updated.remove(key)
    else:
        updated.add(key)
    return updated


def _put(window, y: int, x: int, text: str, attr: int = 0) -> None:
    """Write clipped text without letting curses abort on the last cell."""
    height, width = window.getmaxyx()
    if y < 0 or y >= height or x >= width - 1:
        return
    clipped = text[:max(0, width - x - 1)]
    try:
        window.addstr(y, max(0, x), clipped, attr)
    except Exception:
        pass


def _draw_box(window, top: int, left: int, height: int, width: int, curses) -> None:
    """Draw a centered installer frame with symmetric margins."""
    right = left + width - 1
    bottom = top + height - 1
    for x in range(left + 1, right):
        window.addch(top, x, curses.ACS_HLINE)
        window.addch(bottom, x, curses.ACS_HLINE)
    for y in range(top + 1, bottom):
        window.addch(y, left, curses.ACS_VLINE)
        window.addch(y, right, curses.ACS_VLINE)
    window.addch(top, left, curses.ACS_ULCORNER)
    window.addch(top, right, curses.ACS_URCORNER)
    window.addch(bottom, left, curses.ACS_LLCORNER)
    window.addch(bottom, right, curses.ACS_LRCORNER)


def _tui_geometry(window, manifest: dict) -> tuple[int, int, int, int]:
    """Return a balanced box sized to the actual labels and terminal."""
    rows = [('all', 'All modules (default)')] + [
        (key, data['title']) for key, data in manifest['modules'].items()
    ]
    terminal_h, terminal_w = window.getmaxyx()
    row_width = max(len(key) + len(label) + 9 for key, label in rows)
    prompt_width = len('Select modules. Core is always installed.') + 4
    wanted_w = max(54, row_width + 6, prompt_width + 4)
    box_w = min(wanted_w, max(30, terminal_w - 4))
    wanted_h = len(rows) + 8
    box_h = min(max(14, wanted_h), max(10, terminal_h - 2))
    top = max(0, (terminal_h - box_h) // 2)
    left = max(0, (terminal_w - box_w) // 2)
    return top, left, box_h, box_w


def _draw_selection_screen(stdscr, manifest, keys, selected, current, status, curses):
    """Draw one frame of the built-in module selection menu."""
    stdscr.erase()
    top, left, box_h, box_w = _tui_geometry(stdscr, manifest)
    if box_h < len(keys) + 6 or box_w < 40:
        raise RuntimeError("terminal is too small for the installer menu")
    _draw_box(stdscr, top, left, box_h, box_w, curses)
    title = f" PVE Toolkit {manifest['suite_version']} "
    _put(stdscr, top, left + max(2, (box_w - len(title)) // 2), title, curses.A_BOLD)
    _put(stdscr, top + 2, left + 3, "Select modules. Core is always installed.")
    for index, key in enumerate(keys):
        label = "All modules (default)" if key == "all" else manifest["modules"][key]["title"]
        mark = "[*]" if key in selected else "[ ]"
        attr = curses.A_REVERSE if index == current else 0
        _put(stdscr, top + 4 + index, left + 3, f"{mark} {key:<14} {label}", attr)
    _put(stdscr, top + box_h - 3, left + 3, status)
    footer = "Up/Down Move   Space Toggle   Enter Install   Esc Cancel"
    _put(stdscr, top + box_h - 2, left + max(2, (box_w - len(footer)) // 2), footer)
    stdscr.refresh()


def _selection_key(keycode, keys, selected, current, curses):
    """Apply one keyboard action and return updated selection state."""
    if keycode in (curses.KEY_UP, ord("k")):
        return selected, (current - 1) % len(keys), None
    if keycode in (curses.KEY_DOWN, ord("j")):
        return selected, (current + 1) % len(keys), None
    if keycode == ord(" "):
        return toggle_tui_selection(selected, keys[current]), current, None
    if keycode in (10, 13, curses.KEY_ENTER):
        result = list(keys[1:]) if "all" in selected else [key for key in keys[1:] if key in selected]
        return selected, current, result
    if keycode in (27, ord("q"), ord("Q")):
        raise KeyboardInterrupt
    return selected, current, None


def _curses_selection(stdscr, manifest: dict) -> list[str]:
    """Run the built-in checklist with an exclusive All pseudo-item."""
    import curses

    try:
        curses.curs_set(0)
    except curses.error:
        pass
    keys = ["all"] + list(manifest["modules"])
    selected, current = {"all"}, 0
    status = "Space toggles. Selecting a module clears All."
    while True:
        _draw_selection_screen(stdscr, manifest, keys, selected, current, status, curses)
        selected, current, result = _selection_key(
            stdscr.getch(), keys, selected, current, curses
        )
        if result is not None:
            return result


def checklist_selection(manifest: dict, force_text: bool = False) -> list[str] | None:
    """Use the built-in terminal UI; fall back when curses is unavailable."""
    streams = (sys.stdin, sys.stdout, sys.stderr)
    if force_text or not all(stream.isatty() for stream in streams):
        return None
    try:
        import curses
        return curses.wrapper(_curses_selection, manifest)
    except KeyboardInterrupt:
        raise
    except Exception as exc:
        print(
            f'Warning: interactive installer menu is unavailable ({exc}); '
            'falling back to the built-in text menu.',
            file=sys.stderr,
            flush=True,
        )
        return None


def text_selection(manifest: dict) -> list[str]:
    """Select modules using a built-in numbered terminal menu."""
    keys = list(manifest['modules'])
    print(f"PVE Toolkit {manifest['suite_version']}")
    print('Installer UI: built-in text menu.')
    print('  0) all              All modules')
    for idx, key in enumerate(keys, 1):
        data = manifest['modules'][key]
        label = data['title']
        print(f"  {idx}) {key:<16} {label}")
    value = input('Select modules by name/number [all]: ').strip() or 'all'
    if value.lower() == 'all' or value == '0':
        return keys
    converted = []
    for raw in value.split(','):
        item = raw.strip()
        if item.isdigit() and 1 <= int(item) <= len(keys):
            item = keys[int(item) - 1]
        converted.append(item)
    return expand_selection(','.join(converted), manifest)


def interactive_selection(manifest: dict, force_text: bool = False) -> list[str]:
    """Select modules with a TUI when possible, otherwise use plain text."""
    selected = checklist_selection(manifest, force_text=force_text)
    return selected if selected is not None else text_selection(manifest)


def installed_status_is_usable(status: str) -> bool:
    """Return True for configured packages, including pending dpkg triggers."""
    return status in {
        'install ok installed',
        'install ok triggers-pending',
        'install ok triggers-awaited',
        'hold ok installed', 'hold ok triggers-pending', 'hold ok triggers-awaited',
    }


def validate_platform(parser: argparse.ArgumentParser, manifest: dict) -> None:
    """Require the Proxmox version declared by this release flavor."""
    platform = manifest.get("platform") or {
        "flavor": "pve9", "pve_min": "9.3", "pve_max_exclusive": "10.0"
    }
    flavor = str(platform.get("flavor") or "unknown")
    lower = str(platform.get("pve_min") or "")
    upper = str(platform.get("pve_max_exclusive") or "")
    result = subprocess.run(
        ["dpkg-query", "-W", "-f=${Status}\t${Version}", "pve-manager"],
        text=True, capture_output=True, check=False, timeout=10,
    )
    status, sep, version = result.stdout.strip().partition("\t")
    if result.returncode or not installed_status_is_usable(status) or not sep:
        parser.error(f"An installed Proxmox VE host matching {flavor} is required")
    checks = []
    if lower:
        checks.append(("ge", lower))
    if upper:
        checks.append(("lt", upper))
    for operator, wanted in checks:
        result = subprocess.run(
            ["dpkg", "--compare-versions", version, operator, wanted],
            check=False, timeout=10,
        )
        if result.returncode:
            expected = f">={lower or '-inf'}, <{upper or '+inf'}"
            parser.error(
                f"Unsupported pve-manager version: {version}; "
                f"{flavor} build expects {expected}"
            )


def installed_package_version(package: str) -> str | None:
    """Return the installed Debian package version or None."""
    try:
        result = subprocess.run(
            ['dpkg-query', '-W', '-f=${Status}\t${Version}', package],
            text=True,
            capture_output=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    status, sep, version = result.stdout.strip().partition('\t')
    if result.returncode or not installed_status_is_usable(status) or not sep:
        return None
    return version.strip() or None








def build_parser(manifest: dict) -> argparse.ArgumentParser:
    """Create the command-line parser."""
    parser = argparse.ArgumentParser(prog="./install.sh", description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--profile', choices=manifest['profiles'])
    group.add_argument('--all', action='store_true', help='Install all modules')
    group.add_argument('--modules', help='Comma-separated module IDs, or all')
    parser.add_argument(
        '--yes',
        '-y',
        action='store_true',
        help='Answer yes to installer confirmations and pass -y to APT',
    )
    parser.add_argument('--list', action='store_true')
    parser.add_argument(
        '--dry-run',
        action='store_true',
        help='Verify payload and print the APT command only',
    )
    parser.add_argument(
        '--reinstall',
        action='store_true',
        help='Replace all selected packages, also unchanged ones. Packages with '
             'the same version but other files are always replaced',
    )
    parser.add_argument(
        '--allow-downgrades',
        action='store_true',
        help='Allow going back to an older build of the packages',
    )
    parser.add_argument('--text-menu', action='store_true', help='Force the built-in text menu')
    parser.add_argument('--remove', action='store_true',
                        help='Not supported; use apt-get purge to remove packages')
    parser.add_argument('--execute', action='store_true',
                        help='Not supported; kept so old scripts fail clearly')
    return parser


def selected_modules(args: argparse.Namespace, manifest: dict, parser) -> list[str]:
    """Resolve profile, explicit modules, or interactive selection."""
    try:
        if args.all:
            return list(manifest['modules'])
        if args.profile:
            return list(manifest['profiles'][args.profile])
        if args.modules is not None:
            return expand_selection(args.modules, manifest)
        if not sys.stdin.isatty():
            parser.error('Specify --profile or --modules in non-interactive mode')
        return interactive_selection(manifest, force_text=args.text_menu)
    except ValueError as exc:
        parser.error(str(exc))


def _list_modules(manifest: dict) -> None:
    """Print module and profile names for non-interactive discovery."""
    print("Modules: all, " + ", ".join(manifest["modules"]))
    for name, modules in manifest["profiles"].items():
        print(f"{name}: Core + " + ", ".join(modules))


def _apt_command(args, paths: list[str], plan: dict[str, str]) -> list[str]:
    """Build the APT install command for the planned changes.

    The option --reinstall applies to every package of the command. So when
    only a rebuilt package needs it, unchanged packages are left out.
    """
    command = ["apt-get", "-o", f"DPkg::Lock::Timeout={APT_LOCK_TIMEOUT}", "install"]
    if args.yes:
        command.append("-y")
    if args.reinstall or "rebuild" in plan.values():
        command.append("--reinstall")
        paths = [path for path in paths if plan[_package_name(path)] != "none"]
    if args.allow_downgrades:
        command.append("--allow-downgrades")
    return command + paths


def _package_name(path: str) -> str:
    """Return the package name from the file name of a DEB."""
    return Path(path).name.split('_', 1)[0]


# Folder that holds the installed files; tests use another one.
SYSTEM_ROOT = Path('/')
# dpkg keeps the scripts and the file list of installed packages here.
DPKG_INFO = Path('/var/lib/dpkg/info')
# Control files that dpkg stores unchanged under PACKAGE.NAME.
CONTROL_FILES = ('preinst', 'postinst', 'prerm', 'postrm', 'triggers', 'conffiles')


def _deb_files(option: str, deb: str) -> dict[str, bytes | None]:
    """Read one part of a DEB: path without "./" -> content, None for folders."""
    result = subprocess.run(['dpkg-deb', option, deb], capture_output=True,
                            check=True, timeout=60)
    with tarfile.open(fileobj=io.BytesIO(result.stdout)) as archive:
        return {member.name.removeprefix('.').removeprefix('/'):
                archive.extractfile(member).read() if member.isfile() else None
                for member in archive}


def _same_content(path: Path, content: bytes) -> bool:
    """Return True if the installed file has exactly this content."""
    try:
        return path.read_bytes() == content
    except OSError:
        return False


def _is_rebuilt(package: str, deb: str) -> bool:
    """Tell whether a DEB differs from the installed package of this version.

    Compares all files, the file list and the package scripts. Settings
    files (conffiles) are left out, because the administrator may edit them.
    """
    files = _deb_files('--fsys-tarfile', deb)
    control = _deb_files('--ctrl-tarfile', deb)
    settings = (control.get('conffiles') or b'').decode().split()
    for name in CONTROL_FILES:
        installed = DPKG_INFO / f'{package}.{name}'
        content = control.get(name)
        if installed.exists() if content is None else not _same_content(installed, content):
            return True
    listed = (DPKG_INFO / f'{package}.list').read_text().splitlines()
    if {line.strip('/.') for line in listed} != {name.strip('/.') for name in files}:
        return True
    return any(content is not None and '/' + name not in settings
               and not _same_content(SYSTEM_ROOT / name, content)
               for name, content in files.items())


def _planned_change(package: str, version: str, deb: str, args) -> tuple[str, str]:
    """Compare one DEB with the node: return the kind of change and a text."""
    installed = installed_package_version(package)
    if installed is None:
        return 'install', f'install {version}'
    if installed == version:
        if _is_rebuilt(package, deb):
            return 'rebuild', f'replace {version}, same version with other files'
        if args.reinstall:
            return 'reinstall', f'install {version} again, as requested'
        return 'none', f'no change, {version} is installed'
    kind = 'upgrade' if _version_can_repair(version, installed) else 'downgrade'
    return kind, f'{kind} {installed} -> {version}'


def _plan_changes(paths: list[str], args, recovery: bool = False) -> dict[str, str]:
    """Print what changes and return the kind of change of each package.

    APT compares version numbers only and would skip a rebuilt package of
    the same version. Going back to an older version needs a clear request.
    """
    plan = {}
    if recovery:
        print("An interrupted run is repaired first: dpkg unpacks and "
              "configures all selected packages again.")
    print("Planned changes:")
    for path in paths:
        package, version, _arch = Path(path).name.split('_')
        plan[package], text = _planned_change(package, version, path, args)
        print(f"  {package}: {text}", flush=True)
    if 'downgrade' in plan.values() and not args.allow_downgrades:
        raise RuntimeError('this installer has older packages than the node; '
                           'add --allow-downgrades to go back to them')
    return plan


def _dry_run(root: Path, manifest: dict, selected: list[str], args) -> int:
    """Print the changes and the exact APT command without changing the host."""
    print("Verifying installer payload...", flush=True)
    paths = package_paths(root, manifest, selected)
    _host_storage_preflight()
    recovery = check_dpkg_state(manifest, selected)
    print("Selected modules: " + ", ".join(selected))
    command = _apt_command(args, paths, _plan_changes(paths, args, recovery))
    print("Host prerequisite prompts are skipped in --dry-run mode.")
    if recovery:
        for step in _recovery_commands(paths):
            print(shlex.join(step))
    print(shlex.join(command))
    return 0


@contextmanager
def _installer_lock():
    """Allow only one installer run at a time on this node.

    This does not stop other APT or dpkg commands; dpkg's own lock covers
    those while a package command runs.
    """
    INSTALLER_LOCK.parent.mkdir(parents=True, exist_ok=True)
    with INSTALLER_LOCK.open('a+') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('another PVE Toolkit installer is running') from None
        yield


def _file_sha256(path: Path) -> str:
    """Return the SHA-256 of a file."""
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _fsync(path: Path) -> None:
    """Write a file or folder to disk, so it survives a power loss."""
    handle = os.open(path, os.O_RDONLY)
    try:
        os.fsync(handle)
    finally:
        os.close(handle)


def _admit_state_dir() -> None:
    """Create the state folder, or accept an existing one only if it is safe.

    An existing folder must be a real folder (not a link) owned by root
    with no access for others. Anything else stops the installer; it is
    not repaired, because someone else may have prepared it. The parent is
    synced every time: an earlier run may have created the folder and
    stopped before its entry was on disk.
    """
    try:
        STATE_DIR.mkdir(mode=0o700)
    except FileExistsError:
        info = STATE_DIR.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o077):
            raise RuntimeError(f'installer state folder {STATE_DIR} is not a private folder '
                               'owned by root; check it by hand') from None
    _fsync(STATE_DIR.parent)


def _staged_dir(nonce: str) -> Path:
    """Return the folder that holds the DEB copies of one installer run."""
    return STATE_DIR / ('staged-' + nonce)


def _stage_packages(packages: dict[str, str], nonce: str) -> list[str]:
    """Copy the verified DEBs to a new folder only root can read.

    Each copy must match the SHA-256 checked against SHA256SUMS, so a file
    swapped after that check is refused. Copies of earlier runs stay until
    the new receipt is on disk.
    """
    _admit_state_dir()
    folder = _staged_dir(nonce)
    folder.mkdir(mode=0o700)
    staged = []
    for raw, digest in packages.items():
        target = folder / Path(raw).name
        shutil.copyfile(raw, target)
        target.chmod(0o600)
        if _file_sha256(target) != digest:
            raise RuntimeError('package changed after its checksum was verified: ' + target.name)
        _fsync(target)
        staged.append(str(target))
    _fsync(folder)
    _fsync(STATE_DIR)
    return staged


def _receipt_rows(packages: dict[str, str]) -> list[dict]:
    """Describe each DEB by package, version, architecture and SHA-256."""
    rows = []
    for raw, digest in packages.items():
        package, version, arch = Path(raw).name.removesuffix('.deb').split('_')
        rows.append({'package': package, 'version': version, 'architecture': arch,
                     'sha256': digest})
    return rows


def _write_receipt(packages: dict[str, str], nonce: str,
                   inventory: dict[str, tuple[str, str]]) -> None:
    """Record this run on disk before the first package change (root only).

    The new receipt replaces the old one in one step and only after it is
    on disk, so a power loss leaves either the old or the new receipt.
    """
    rows = _receipt_rows(packages)
    names = {row['package'] for row in rows}
    data = {'schema': RECEIPT_SCHEMA, 'nonce': nonce,
            'created_at': time.time(), 'packages': rows,
            'pre_state': {name: list(row) for name, row in inventory.items()
                          if name.split(':', 1)[0] in names}}
    temporary = RECEIPT.with_suffix('.tmp')
    temporary.unlink(missing_ok=True)  # removes a left-over file or link itself
    handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(handle, 'w') as stream:
        stream.write(json.dumps(data, indent=2) + '\n')
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, RECEIPT)
    _fsync(STATE_DIR)


def _remove_other_staged(keep: str | None) -> None:
    """Delete DEB copies of earlier runs; keep the folder of run ``keep``."""
    for folder in STATE_DIR.glob('staged-*'):
        if folder.name != 'staged-' + str(keep):
            shutil.rmtree(folder, ignore_errors=True)


RECEIPT_SCHEMA = 'pve-toolkit/installer-receipt/1'
RECEIPT_KEYS = {'schema', 'nonce', 'created_at', 'packages', 'pre_state'}
PACKAGE_KEYS = {'package', 'version', 'architecture', 'sha256'}


def _check_receipt_file() -> None:
    """Require a regular file that only root can read and change."""
    info = RECEIPT.lstat()
    if (not RECEIPT.is_file() or RECEIPT.is_symlink() or info.st_uid != os.geteuid()
            or info.st_nlink != 1 or info.st_mode & 0o777 != 0o600
            or info.st_size > 64 * 1024):
        raise RuntimeError(f'installer receipt {RECEIPT} is not a private regular file')


def _text(value, pattern: str) -> bool:
    """Return True for a real string that fully matches the pattern."""
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def _valid_package_row(row) -> bool:
    """Check one package row of a receipt."""
    return (isinstance(row, dict) and set(row) == PACKAGE_KEYS
            and _text(row['package'], r'pve-toolkit-[a-z0-9-]+')
            and _text(row['version'], r'[0-9][A-Za-z0-9.+~:-]*')
            and row['architecture'] == 'all'
            and _text(row['sha256'], r'[0-9a-f]{64}'))


def _valid_pre_state(state) -> bool:
    """Check the dpkg state recorded before the run: name -> [status, version]."""
    return isinstance(state, dict) and len(state) <= 32 and all(
        _text(name, r'pve-toolkit-[a-z0-9-]+(:[a-z0-9]+)?')
        and isinstance(row, list) and len(row) == 2
        and all(isinstance(item, str) for item in row) and _valid_status_row(*row)
        for name, row in state.items())


def _receipt_is_valid(data) -> bool:
    """Return True only for a receipt in the exact format this installer writes."""
    if not isinstance(data, dict) or set(data) != RECEIPT_KEYS:
        return False
    created = data['created_at']
    packages = data['packages']
    if (data['schema'] != RECEIPT_SCHEMA or not _text(data['nonce'], r'[0-9a-f]{32}')
            or type(created) not in (int, float) or not 0 <= created <= 1e11
            or not _valid_pre_state(data['pre_state'])
            or not isinstance(packages, list) or not 0 < len(packages) <= 16
            or not all(_valid_package_row(row) for row in packages)):
        return False
    names = [row['package'] for row in packages]
    return len(names) == len(set(names))


def _unique_keys(pairs: list) -> dict:
    """Build a JSON object, refusing a key that appears twice."""
    keys = [key for key, _value in pairs]
    if len(keys) != len(set(keys)):
        raise ValueError('duplicate key in JSON object')
    return dict(pairs)


def _load_receipt() -> dict | None:
    """Return the receipt of an earlier run, or None if there is none.

    A receipt that is not exactly in the expected format, or that others
    could have changed, stops the installer instead of being trusted.
    """
    if not RECEIPT.exists() and not RECEIPT.is_symlink():
        return None
    _check_receipt_file()
    try:
        data = json.loads(RECEIPT.read_text(), object_pairs_hook=_unique_keys)
    except (OSError, ValueError, RecursionError) as exc:
        raise RuntimeError(f'cannot read installer receipt {RECEIPT}: {exc}') from None
    if not _receipt_is_valid(data):
        raise RuntimeError(f'installer receipt {RECEIPT} is malformed; check it by hand')
    return data


def _require_receipt(receipt: dict | None, manifest: dict, packages: dict[str, str]) -> None:
    """Resume only an interrupted run that this installer recorded.

    Every unfinished Suite package must be listed in the receipt with the
    installed version, and the receipt must name the same verified DEB
    (SHA-256) that this run carries. Otherwise the operator has to look at
    dpkg; a missing or unreadable receipt always stops the installer.
    """
    if receipt is None:
        raise RuntimeError('dpkg has an unfinished Suite package, but no installer receipt '
                           f'exists ({RECEIPT}); check dpkg --audit and repair it by hand')
    recorded = {row['package']: row for row in receipt['packages']}
    current = {row['package']: row for row in _receipt_rows(packages)}
    names = _candidate_package_versions(manifest)
    for label, status, version in package_matrix(manifest):
        if status in {'not installed', *USABLE_DPKG_STATES}:
            continue
        package = names[label][0]
        row = recorded.get(package)
        if (row is None or row.get('version') != version or package not in current
                or row.get('sha256') != current[package]['sha256']):
            raise RuntimeError(f'installer receipt does not match unfinished {package} {version}; '
                               'check dpkg --audit and repair it by hand')


def _clear_receipt() -> None:
    """Remove the receipt and all staged copies after APT has finished."""
    RECEIPT.unlink(missing_ok=True)
    _fsync(STATE_DIR)
    _remove_other_staged(None)


def _apt_install(manifest: dict, selected: list[str], paths: list[str], args,
                 plan: dict[str, str]) -> None:
    """Install the staged DEBs with APT; print the package states on failure."""
    command = _apt_command(args, paths, plan)
    print(f"Installing: {', '.join(selected) or 'Core only'} (Core is always included)", flush=True)
    print(f"APT will wait up to {APT_LOCK_TIMEOUT}s for package-manager locks; "
          "keep this terminal open.", flush=True)
    try:
        subprocess.run(command, check=True)
    except subprocess.CalledProcessError:
        print_package_matrix(manifest)
        raise


def _run_transaction(root: Path, manifest: dict, selected: list[str], args) -> None:
    """Check, stage, record and install; resume only a recorded interrupted run.

    Every package command uses the root-only staged copies, after their
    bytes and control fields were checked again.
    """
    packages = verified_packages(root, manifest, selected)
    verify_deb_metadata(list(packages))
    _host_storage_preflight()
    recovery = check_dpkg_state(manifest, selected)
    plan = _plan_changes(list(packages), args, recovery)
    _admit_state_dir()
    if recovery:
        _require_receipt(_load_receipt(), manifest, packages)
        print('Resuming the interrupted Suite package transaction recorded in '
              f'{RECEIPT}', flush=True)
    nonce = uuid.uuid4().hex
    staged = _stage_packages(packages, nonce)
    verify_deb_metadata(staged)
    _write_receipt(packages, nonce, _dpkg_inventory())
    _remove_other_staged(nonce)
    if recovery:
        _recover_interrupted_suite(staged)
    _apt_install(manifest, selected, staged, args, plan)
    _clear_receipt()


def _install_selected(root: Path, manifest: dict, selected: list[str], args, parser) -> int:
    """Validate prerequisites, install packages, and refresh Proxmox integration."""
    if os.geteuid() != 0:
        parser.error("Installation requires root; use --dry-run to inspect the command")
    print("Checking Proxmox VE version...", flush=True)
    validate_platform(parser, manifest)
    print("Checking module prerequisites...", flush=True)
    with _installer_lock():
        _run_transaction(root, manifest, selected, args)
    return 0 if _post_install_checks() else 2


def _doctor_json(doctor: Path) -> dict:
    """Return one machine-readable doctor result without changing its verdict."""
    result = subprocess.run(
        [str(doctor), "local", "--json", "--always-zero"],
        check=True, text=True, capture_output=True, timeout=240,
    )
    payload = json.loads(result.stdout)
    if not isinstance(payload, dict):
        raise ValueError("Suite doctor returned a non-object response")
    return payload


def _print_health_failures(report: dict) -> None:
    """Print actionable post-install failure reasons."""
    failures = report.get("failures") or []
    if failures:
        for row in failures:
            print(f"  ERROR {row.get('id', 'unknown')}: {row.get('message', 'failed')}", file=sys.stderr)
        return
    print("  ERROR Suite doctor returned an unhealthy result without details", file=sys.stderr)


def _post_install_checks() -> bool:
    """Refresh integration and retry transient post-trigger health checks."""
    refresh = Path("/usr/sbin/pve-toolkit-pve-refresh")
    if refresh.is_file():
        print("Refreshing Proxmox integration...", flush=True)
        subprocess.run([str(refresh)], check=True, timeout=330)
    doctor = Path("/usr/sbin/pve-toolkit-doctor")
    if not doctor.is_file():
        print("Installation complete. Hard-refresh the Proxmox browser UI.")
        return True
    delays = (0, 4, 10, 20)
    report: dict = {}
    for attempt, delay in enumerate(delays, start=1):
        if delay:
            time.sleep(delay)
        print(f"Checking Suite health (attempt {attempt}/{len(delays)})...", flush=True)
        report = _doctor_json(doctor)
        if report.get("ok"):
            print("Suite health check: OK", flush=True)
            print("Installation complete. Hard-refresh the Proxmox browser UI.")
            return True
    print("Packages installed successfully, but the post-install health check is ERROR.", file=sys.stderr)
    _print_health_failures(report)
    print("Run: pve-toolkit-doctor local --json | python3 -m json.tool", file=sys.stderr)
    return False


def installer_root() -> Path:
    """Return the directory that contains the installer manifest."""
    script_dir = Path(__file__).resolve().parent
    if (script_dir / "manifest.json").is_file():
        return script_dir
    parent = script_dir.parent
    if (parent / "manifest.json").is_file():
        return parent
    return script_dir


def main(argv=None) -> int:
    """List the modules, show the APT command (--dry-run) or install.

    Removal is not done here: use ``apt-get purge`` with the package names,
    the package scripts then remove the PVE patches.
    """
    root = installer_root()
    manifest = load_manifest(root)
    parser = build_parser(manifest)
    args = parser.parse_args(argv)
    if args.remove or args.execute:
        parser.error("Removal is not part of this installer; use apt-get purge")
    if args.list:
        _list_modules(manifest)
        return 0
    selected = selected_modules(args, manifest, parser)
    if args.dry_run:
        return _dry_run(root, manifest, selected, args)
    return _install_selected(root, manifest, selected, args, parser)


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print('\nInstallation cancelled by user.', file=sys.stderr)
        raise SystemExit(130) from None
    except EOFError:
        print("\nInstallation cancelled: input was closed.", file=sys.stderr)
        raise SystemExit(130) from None
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f'Installation failed: {exc}', file=sys.stderr)
        raise SystemExit(1) from None
