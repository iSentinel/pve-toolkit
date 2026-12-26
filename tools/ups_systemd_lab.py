"""Test the UPS timer in a diskless Debian 13 guest with a synthetic client."""

import argparse
import compileall
import json
import os
import py_compile
import re
import shutil
import subprocess
import tempfile
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from loguru import logger

from .ups_runtime import ups_database, ups_history

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "addons/ups/pve-toolkit-ups"
GUEST = ROOT / "tools/ups_guest"
UNITS = Path("usr/lib/systemd/system")
LIB = Path("usr/lib/python3/dist-packages")
DEVICE = "lab"
TIMER = f"pve-toolkit-ups-collect@{DEVICE}.timer"
MARKER = "UPS_LAB_RESULT "


def copy_file(root: Path, source: Path, name: Path | None = None) -> None:
    """Copy one runtime file under the temporary guest root."""
    target = root / (name or source.relative_to("/"))
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    target.chmod(0o755 if os.access(source, os.X_OK) else 0o644)


def binaries(root: Path) -> None:
    """Resolve shared libraries for trusted local Debian executables."""
    programs = [Path("/usr/lib/systemd/systemd"),
                Path("/usr/lib/systemd/systemd-executor"),
                Path("/usr/bin/python3"),
                Path("/usr/lib/x86_64-linux-gnu/libbpf.so.1"),
                Path("/usr/lib/x86_64-linux-gnu/libkmod.so.2")]
    extensions = sorted(Path("/usr/lib/python3.13/lib-dynload").glob("*.so"))
    output = subprocess.check_output(
        ["/usr/bin/ldd", *programs, *extensions], timeout=30, text=True,
        env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"},
    )
    if "not found" in output:
        raise RuntimeError("unresolved Debian library")
    libraries = re.findall(r"(/[^\s]+) \(0x[0-9a-f]+\)", output)
    for file in [*programs, *map(Path, sorted(set(libraries)))]:
        copy_file(root, file)


def runtime(root: Path) -> None:
    """Include only system libraries, public OS metadata and guest fixtures."""
    binaries(root)
    copy_file(root, Path("/usr/lib/os-release"))
    for package in (Path("usr/lib/python3.13"), LIB / "loguru"):
        ignore = shutil.ignore_patterns(
            "__pycache__", "sitecustomize.py", "test", "tests", "*.pyc",
        )
        shutil.copytree(Path("/") / package, root / package, ignore=ignore)
    for target in ("basic", "sysinit", "timers", "sockets", "paths", "slices",
                   "local-fs", "swap", "shutdown"):
        copy_file(root, Path("/") / UNITS / (target + ".target"))
    for folder in ("etc", "dev", "sys", "proc", "run", "tmp", "var/tmp",
                   "root", "home", "usr/bin", "usr/sbin"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    (root / "etc/passwd").write_text("root:x:0:0:root:/root:/bin/false\n")
    (root / "etc/group").write_text("root:x:0:\ntty:x:5:\n")
    (root / "etc/machine-id").touch()
    (root / "run-ups-lab").touch()


def fixture(root: Path) -> None:
    """Copy the unmodified UPS entry point, libraries and unit templates."""
    library = PACKAGE / LIB / "pve_toolkit_ups"
    sources = [PACKAGE / "usr/bin/pve-toolkit-ups",
               *(PACKAGE / UNITS).glob("*"), *library.glob("*.py")]
    for source in sources:
        copy_file(root, source, source.relative_to(PACKAGE))
    copy_file(root, GUEST / "client.py", Path("usr/bin/upsc"))
    (root / "usr/bin/upsc").chmod(0o755)
    copy_file(root, GUEST / "observe.py", Path("observe.py"))
    folder = root / "var/lib/pve-toolkit-ups"
    folder.mkdir(parents=True, mode=0o700)
    with closing(ups_database.connect(folder / f"{DEVICE}.db", True)) as db:
        seed = datetime(2000, 1, 1, tzinfo=timezone.utc)
        ups_history.append(db, f"nut:{DEVICE}", seed, None)
    (root / UNITS / "ups-lab.service").write_text(
        "[Unit]\nDescription=Observe the isolated UPS timer\n"
        f"Requires={TIMER}\nAfter={TIMER}\n"
        "[Service]\nType=exec\nExecStart=/usr/bin/python3 -IB /observe.py\n"
        "StandardOutput=tty\nStandardError=tty\nTTYPath=/dev/ttyS0\n"
    )


def build_ramfs(root: Path, archive: Path) -> None:
    """Create guest-only root ownership without host privileges."""
    root.mkdir()
    runtime(root)
    fixture(root)
    # Avoid spending the real service deadline compiling Python under TCG.
    compileall.compile_dir(
        root / "usr/lib", quiet=2, stripdir=str(root), prependdir="/",
        invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH,
    )
    names = [str(p.relative_to(root)) for p in sorted(root.rglob("*"))]
    with archive.open("xb") as output:
        subprocess.run(
            ["/usr/bin/cpio", "--quiet", "-o", "-H", "newc", "-R", "0:0"],
            cwd=root, input="\n".join(names) + "\n", text=True,
            timeout=30, stdout=output, check=True,
        )


def command(kernel: Path, archive: Path) -> list[str]:
    """Allow no disks, shared directories, host devices or network adapters."""
    return [
        "/usr/bin/qemu-system-x86_64", "-nodefaults", "-no-user-config",
        "-machine", "pc,accel=tcg", "-cpu", "max", "-smp", "2",
        "-m", "768M",
        "-display", "none", "-serial", "stdio", "-monitor", "none",
        "-nic", "none", "-no-reboot", "-kernel", str(kernel),
        "-initrd", str(archive), "-append",
        "console=ttyS0 quiet panic=-1 rdinit=/usr/lib/systemd/systemd "
        "systemd.unit=ups-lab.service systemd.show_status=no "
        "systemd.log_target=console random.trust_cpu=on",
    ]


def watch(process: subprocess.Popen, console: Path) -> dict:
    """Bound guest execution and extract only the fixture's JSON record."""
    deadline = time.monotonic() + 155
    while time.monotonic() < deadline:
        if console.stat().st_size > 512 * 1024:
            raise RuntimeError("guest console overflow")
        lines = console.read_text(errors="replace").splitlines()
        for line in lines:
            if line.startswith(MARKER) and line.endswith("}"):
                return json.loads(line.removeprefix(MARKER))
        if process.poll() is not None:
            raise RuntimeError("guest stopped before completing the test")
        time.sleep(1)
    raise TimeoutError("guest deadline exceeded")


def run(kernel: Path, console: Path) -> dict:
    """Use an unprivileged emulator and remove the temporary boot image."""
    if os.geteuid() == 0:
        raise PermissionError("ordinary user required")
    with tempfile.TemporaryDirectory() as name:
        archive = Path(name) / "lab.cpio"
        build_ramfs(Path(name) / "guest", archive)
        with console.open("xb") as output, subprocess.Popen(
            command(kernel, archive), stdin=subprocess.DEVNULL,
            stdout=output, stderr=subprocess.STDOUT,
        ) as process:
            try:
                return watch(process, console)
            finally:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)


def verify(data: dict) -> None:
    """Require actual sandbox restrictions and recovery after a failed job."""
    checks = data["checks"]
    if len(checks) != 2 or data["samples"] != 3:
        raise ValueError("expected two timer invocations")
    if any(type(c["seconds"]) not in (int, float) for c in checks):
        raise ValueError("expected monotonic timestamps")
    interval = checks[1]["seconds"] - checks[0]["seconds"]
    if not 59 <= interval <= 80 or data["serial_visible_outside"] is not True:
        raise ValueError("unexpected interval or missing console")
    for check in checks:
        for key in ("no_new_privileges", "no_capabilities", "system_read_only",
                    "private_devices", "private_mask"):
            if check[key] is not True:
                raise ValueError("missing service restriction")
    if (data["error"] != "driver_disconnected" or data["restored"] is not True
            or data["reading"]["mode"] != "online"
            or data["reading"]["load_percent"] != 35
            or data["reading"]["input_volts"] != 230):
        raise ValueError("incorrect recovery sequence")


def main() -> int:
    """Run with an explicitly selected local kernel and a new console file."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--kernel", type=Path, required=True,
                        help="Trusted local Debian amd64 Linux kernel")
    parser.add_argument("--console", type=Path, required=True,
                        help="New private file for the guest console")
    parser.add_argument("--dry-run", action="store_true",
                        help="Show the plan without building or booting")
    args = parser.parse_args()
    if args.dry_run:
        print(json.dumps({"timer": TIMER, "network": False, "disk": False}))
        return 0
    try:
        data = run(args.kernel.resolve(strict=True), args.console)
        verify(data)
        print(json.dumps({"result": "PASS", "hardware": False, **data}))
        return 0
    except (OSError, ValueError, RuntimeError, KeyError, TypeError,
            subprocess.SubprocessError) as exc:
        logger.error("Guest check failed ({})", type(exc).__name__)
        print(json.dumps({"result": "FAIL", "hardware": False}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
