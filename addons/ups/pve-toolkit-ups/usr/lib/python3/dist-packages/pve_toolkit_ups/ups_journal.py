"""Read what upsmon wrote to the journal about power cuts of one UPS.

upsmon, the NUT service for the shutdown, asks the UPS every few seconds
and writes a message when it goes on battery and when mains power is back.
So its messages also tell power cuts that begin and end between two
readings of the collector. This module only reads the journal and the
settings of upsmon. It changes nothing in NUT.
"""

import json
import subprocess
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

from loguru import logger

from . import ups_history, ups_upsmon

JOURNALCTL = "/usr/bin/journalctl"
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


def event(line: str, kinds: dict[str, str], late: float) -> Event | None:
    """Read one line of the journal, or return None for other messages."""
    row = json.loads(line)
    text = row.get("MESSAGE")
    # A message that is not plain text comes as a list of numbers.
    kind = kinds.get(text) if isinstance(text, str) else None
    if kind is None:
        return None
    # The journal counts in microseconds and writes the boot without "-".
    wall = datetime.fromtimestamp(0, timezone.utc) + timedelta(
        microseconds=int(row["__REALTIME_TIMESTAMP"]))
    return Event(ups_history.utc_text(wall), kind, row["_BOOT_ID"],
                 int(row["__MONOTONIC_TIMESTAMP"]) / 1e6,
                 row.get("_SYSTEMD_INVOCATION_ID"), late)


def command(since: str, until: str) -> list[str]:
    """Return the journalctl call for a time span, in whole seconds."""
    first, last = (int(datetime.fromisoformat(stamp).timestamp())
                   for stamp in (since, until))
    return [JOURNALCTL, "--quiet", "--no-pager", "--output=json",
            "--output-fields=MESSAGE,_BOOT_ID,_SYSTEMD_INVOCATION_ID",
            f"--lines={MAX_LINES}",
            f"--since=@{first}", f"--until=@{last + 1}",
            f"_SYSTEMD_UNIT={ups_upsmon.SERVICE}"]


def read(name: str, since: str, until: str) -> list[Event]:
    """Return the messages about one UPS in a time span, oldest first.

    The list is empty if upsmon does not watch the UPS or if the journal
    cannot be read. Then only the readings tell about power cuts.
    """
    try:
        kinds = ups_upsmon.messages(name)
        if not kinds:
            return []
        done = subprocess.run(command(since, until), timeout=TIMEOUT,
                              stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, check=True)
        late = ups_upsmon.settings().alert_seconds
        found = [event(line, kinds, late)
                 for line in done.stdout.splitlines()]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, KeyError, TypeError,
            subprocess.SubprocessError) as exc:
        logger.warning("Messages of upsmon about {} not read ({})", name,
                       type(exc).__name__)
        return []
    return sorted(filter(None, found), key=lambda row: row.stamp)


def watched(name: str) -> bool:
    """Tell whether the messages of upsmon about this UPS can be used."""
    try:
        return bool(ups_upsmon.messages(name))
    except (OSError, ValueError) as exc:
        if not isinstance(exc, FileNotFoundError):
            logger.warning("Settings of upsmon unreadable ({})",
                           type(exc).__name__)
        return False
