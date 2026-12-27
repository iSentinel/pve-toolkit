"""Read what upsmon wrote to the journal about power cuts of one UPS.

upsmon, the NUT service for the shutdown, asks the UPS every few seconds
and writes a message when it goes on battery and when mains power is back.
So its messages also tell power cuts that begin and end between two
readings of the collector. This module only reads the journal and the
settings of upsmon. It changes nothing in NUT.
"""

import json
import subprocess
import time
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

from loguru import logger

from . import ups_history, ups_upsmon

JOURNALCTL = "/usr/bin/journalctl"
# All questions to the journal for one reading may take this long.
TIMEOUT = 3
# Most messages of upsmon that are read at once, the newest ones. During
# a fault upsmon writes one every few seconds.
MAX_LINES = 5000


class Event(NamedTuple):
    """One message of upsmon with the two clocks of the journal."""

    stamp: str
    kind: str
    boot: str
    monotonic: float
    # The run of upsmon. It gets a new one with every start.
    run: str | None = None
    # The message may come this many seconds after what it tells.
    late: float = 0


class Messages(NamedTuple):
    """What the journal could tell about a time span."""

    events: list[Event]
    # The journal keeps nothing from before this time. Older messages are
    # gone, so nobody can tell whether there were any.
    kept: str
    # Up to this time there were more messages than fit into one answer.
    # They can be read with a smaller time span. Empty if all did fit.
    cut: str = ""


class Unread(Exception):
    """The journal or the settings of upsmon could not be read now."""


def stamp(row: dict) -> str:
    """Return the time of one line. The journal counts in microseconds."""
    return ups_history.utc_text(
        datetime.fromtimestamp(0, timezone.utc) + timedelta(
            microseconds=int(row["__REALTIME_TIMESTAMP"])))


def event(line: str, kinds: dict[str, str], late: float) -> Event | None:
    """Read one line of the journal, or return None for other messages."""
    row = json.loads(line)
    text = row.get("MESSAGE")
    # A message that is not plain text comes as a list of numbers.
    kind = kinds.get(text) if isinstance(text, str) else None
    if kind is None:
        return None
    # The journal writes the boot without "-".
    return Event(stamp(row), kind, row["_BOOT_ID"],
                 int(row["__MONOTONIC_TIMESTAMP"]) / 1e6,
                 row.get("_SYSTEMD_INVOCATION_ID"), late)


def command(since: str, until: str) -> list[str]:
    """Return the options of journalctl for a time span, in whole seconds."""
    first, last = (int(datetime.fromisoformat(moment).timestamp())
                   for moment in (since, until))
    return ["--output-fields=MESSAGE,_BOOT_ID,_SYSTEMD_INVOCATION_ID",
            f"--lines={MAX_LINES}",
            f"--since=@{first}", f"--until=@{last + 1}",
            f"_SYSTEMD_UNIT={ups_upsmon.SERVICE}"]


# The options for the oldest line of the whole journal.
OLDEST = ["--output-fields=_BOOT_ID", "--lines=+1"]


def lines(options: list[str], stop: float) -> list[str]:
    """Return lines of the journal, oldest first.

    stop is the moment of the steady clock when the answer must be there.
    """
    done = subprocess.run(
        [JOURNALCTL, "--quiet", "--no-pager", "--output=json", *options],
        timeout=max(0.1, stop - time.monotonic()), text=True, check=True,
        stdin=subprocess.DEVNULL, capture_output=True)
    return done.stdout.splitlines()


def watched_messages(name: str) -> dict[str, str]:
    """Return the messages about the UPS, or nothing without settings.

    Only missing settings mean that upsmon is not used here. A missing
    journalctl is a failure like any other.
    """
    try:
        return ups_upsmon.messages(name)
    except FileNotFoundError:
        return {}


def read(name: str, since: str, until: str, stop: float) -> Messages | None:
    """Return the messages about one UPS in a time span.

    It is None if upsmon does not watch the UPS. Unread means that asking
    again later may help. Then only the readings tell about power cuts.
    """
    try:
        kinds = watched_messages(name)
        if not kinds:
            return None
        found = lines(command(since, until), stop)
        # Asked last, so nothing was removed before the messages were read.
        kept = stamp(json.loads(lines(OLDEST, stop)[0]))
        late = ups_upsmon.settings().alert_seconds
        events = [event(line, kinds, late) for line in found]
        cut = stamp(json.loads(found[0])) if len(found) >= MAX_LINES else ""
    except (OSError, ValueError, LookupError, TypeError,
            subprocess.SubprocessError) as exc:
        logger.warning("Messages of upsmon about {} not read ({})", name,
                       type(exc).__name__)
        raise Unread from exc
    return Messages(sorted(filter(None, events), key=lambda row: row.stamp),
                    kept, cut)


def watched(name: str) -> bool:
    """Tell whether the messages of upsmon about this UPS can be used."""
    try:
        return bool(watched_messages(name))
    except (OSError, ValueError) as exc:
        logger.warning("Settings of upsmon unreadable ({})",
                       type(exc).__name__)
        return False
