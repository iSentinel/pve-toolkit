"""Read how the NUT service upsmon is set up on this node.

upsmon is the program that shuts a node down when the battery of its UPS
is low. This module only reads: its settings file, the state of its
systemd units and the answers of the NUT servers named in the settings.
User names and passwords in the settings are skipped and never returned.
"""

import json
import re
import shlex
import socket
import subprocess
from collections.abc import Iterator
from ipaddress import ip_address
from pathlib import Path
from typing import NamedTuple

from loguru import logger

from . import ups_observation as ups

CONFIG = Path("/etc/nut/upsmon.conf")
# Proxmox VE keeps the names and addresses of all nodes in this file.
MEMBERS = Path("/etc/pve/.members")
SYSTEMCTL_TIMEOUT = 1
MAX_MONITORS = 16
# A NUT server uses this port if the settings name no other one.
NUT_PORT = 3493
# upsmon runs in the first unit. The second one starts it with the node.
SERVICE = "nut-monitor.service"
BOOT = "nut.target"
# NAME, NAME@HOST or NAME@HOST:PORT. An IPv6 address is in brackets.
SYSTEM = re.compile(rf"({ups.NAME.pattern})(?:@(\[[0-9A-Fa-f:.]+\]|"
                    r"[A-Za-z0-9][A-Za-z0-9.-]{0,252})(?::([0-9]{1,5}))?)?")
NUMBER = re.compile(r"[0-9]{1,10}(?:\.[0-9]{1,9})?")
# Older versions of NUT say "master" instead of "primary".
PRIMARY = ("primary", "master")
# Values that upsmon uses when the file does not name them.
DEFAULTS = {"MINSUPPLIES": 1, "POLLFREQALERT": 5, "HOSTSYNC": 15,
            "FINALDELAY": 5}
# The messages of upsmon that tell a power cut, a battery test or that the
# UPS does not answer, and their usual texts. upsmon writes the UPS as
# named in MONITOR for %s.
MESSAGES = {"ONBATT": "UPS %s on battery",
            "ONLINE": "UPS %s on line power",
            "CAL": "UPS %s: calibration in progress",
            "COMMBAD": "Communications with UPS %s lost",
            "NOCOMM": "UPS %s is unavailable"}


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
    # Time between two questions of upsmon while a UPS runs on battery.
    alert_seconds: int = DEFAULTS["POLLFREQALERT"]

    def total_power(self) -> int:
        """Return the sum of the power values of all UPSes."""
        return sum(monitor.power for monitor in self.monitors)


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
        # The standard loopback addresses are local even if the caller
        # cannot create a UDP socket. Keep probing other literal addresses.
        packed = socket.inet_pton(family, host)
        if socket.inet_ntop(family, packed) in ("127.0.0.1", "::1"):
            return True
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


def statements(text: str) -> Iterator[list[str]]:
    """Return the words of every line that can be read and is not empty."""
    for number, line in enumerate(text.splitlines(), 1):
        try:
            found = words(line)
        except ValueError:
            # The line itself may hold a password, so it is not shown.
            logger.warning("Line {} of {} cannot be read", number, CONFIG)
            continue
        if found:
            yield found


def parse(text: str) -> Settings:
    """Read the settings. Like in upsmon the last value of a name counts."""
    numbers, monitors, command = dict(DEFAULTS), {}, ""
    for name, *args in statements(text):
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
                    command.strip(), notice, numbers["POLLFREQALERT"])


def config_text() -> str:
    """Read the settings file within a size limit."""
    with CONFIG.open("rb") as stream:
        data = stream.read(ups.LIMIT + 1)
    if len(data) > ups.LIMIT:
        raise ValueError("upsmon settings are too large")
    return data.decode("utf-8", "replace")


def settings() -> Settings:
    """Return the settings that matter for a shutdown."""
    return parse(config_text())


def plain(host: str) -> str:
    """Write a host name or an address in one form, so it can be compared."""
    host = host.strip("[]").casefold()
    try:
        return str(ip_address(host))
    except ValueError:
        return host


def cluster_nodes() -> dict[str, str]:
    """Return the names of all nodes, by name and by cluster address."""
    try:
        rows = json.loads(MEMBERS.read_text()).get("nodelist", {})
        nodes = {plain(name): name for name in rows}
        # A node that was never online has no address yet.
        nodes.update({plain(row["ip"]): name for name, row in rows.items()
                      if row.get("ip")})
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        logger.warning("Cluster nodes unreadable ({})", type(exc).__name__)
        return {}
    return nodes


def power_sources(node: str, monitors: list[Monitor]
                  ) -> list[dict[str, str | int | None]]:
    """Name the UPSes that power this node and where they are connected."""
    nodes = cluster_nodes() if monitors else {}
    sources = []
    for entry in monitors:
        _, host, port = SYSTEM.fullmatch(entry.system).groups()
        host = None if entry.local else plain(host)
        port = int(port or NUT_PORT)
        place = node if entry.local else nodes.get(host)
        source = {"ups": entry.name, "node": place,
                  "host": None if place else host,
                  "port": None if port == NUT_PORT else port}
        # Two names of the same server lead to the same UPS. upsmon counts
        # the power values of both.
        same = next((row for row in sources
                     if source.items() <= row.items()), None)
        if same:
            same["power"] += entry.power
        else:
            sources.append({**source, "power": entry.power})
    return sources


def spare_supplies(sources: list[dict], minimum: int) -> int:
    """Return how many UPSes may fail before the node shuts down.

    sources comes from power_sources, so a UPS with two names is one.
    upsmon starts the shutdown when the power values of the others add up
    to less than minimum. It counts for any of the UPSes, so the ones with
    the highest values are taken away first.
    """
    powers = sorted((source["power"] for source in sources), reverse=True)
    left, spare = sum(powers), 0
    for power in powers:
        left -= power
        if left < minimum:
            break
        spare += 1
    return spare


def is_own(system: str, name: str) -> bool:
    """Tell whether a MONITOR entry means this UPS on this node's server."""
    found = SYSTEM.fullmatch(system)
    return bool(found and found[1] == name
                and int(found[3] or NUT_PORT) == NUT_PORT
                and is_local(found[2]))


def messages(name: str) -> dict[str, str]:
    """Return what upsmon writes to the journal about one local UPS.

    The keys are the full texts, the values the kinds from MESSAGES. The
    result is empty if upsmon does not watch this UPS or if its messages
    about power cuts are changed so that they cannot be recognized.
    """
    formats, systems, silent = dict(MESSAGES), [], set()
    for statement, *args in statements(config_text()):
        if statement == "MONITOR" and args and is_own(args[0], name):
            systems.append(args[0])
        kind = args[0].upper() if len(args) >= 2 else None
        if kind not in MESSAGES:
            continue
        if statement == "NOTIFYMSG":
            formats[kind] = args[1]
        elif statement == "NOTIFYFLAG":
            logged = "SYSLOG" in args[1].split("+")
            (silent.discard if logged else silent.add)(kind)
    known = {kind: text for kind, text in formats.items()
             if "%s" in text and kind not in silent}
    if not {"ONBATT", "ONLINE"} <= known.keys():
        return {}
    return {text.replace("%s", system): kind for system in systems
            for kind, text in known.items()}


def service() -> tuple[bool, bool, bool]:
    """Return whether upsmon runs, starts with the node and is up to date.

    upsmon has to be restarted for a new SHUTDOWNCMD. After a reload it
    keeps the older one, so only the time of the last start counts.
    """
    done = subprocess.run(
        ["/usr/bin/systemctl", "show", "--timestamp=unix",
         "--property=ActiveState,UnitFileState,ActiveEnterTimestamp",
         SERVICE, BOOT], stdin=subprocess.DEVNULL, capture_output=True,
        text=True, timeout=SYSTEMCTL_TIMEOUT)
    units = [dict(line.split("=", 1) for line in block.splitlines())
             for block in done.stdout.strip().split("\n\n")]
    if done.returncode or len(units) != 2:
        raise ValueError("systemd did not report the state of upsmon")
    # The time is given in whole seconds, as in "@1766570000".
    started = int(units[0].get("ActiveEnterTimestamp", "").lstrip("@") or 0)
    return (units[0].get("ActiveState") == "active",
            units[1].get("UnitFileState") == "enabled",
            int(CONFIG.stat().st_mtime) <= started)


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
