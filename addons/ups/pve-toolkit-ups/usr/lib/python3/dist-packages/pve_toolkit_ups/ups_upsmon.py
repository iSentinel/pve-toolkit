"""Read how the NUT service upsmon is set up on this node.

upsmon is the program that shuts a node down when the battery of its UPS
is low. This module only reads: its settings file, the state of its
systemd units and the answers of the NUT servers named in the settings.
User names and passwords in the settings are skipped and never returned.
"""

import re
import shlex
import socket
import subprocess
from pathlib import Path
from typing import NamedTuple

from loguru import logger

from . import ups_observation as ups

CONFIG = Path("/etc/nut/upsmon.conf")
SYSTEMCTL_TIMEOUT = 1
MAX_MONITORS = 16
# upsmon runs in the first unit. The second one starts it with the node.
SERVICE = "nut-monitor.service"
BOOT = "nut.target"
# NAME, NAME@HOST or NAME@HOST:PORT. An IPv6 address is in brackets.
SYSTEM = re.compile(rf"({ups.NAME.pattern})(?:@(\[[0-9A-Fa-f:.]+\]|"
                    r"[A-Za-z0-9][A-Za-z0-9.-]{0,252})(?::[0-9]{1,5})?)?")
NUMBER = re.compile(r"[0-9]{1,10}(?:\.[0-9]{1,9})?")
# Older versions of NUT say "master" instead of "primary".
PRIMARY = ("primary", "master")
# Values that upsmon uses when the file does not name them.
DEFAULTS = {"MINSUPPLIES": 1, "POLLFREQALERT": 5, "HOSTSYNC": 15,
            "FINALDELAY": 5}


class Monitor(NamedTuple):
    """One UPS that powers this node according to the settings."""

    system: str
    name: str
    local: bool
    primary: bool
    # How much of the needed supply (MINSUPPLIES) this UPS provides.
    power: int


class Settings(NamedTuple):
    """The settings of upsmon that matter for a shutdown."""

    monitors: list[Monitor]
    minimum_supplies: int
    command: str
    # Longest time from a low battery to the start of the shutdown.
    notice_seconds: int


def is_local(host: str | None) -> bool:
    """Tell whether a host name or address from the settings is this node."""
    if host is None:
        return True
    host = host.strip("[]").casefold()
    own = socket.gethostname().casefold()
    if host in ("localhost", own, own.split(".", 1)[0]):
        return True
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    try:
        socket.inet_pton(family, host)
        # Only an address of this node can be bound. Nothing is sent.
        with socket.socket(family, socket.SOCK_DGRAM) as probe:
            probe.bind((host, 0))
        return True
    except OSError:
        return False


def words(line: str) -> list[str]:
    """Split one line of a NUT settings file like NUT does."""
    lexer = shlex.shlex(line, posix=True)
    lexer.whitespace_split = True
    lexer.quotes = '"'
    return list(lexer)


def monitor(args: list[str]) -> Monitor | None:
    """Read SYSTEM POWER USER PASSWORD ROLE, or return None if unusable.

    A power value of 0 means that the UPS is only watched and does not
    power this node, so it does not matter for the shutdown.
    """
    found = SYSTEM.fullmatch(args[0]) if len(args) >= 5 else None
    if not found or not args[1].isdecimal():
        logger.warning("A MONITOR line in {} cannot be used", CONFIG)
        return None
    if int(args[1]) == 0:
        return None
    return Monitor(args[0], found[1], is_local(found[2]),
                   args[4].casefold() in PRIMARY, int(args[1]))


def parse(text: str) -> Settings:
    """Read the settings. Like in upsmon the last value of a name counts."""
    numbers, monitors, command = dict(DEFAULTS), {}, ""
    for number, line in enumerate(text.splitlines(), 1):
        try:
            name, *args = words(line) or [""]
        except ValueError:
            # The line itself may hold a password, so it is not shown.
            logger.warning("Line {} of {} cannot be read", number, CONFIG)
            continue
        if name == "MONITOR":
            entry = monitor(args)
            if entry:
                # upsmon ignores a second line for the same UPS.
                monitors.setdefault(entry.system, entry)
        elif name == "SHUTDOWNCMD" and args:
            command = args[0]
        elif name in numbers and args and args[0].isdecimal():
            numbers[name] = int(args[0])
    if len(monitors) > MAX_MONITORS:
        raise ValueError("too many MONITOR lines")
    notice = sum(value for name, value in numbers.items()
                 if name != "MINSUPPLIES")
    return Settings(list(monitors.values()), numbers["MINSUPPLIES"],
                    command.strip(), notice)


def settings() -> Settings:
    """Read the settings file within a size limit."""
    with CONFIG.open("rb") as stream:
        data = stream.read(ups.LIMIT + 1)
    if len(data) > ups.LIMIT:
        raise ValueError("upsmon settings are too large")
    return parse(data.decode("utf-8", "replace"))


def service() -> tuple[bool, bool, bool]:
    """Return whether upsmon runs, starts with the node and is up to date.

    upsmon reads its settings when it starts and when systemd reloads it.
    If the file is newer than that, it still works with the older settings.
    """
    done = subprocess.run(
        ["/usr/bin/systemctl", "show", "--timestamp=unix",
         "--property=ActiveState,UnitFileState,StateChangeTimestamp",
         SERVICE, BOOT], stdin=subprocess.DEVNULL, capture_output=True,
        text=True, timeout=SYSTEMCTL_TIMEOUT)
    units = [dict(line.split("=", 1) for line in block.splitlines())
             for block in done.stdout.strip().split("\n\n")]
    if done.returncode or len(units) != 2:
        raise ValueError("systemd did not report the state of upsmon")
    # The time is given in whole seconds, as in "@1766570000".
    read_at = int(units[0].get("StateChangeTimestamp", "").lstrip("@") or 0)
    return (units[0].get("ActiveState") == "active",
            units[1].get("UnitFileState") == "enabled",
            int(CONFIG.stat().st_mtime) <= read_at)


def values(system: str, end: float) -> dict[str, float]:
    """Return the numbers a UPS reports about its battery, by NUT name.

    A value that ups.conf overrides is only a changed display unless the
    option ignorelb is set as well: the UPS still decides by its own limit
    when the battery is low. Such a value is left out.
    """
    data = ups.run_client(["/usr/bin/upsc", system], end)
    rows = (line.partition(":") for line in data.decode("utf-8").splitlines())
    given = {key: value.strip() for key, _, value in rows}
    used = given.get("driver.flag.ignorelb") == "enabled"
    return {key: float(value) for key, value in given.items()
            if key.startswith("battery.") and NUMBER.fullmatch(value)
            and (used or f"driver.parameter.override.{key}" not in given)}


def clients(system: str, end: float) -> list[str]:
    """Return the addresses of the upsmon programs signed in for a UPS."""
    data = ups.run_client(["/usr/bin/upsc", "-c", system], end)
    return data.decode("utf-8").split()
