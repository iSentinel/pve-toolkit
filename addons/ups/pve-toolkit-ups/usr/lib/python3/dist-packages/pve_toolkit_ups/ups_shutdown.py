"""Check whether NUT can shut this node down safely in a power cut.

The program only reads and changes nothing. It answers these questions:

- Does upsmon, the NUT service that shuts the node down, run and watch
  the UPS, and is it signed in as the right one of primary and secondary?
- Is the battery time that is left when the UPS reports a low battery
  longer than the slowest shutdown of this node and its running guests?
- Does the high availability (HA) of Proxmox VE get in the way?

The result is one JSON line. "result" is "ready", "attention" (something
should be looked at or is not known) or "not_ready". "checks" lists every
answer with a code; the README explains the codes.

The time for the guests is the worst case: every guest needs all the time
it may take. It is an estimate from settings, not a measurement.

Exit codes: 0 the check ran, 1 it failed, 2 wrong options.
"""

import argparse
import heapq
import json
import re
import shutil
import socket
import subprocess
import time
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from itertools import groupby

from loguru import logger

from . import ups_api, ups_upsmon

# This program reads the guests and the HA settings through PVE modules.
FACTS = "/usr/lib/pve-toolkit-ups/shutdown-facts"
# With empty file caches it took 5 seconds on a test node.
FACTS_TIMEOUT = 10
# Longest time for the questions to the UPSes, which are asked at the same
# time. The PVE route stops the whole program after 4 seconds.
NUT_SECONDS = 2
# The usual ways to switch a system off at once. Any other command may be
# fine as well, but this check cannot tell.
USUAL_COMMAND = re.compile(
    r"(?:(?:/usr)?/s?bin/)?"
    r"(?:shutdown(?: -[hP])* (?:\+0|now)|poweroff|systemctl poweroff)")
# Where a service such as upsmon looks for a program without a folder.
SERVICE_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin"
# HA gives each of its guests this time and ignores the guest's own value.
HA_GUEST_SECONDS = 60
# PVE waits this long before it ends a guest that did not stop in time.
KILL_SECONDS = 10
# Allowance for everything after the guests: services, storage, disks.
SYSTEM_SECONDS = 60
# systemd cuts the power off when a shutdown takes longer than this.
LIMIT_SECONDS = 30 * 60
# Every possible answer and what it means for the result.
CHECKS = {
    "upsmon_running": "ok",
    "upsmon_missing": "fail",
    "upsmon_stopped": "fail",
    "upsmon_not_at_boot": "warning",
    "upsmon_unknown": "unknown",
    "settings_changed": "warning",
    "no_shutdown_command": "fail",
    "command_missing": "fail",
    "command_unverified": "warning",
    "command_usual": "ok",
    "never_shuts_down": "fail",
    "supplies_too_few": "fail",
    "supplies_spare": "ok",
    "supplies_all_needed": "ok",
    "no_monitor": "fail",
    "ups_not_watched": "warning",
    "ups_no_answer": "fail",
    "not_signed_in": "fail",
    "sign_in_unclear": "warning",
    "role_primary": "ok",
    "role_secondary": "ok",
    "should_be_primary": "warning",
    "should_be_secondary": "warning",
    "battery_enough": "ok",
    "battery_estimate": "warning",
    "battery_short": "fail",
    "battery_unknown": "unknown",
    "guests_unknown": "unknown",
    "guests_locked": "warning",
    "duration_ok": "ok",
    "duration_long": "fail",
    "ha_none": "ok",
    "ha_stops": "ok",
    "ha_restarts": "warning",
    "ha_migrates": "fail",
    "ha_frozen": "fail",
}


def check(code: str, **details: str | int) -> dict:
    """Build one line of the report."""
    return {"code": code, "state": CHECKS[code], **details}


def guest_facts() -> dict | None:
    """Ask PVE for the running guests of this node and the HA settings."""
    try:
        done = subprocess.run([FACTS], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True,
                              timeout=FACTS_TIMEOUT)
        if done.returncode:
            # This text comes from PVE and holds no secrets.
            logger.warning("Proxmox VE: {}", done.stderr.strip()[:500])
            return None
        return json.loads(done.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        logger.warning("Guests cannot be read ({})", type(exc).__name__)
        return None


def queue_seconds(times: Iterable[int], workers: int) -> int:
    """Return when the last job ends if only some may run at once.

    Like in PVE the next job starts as soon as an earlier one has ended.
    """
    ends = [0] * workers
    for seconds in times:
        heapq.heapreplace(ends, ends[0] + seconds)
    return max(ends)


def guest_seconds(facts: dict) -> int:
    """Return the longest time PVE needs to stop all running guests.

    PVE first stops the guests without HA: those without a start order,
    then from the highest order to the lowest. Within one order it goes
    from the highest VM ID to the lowest. HA stops its guests after that.
    """
    def order(guest: dict) -> float:
        """Put guests without a start order first."""
        return float("inf") if guest["order"] is None else guest["order"]

    own = sorted((guest for guest in facts["guests"] if not guest["ha"]),
                 key=lambda guest: (order(guest), guest["vmid"]),
                 reverse=True)
    total = sum(queue_seconds((guest["down"] + KILL_SECONDS
                               for guest in group), facts["workers"])
                for _, group in groupby(own, key=order))
    managed = len(facts["guests"]) - len(own)
    return total + queue_seconds(
        [HA_GUEST_SECONDS + KILL_SECONDS] * managed, facts["ha_workers"])


def guest_checks(facts: dict) -> list[dict]:
    """Check the length of the shutdown, locked guests and HA."""
    seconds = guest_seconds(facts) + SYSTEM_SECONDS
    code = "duration_ok" if seconds <= LIMIT_SECONDS else "duration_long"
    checks = [check(code, seconds=seconds, guests=len(facts["guests"]))]
    locked = sum(guest["locked"] for guest in facts["guests"])
    if locked:
        checks.append(check("guests_locked", guests=locked))
    managed = sum(guest["ha"] for guest in facts["guests"])
    if managed:
        return checks + [check(ha_code(facts), guests=managed)]
    return checks + [check("ha_none")]


def ha_code(facts: dict) -> str:
    """Tell what HA does with its guests when this node shuts down."""
    if facts["disarm"] == "freeze":
        # Neither HA nor the node itself stops these guests.
        return "ha_frozen"
    if facts["policy"] == "migrate":
        return "ha_migrates"
    if facts["policy"] != "freeze" and facts["nodes"] > 1:
        return "ha_restarts"
    return "ha_stops"


def command_check(command: str) -> dict:
    """Check the shutdown command without running it."""
    if not command:
        return check("no_shutdown_command")
    program = command.split()[0]
    usual = USUAL_COMMAND.fullmatch(command)
    # Other text without a folder may be a command of the shell itself.
    if ((usual or program.startswith("/"))
            and not shutil.which(program, path=SERVICE_PATH)):
        return check("command_missing")
    return check("command_usual" if usual else "command_unverified")


def service_codes() -> list[str]:
    """Tell whether upsmon runs, starts with the node and is up to date."""
    try:
        running, at_boot, current = ups_upsmon.service()
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        logger.warning("State of upsmon unknown ({})", type(exc).__name__)
        return ["upsmon_unknown"]
    if not running:
        return ["upsmon_stopped"]
    code = "upsmon_running" if at_boot else "upsmon_not_at_boot"
    return [code] if current else [code, "settings_changed"]


def supplies_check(sources: list[dict], minimum: int) -> dict:
    """Tell whether the node runs on if one of its several UPSes fails."""
    spare = ups_upsmon.spare_supplies(sources, minimum)
    count = len(sources)
    if spare:
        return check("supplies_spare", supplies=count, spare=spare)
    return check("supplies_all_needed", supplies=count)


def service_checks(node: str, settings: ups_upsmon.Settings) -> list[dict]:
    """Check that upsmon runs and is able to shut this node down."""
    sources = ups_upsmon.power_sources(node, settings.monitors)
    checks = [check(code) for code in service_codes()]
    checks.append(command_check(settings.command))
    if settings.minimum_supplies == 0:
        checks.append(check("never_shuts_down"))
    if not settings.monitors:
        checks.append(check("no_monitor"))
    elif settings.minimum_supplies > settings.total_power():
        # upsmon ends with an error when it reads such settings.
        checks.append(check("supplies_too_few"))
    elif settings.minimum_supplies and len(sources) > 1:
        checks.append(supplies_check(sources, settings.minimum_supplies))
    return checks


def role_check(monitor: ups_upsmon.Monitor, signed_in: list[str]) -> dict:
    """Check the sign-in and the configured role of this node for one UPS.

    The server names the addresses of the programs that are signed in, but
    not their users or roles. So the role is the one from the settings.

    The node with the NUT server of the UPS must be the primary. It waits
    for the others and switches the UPS off at the end.
    """
    name = monitor.name
    if not any(map(ups_upsmon.is_local, signed_in)):
        # A remote server may see this node under another address if there
        # is an address translation. Then it could be one of the others.
        unclear = signed_in and not monitor.local
        return check("sign_in_unclear" if unclear else "not_signed_in",
                     ups=name)
    if monitor.local and monitor.primary:
        return check("role_primary", ups=name, others=len(signed_in) - 1)
    if monitor.local:
        return check("should_be_primary", ups=name)
    if monitor.primary:
        return check("should_be_secondary", ups=name)
    return check("role_secondary", ups=name)


def battery_check(name: str, values: dict[str, float], needed: int) -> dict:
    """Compare the time left at a low battery with the time needed.

    upsmon waits until the UPS reports a low battery. So what counts is
    the time that is left then, and not the time left now. If the UPS
    does not name it, it is estimated from the charge. With several UPSes
    any of them can be the last one that gets low and still powers the node,
    so each one has to last for the whole shutdown.
    """
    now = values.get("battery.runtime")
    left = values.get("battery.runtime.low")
    charge = values.get("battery.charge")
    charge_low = values.get("battery.charge.low")
    code = "battery_enough"
    if not left and now is not None and charge and charge_low:
        left, code = now * charge_low / charge, "battery_estimate"
    known = [value for value in (now, left or None) if value is not None]
    if known and min(known) < needed:
        code = "battery_short"
    elif not left:
        return check("battery_unknown", ups=name, needed_seconds=needed)
    return check(code, ups=name, needed_seconds=needed,
                 available_seconds=int(min(known)))


def ups_checks(monitor: ups_upsmon.Monitor, needed: int | None,
               end: float) -> list[dict]:
    """Check one UPS that powers this node."""
    try:
        signed_in = ups_upsmon.clients(monitor.system, end)
        values = ups_upsmon.values(monitor.system, end)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        logger.warning("UPS {} does not answer ({})", monitor.name,
                       type(exc).__name__)
        return [check("ups_no_answer", ups=monitor.name)]
    checks = [role_check(monitor, signed_in)]
    if needed is not None:
        checks.append(battery_check(monitor.name, values, needed))
    return checks


def upsmon_checks(node: str, enrolled: Iterable[str],
                  facts: dict | None) -> list[dict]:
    """Check upsmon, each UPS it watches and the enrolled ones it does not."""
    try:
        settings = ups_upsmon.settings()
    except FileNotFoundError:
        return [check("upsmon_missing")]
    except (OSError, ValueError) as exc:
        logger.warning("Settings of upsmon unreadable ({})",
                       type(exc).__name__)
        return [check("upsmon_unknown")]
    checks = service_checks(node, settings)
    needed = None
    if facts:
        needed = (settings.notice_seconds + guest_seconds(facts)
                  + SYSTEM_SECONDS)
    end = time.monotonic() + NUT_SECONDS
    # Ask at the same time, so a silent server does not use up the time
    # for the others.
    with ThreadPoolExecutor(ups_upsmon.MAX_MONITORS) as pool:
        for found in pool.map(lambda monitor: ups_checks(monitor, needed, end),
                              settings.monitors):
            checks += found
    # The readings come from the usual port of the own NUT server. A UPS of
    # the same name on another port is a different one.
    watched = {monitor.name for monitor in settings.monitors
               if ups_upsmon.is_own(monitor.system, monitor.name)}
    return checks + [check("ups_not_watched", ups=name)
                     for name in sorted(set(enrolled) - watched)]


def report(node: str, enrolled: Iterable[str], facts: dict | None) -> dict:
    """Run all checks and sum them up in one word."""
    checks = upsmon_checks(node, enrolled, facts)
    checks += guest_checks(facts) if facts else [check("guests_unknown")]
    states = {row["state"] for row in checks}
    result = "not_ready" if "fail" in states else "attention"
    if states == {"ok"}:
        result = "ready"
    return {"schema": "ups-shutdown-v1", "node": node,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "result": result, "checks": checks}


def main() -> int:
    """Print the report as one JSON line."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                     formatter_class=argparse.
                                     RawDescriptionHelpFormatter)
    parser.add_argument("--node", help="Name of this node, as a safeguard",
                        default=socket.gethostname().split(".", 1)[0])
    parser.add_argument("--dry-run", action="store_true",
                        help="Show what would be read without reading it")
    parser.add_argument("--facts", metavar="JSON",
                        help="Guests and HA settings from the PVE route")
    args = parser.parse_args()
    if args.dry_run:
        print(json.dumps({"reads": [str(ups_upsmon.CONFIG), FACTS,
                                    ups_upsmon.SERVICE, ups_upsmon.BOOT,
                                    "/usr/bin/upsc"], "dry_run": True}))
        return 0
    try:
        ups_api.require_local(args.node)
        enrolled = ups_api.inventory(ups_api.DIRECTORY)
        facts = (guest_facts() if args.facts is None
                 else json.loads(args.facts))
        print(json.dumps(report(args.node, enrolled, facts)))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        logger.error("Shutdown check failed ({})", type(exc).__name__)
        print(json.dumps({"result": "FAIL"}))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
