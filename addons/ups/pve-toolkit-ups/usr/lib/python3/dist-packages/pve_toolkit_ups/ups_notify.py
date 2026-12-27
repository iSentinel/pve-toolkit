"""Send a Proxmox VE notification when the power state of a UPS changes.

The collector starts this command after every reading. It compares the
saved history with what was reported before and sends a message for each
difference: running on battery, battery low, battery needs replacement,
no readings, and the end of each of these. While nothing changes it
sends nothing. A change between two readings is not seen, and a message
is repeated if the node stops before the program notes that it was sent.

Proxmox VE delivers the messages. Targets and filters are set in the web
interface under Datacenter, Notifications. Filters can use the fields
type ("pve-toolkit-ups"), hostname, ups and event.

Exit codes: 0 done, 1 failed, 2 wrong options. A message that could not
be handed to Proxmox VE is tried again after the next reading.
"""

import argparse
import json
import os
import socket
import sqlite3
import stat
import subprocess
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from loguru import logger

from . import ups_api, ups_database, ups_outages, ups_reader, ups_timeline
from . import ups_observation as ups

# This program puts one message into the notification queue of PVE.
SENDER = "/usr/lib/pve-toolkit-ups/send-notification"
# Queueing is local work. Up to four messages fit into the service limit.
SEND_TIMEOUT = 7
# Subfolder of the history folder with what was already reported.
STATE_FOLDER = "alerts"
MAX_STATE_BYTES = 4096


class Alert(NamedTuple):
    """The texts for one condition and how serious its start is."""

    severity: str
    started: str
    ended: str


# Messages are sent in this order.
ALERTS = {
    "no_data": Alert("warning", "no current readings",
                     "readings are available again"),
    "on_battery": Alert("warning", "running on battery",
                        "back on mains power"),
    "low_battery": Alert("error", "battery is low",
                         "battery is no longer low"),
    "replace_battery": Alert("warning", "battery needs replacement",
                             "battery replacement no longer requested"),
}
# Why there are no current readings, most important first. The keys are
# findings from the history report.
REASONS = (
    ("device_changed", "A different UPS answers to this name. "
                       "Nothing is recorded until it is enrolled again."),
    ("owner_unconfirmed", "The last check of the UPS was interrupted. See: "
                          "journalctl -u pve-toolkit-ups-collect@{}"),
    ("driver_disconnected", "The NUT driver is not connected to the UPS."),
    ("driver_stale", "The NUT driver has no fresh data from the UPS."),
    ("driver_starting", "The NUT driver is still starting."),
    ("unavailable", "The local NUT server does not answer for this UPS."),
)
OTHER_REASON = ("The newest saved reading is too old or its time is in the "
                "future. Check the system clock and the collector.")


def newest_reading(report: dict) -> dict | None:
    """Return the newest row with a usable, recent reading, or None.

    One or two missed readings are normal, so an earlier reading counts
    until it is FRESH_SECONDS old. An interrupted check is such a missed
    reading, because the next one checks the UPS again.
    """
    if (report["current_reading_withheld"] and "owner_unconfirmed"
            not in report["diagnostics"]["findings"]):
        return None
    now = datetime.fromisoformat(report["reported_at"])
    for row in reversed(report["samples"]):
        if row["snapshot"] is not None:
            return row if ups_timeline.is_fresh(row["time"], now) else None
    return None


def conditions(before: dict[str, bool], row: dict | None) -> dict[str, bool]:
    """Tell which conditions hold now.

    Without a reading nothing new is known, so the others stay as they
    were.
    """
    if row is None:
        return {**before, "no_data": True}
    reading = row["snapshot"]
    return {"no_data": False,
            "on_battery": ups_outages.on_battery(before["on_battery"],
                                                 reading),
            "low_battery": reading["low_battery"],
            "replace_battery": "RB" in reading["flags"]}


def missing_reason(name: str, report: dict) -> str:
    """Explain in one sentence why there are no current readings."""
    for finding, text in REASONS:
        if finding in report["diagnostics"]["findings"]:
            return text.format(name)
    return OTHER_REASON


def shown(value: float | None, unit: str) -> str:
    """Write a measurement for people. Missing values stay empty."""
    return "" if value is None else f"{value:.0f} {unit}"


def shown_time(seconds: float | None) -> str:
    """Write a time for people. A short time left must not become 0 min."""
    if seconds is None:
        return ""
    minutes, rest = divmod(int(seconds), 60)
    if not minutes:
        return f"{rest} s"
    return f"{minutes} min {rest} s" if rest else f"{minutes} min"


def message(name: str, event: str, active: bool, report: dict) -> dict:
    """Build one message for the sender. All template values are text."""
    if event == "test":
        severity, text = "info", "test message"
    else:
        alert = ALERTS[event]
        severity = alert.severity if active else "notice"
        text = alert.started if active else alert.ended
    # Every value the templates know is present; empty ones are hidden.
    data = dict.fromkeys(("reason", "time", "charge", "runtime", "load"), "")
    data |= {"ups": name, "message": text}
    row = newest_reading(report)
    if row:
        reading = row["snapshot"]
        stamp = datetime.fromisoformat(row["time"]).astimezone()
        data |= {"time": stamp.strftime("%Y-%m-%d %H:%M:%S %Z"),
                 "charge": shown(reading["charge_percent"], "%"),
                 "runtime": shown_time(reading["runtime_seconds"]),
                 "load": shown(reading["load_percent"], "%")}
    else:
        data["reason"] = missing_reason(name, report)
    # The event name says which condition; its end has its own name.
    label = event if active else f"{event}_ended"
    return {"severity": severity, "data": data,
            "fields": {"ups": name, "event": label.replace("_", "-")}}


def send(content: dict) -> None:
    """Hand one message to Proxmox VE or raise an error."""
    done = subprocess.run([SENDER], input=json.dumps(content),
                          capture_output=True, text=True,
                          timeout=SEND_TIMEOUT)
    if done.returncode:
        # This text comes from PVE and may name targets, not secrets.
        logger.warning("Proxmox VE: {}", done.stderr.strip()[:500])
        raise ValueError("Proxmox VE did not accept the notification")


def load_state(path: Path) -> dict[str, bool]:
    """Read what was reported before. A new UPS starts with nothing.

    A damaged file counts as nothing reported, because repeating a
    message is better than missing one.
    """
    nothing = dict.fromkeys(ALERTS, False)
    try:
        ups_api.private(path, stat.S_IFREG, 0o600)
        with path.open("rb") as stream:
            state = json.loads(stream.read(MAX_STATE_BYTES))
    except FileNotFoundError:
        return nothing
    except ValueError:
        state = None
    if (not isinstance(state, dict) or state.keys() != nothing.keys()
            or any(type(value) is not bool for value in state.values())):
        logger.warning("Saved notification state is damaged; starting anew")
        return nothing
    return state


def save_state(path: Path, state: dict[str, bool]) -> None:
    """Replace the saved state in one step, so it is never half written."""
    draft = path.with_suffix(".new")
    draft.unlink(missing_ok=True)
    fd = os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as stream:
        json.dump(state, stream)
    os.replace(draft, path)


def history_file(name: str) -> Path:
    """Return the history of one enrolled UPS or refuse the name."""
    if not ups.NAME.fullmatch(name):
        raise ValueError("invalid local UPS name")
    path = ups_api.inventory(ups_api.DIRECTORY).get(name)
    if path is None:
        raise ValueError("UPS is not enrolled")
    return path


def read_report(name: str) -> dict:
    """Read the saved history of one enrolled UPS."""
    node = socket.gethostname().split(".", 1)[0]
    return ups_reader.read_window(history_file(name), node, name)


def report_changes(name: str, dry_run: bool) -> list[str]:
    """Send a message for each change and return the names of the events."""
    report = read_report(name)
    if "owner_check_running" in report["diagnostics"]["findings"]:
        # A new reading is being taken. This command runs again after it.
        return []
    path = ups_api.DIRECTORY / STATE_FOLDER / f"{name}.json"
    state = load_state(path)
    now = conditions(state, newest_reading(report))
    sent = []
    for event in ALERTS:
        if now[event] == state[event]:
            continue
        content = message(name, event, now[event], report)
        if not dry_run:
            send(content)
            # Saved after each message, so a later failure does not
            # repeat the messages that were already accepted.
            state[event] = now[event]
            save_state(path, state)
        sent.append(content["fields"]["event"])
    return sent


def notify(name: str, dry_run: bool) -> list[str]:
    """Report the changes of one UPS, never in two runs at once.

    Two runs would both see the same change and send it twice. So the
    second one fails at once; the next reading starts a new run.
    """
    history_file(name)
    if dry_run:
        return report_changes(name, True)
    folder = ups_api.DIRECTORY / STATE_FOLDER
    folder.mkdir(mode=0o700, exist_ok=True)
    ups_api.private(folder, stat.S_IFDIR, 0o700)
    with ups_database.locked(folder / f"{name}.lock", create=True):
        return report_changes(name, False)


def failure(error: Exception) -> str:
    """Give the operator a short reason."""
    if isinstance(error, BlockingIOError):
        return "another run for this UPS is active"
    if type(error) is ValueError:
        return str(error)
    return f"internal error ({type(error).__name__})"


def main() -> int:
    """Print one JSON line with the events that were sent."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                     formatter_class=argparse.
                                     RawDescriptionHelpFormatter)
    parser.add_argument("--ups", required=True, help="Enrolled NUT name")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--test", action="store_true",
                      help="Send one test message to check the delivery")
    mode.add_argument("--dry-run", action="store_true",
                      help="Show what would be sent without sending it")
    args = parser.parse_args()
    try:
        if args.test:
            send(message(args.ups, "test", True, read_report(args.ups)))
            sent = ["test"]
        else:
            sent = notify(args.ups, args.dry_run)
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error,
            subprocess.TimeoutExpired) as exc:
        reason = failure(exc)
        logger.error("UPS notification failed ({})", reason)
        print(json.dumps({"result": "FAIL", "error": reason}))
        return 1
    key = "would_send" if args.dry_run else "sent"
    print(json.dumps({"result": "PASS", "ups": args.ups, key: sent}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
