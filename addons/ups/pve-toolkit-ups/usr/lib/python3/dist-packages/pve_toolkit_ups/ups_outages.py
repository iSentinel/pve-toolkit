"""Keep a log of the times a UPS ran on battery.

The history of readings covers about a day. This log keeps one line for
each power cut, so the last year stays visible. The collector updates it
from the saved readings after every run. Nothing is asked from the UPS.
Power cuts between two readings come from the messages of upsmon, the
NUT service for the shutdown, if it watches the UPS on this node.

A UPS also uses its battery when mains voltage is too low or too high,
so not every entry is a complete loss of mains power. A battery test
does not count. A power cut between two readings that upsmon does not
report either is not seen, because NUT does not remember it.
"""

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from typing import NamedTuple

from . import ups_database, ups_history, ups_journal
from .ups_store import Format, Sample, connect, enrollment, saved_samples
from .ups_store import seconds_between

SCHEMA = "ups-outages-v1"
# Subfolder of the history folder with one file for each UPS.
FOLDER = "outages"
# The log is shown for one year. Older lines are removed by number and
# not by age: a clock that is wrong once must not delete the log.
SHOWN_DAYS = 365
KEEP = 10000
# Most lines in one answer. The totals still count all of the year.
WINDOW = 500
# The totals are given for these numbers of days.
PERIODS = (30, SHOWN_DAYS)

# How long the UPS ran on battery is only known within limits:
# "min_seconds" adds up the time between consecutive readings on battery.
# It is sampled: a return of mains power between two is not noticed.
# For a power cut between two readings it is the time between the messages
# of upsmon instead, less the time by which the second one may be late.
# "max_seconds" is the time between the last reading on mains power before
# and the first one after. It is empty while the power cut lasts, and when
# one of these two readings is missing or belongs to another boot.
# "enrolled" tells from which enrollment of the UPS name a line comes.
# "progress" has one row, see Progress.
KIND = Format(0x5550534F, 1, (
    "CREATE TABLE outages (id INTEGER PRIMARY KEY, enrolled TEXT NOT NULL, "
    "started TEXT NOT NULL, ended TEXT, min_seconds REAL NOT NULL, "
    "max_seconds REAL, lowest_charge REAL)",
    "CREATE TABLE progress (since TEXT NOT NULL, enrolled TEXT NOT NULL, "
    "stamp TEXT NOT NULL, battery INTEGER NOT NULL, boot TEXT, "
    "monotonic REAL, mains_boot TEXT, mains_monotonic REAL)",
))

# upsmon and the collector ask the UPS independently. So a message of the
# last second before a reading may describe what came after it, and it is
# compared with the next reading instead.
SETTLE = timedelta(seconds=1)

# The line of the power cut that lasts now, if there is one.
OPEN = "ended IS NULL AND enrolled = ?"


class Progress(NamedTuple):
    """What the log already contains, and what the next sample needs.

    since is when the log begins. stamp, boot and monotonic belong to the
    newest sample, battery tells if it was a reading on battery. The last
    reading on mains power is kept apart, by its boot and steady clock.
    """

    since: str
    enrolled: str
    stamp: str = ""
    battery: bool = False
    boot: str | None = None
    monotonic: float | None = None
    mains_boot: str | None = None
    mains_monotonic: float | None = None


def on_battery(before: bool, reading: dict) -> bool:
    """Tell whether a UPS runs on battery because of its mains supply.

    A battery test (calibration) is not a power cut. Only a UPS that
    reports mains power ends one; any other state leaves it as it was.
    """
    if reading["mode"] == "online":
        return False
    if reading["mode"] == "battery" and not reading["calibrating"]:
        return True
    return before


def battery_seconds(last: Progress, now: Sample) -> float:
    """Return the time on battery between two samples in a row.

    It is 0 unless both are readings on battery. So time with a missing or
    refused reading is not counted.
    """
    return seconds_between(last, now) if last.battery else 0


def mains_seconds(last: Progress, now: Sample) -> float | None:
    """Return the time since the last reading on mains power, if known.

    The steady clock counts on without readings, but not over a reboot.
    """
    if last.mains_boot is None or last.mains_boot != now.boot:
        return None
    return round(now.monotonic - last.mains_monotonic, 6)


def settled(sample: Sample) -> str:
    """Return the time up to which messages belong before a reading."""
    return ups_history.utc_text(
        datetime.fromisoformat(sample.stamp) - SETTLE)


def between(events: list[ups_journal.Event], before: Sample,
            now: Sample) -> list[ups_journal.Event]:
    """Return the messages that belong between two readings.

    The spans of two pairs of readings never overlap, so no message is
    counted twice.
    """
    first, last = settled(before), settled(now)
    return [event for event in events if first <= event.stamp < last]


def steady(before: Sample | ups_journal.Event,
           after: Sample | ups_journal.Event) -> float | None:
    """Return the steady clock time between two moments of one boot."""
    if None in (before.boot, after.boot):
        return None
    if before.boot.replace("-", "") != after.boot.replace("-", ""):
        return None
    return max(0, round(after.monotonic - before.monotonic, 6))


def short_cut(begun: ups_journal.Event, known: ups_journal.Event | None,
              mains: Sample | ups_journal.Event,
              end: ups_journal.Event) -> tuple:
    """Return (start, end, shortest, longest time) of one power cut.

    known is the message since which upsmon has watched without a gap. If
    there is none, or if the end is not from the same run of upsmon, the
    shortest time is 0: mains power may have returned in between.
    """
    # Without the run in the journal a restart cannot be ruled out.
    same = known is not None and known.run and known.run == end.run
    seen = steady(known, end) if same else None
    least = max(0, round((seen or 0) - end.late, 6))
    most = steady(mains, end)
    return (begun.stamp, end.stamp, least,
            None if most is None else max(seen or 0, most))


def short_cuts(events: list[ups_journal.Event], before: Sample,
               now: Sample) -> list[tuple]:
    """Find the power cuts between two readings on mains power.

    A power cut cannot have been longer than the time since mains power
    was last seen before it. If upsmon did not report its end, the second
    reading is the end. A battery test looks like a power cut until upsmon
    reports the test.
    """
    cuts, begun, known = [], None, None
    # What a reading says may be a little older than its time.
    mains = before if before.monotonic is None else before._replace(
        monotonic=before.monotonic - SETTLE.total_seconds())
    reading = ups_journal.Event(now.stamp, "ONLINE", now.boot, now.monotonic,
                                run="reading")
    for event in [*between(events, before, now), reading]:
        if event.kind in ("COMMBAD", "NOCOMM"):
            known = None
        elif event.kind == "ONBATT":
            begun = begun or event
            # After a restart upsmon reports the battery once more.
            if known is None or known.run != event.run:
                known = event
        elif event.kind == "CAL":
            begun = known = None
        else:
            if begun:
                cuts.append(short_cut(begun, known, mains, event))
            begun, known, mains = None, None, event
    return cuts


def on_mains(sample: Sample) -> bool:
    """Tell whether a sample is a reading on mains power."""
    return sample.reading is not None and sample.reading["mode"] == "online"


def mains_pairs(history: list[Sample], stamp: str) -> dict[str, Sample]:
    """Find readings on mains power that follow each other.

    The key is the time of the second one, which is later than stamp, the
    value is the first one. With a reading on battery in between there is
    no pair, because that reading already tells about the power cut.
    """
    mains, pairs = None, {}
    for sample in history:
        if on_mains(sample):
            if mains and sample.stamp > stamp:
                pairs[sample.stamp] = mains
            mains = sample
        elif sample.reading and on_battery(False, sample.reading):
            mains = None
    return pairs


def add(db: sqlite3.Connection, last: Progress, now: Sample) -> Progress:
    """Start, continue or end a power cut with one sample.

    A missing reading, a battery test or an unclear state changes no line,
    but the time around it is not counted as time on battery.
    """
    mode = now.reading["mode"] if now.reading else None
    battery = now.reading is not None and on_battery(False, now.reading)
    if battery:
        if not db.execute(f"SELECT 1 FROM outages WHERE {OPEN}",
                          (last.enrolled,)).fetchone():
            db.execute("INSERT INTO outages (enrolled, started, min_seconds) "
                       "VALUES (?, ?, 0)", (last.enrolled, now.stamp))
        charge = now.reading["charge_percent"]
        db.execute("UPDATE outages SET min_seconds = min_seconds + ?, "
                   "lowest_charge = COALESCE(MIN(lowest_charge, ?), "
                   f"lowest_charge, ?) WHERE {OPEN}",
                   (battery_seconds(last, now), charge, charge,
                    last.enrolled))
    last = last._replace(stamp=now.stamp, battery=battery, boot=now.boot,
                         monotonic=now.monotonic)
    if mode != "online":
        return last
    db.execute(f"UPDATE outages SET ended = ?, max_seconds = ? WHERE {OPEN}",
               (now.stamp, mains_seconds(last, now), last.enrolled))
    return last._replace(mains_boot=now.boot, mains_monotonic=now.monotonic)


def add_short_cuts(db: sqlite3.Connection, enrolled: str,
                   cuts: list[tuple]) -> None:
    """Add a line for each power cut that only upsmon has seen."""
    db.executemany("INSERT INTO outages (enrolled, started, ended, "
                   "min_seconds, max_seconds) VALUES (?, ?, ?, ?, ?)",
                   [(enrolled, *cut) for cut in cuts])


def update(folder: Path, name: str, samples: sqlite3.Connection) -> None:
    """Bring the log of one UPS up to date with its saved readings.

    samples is the open history. Everything happens in one transaction
    that also notes the newest reading, so repeating it changes nothing
    and an interrupted run is made up for by the next one. After a new
    enrollment under the same name the log goes on, but an open line of
    the old one stays without an end, because nobody saw it.
    """
    enrolled = enrollment(samples)
    with closing(connect(folder / FOLDER / f"{name}.db", KIND,
                         True)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM progress").fetchone()
        last = Progress(*row) if row else None
        same = last is not None and last.enrolled == enrolled
        history = saved_samples(samples)
        stamp = last.stamp if same else ""
        # The history refuses a sample that is not newer than the last.
        found = [sample for sample in history if sample.stamp > stamp]
        if not found:
            return
        if not same:
            last = Progress(last.since if last else found[0].stamp, enrolled)
        pairs = mains_pairs(history, stamp)
        events = ups_journal.read(name, settled(next(iter(pairs.values()))),
                                 found[-1].stamp) if pairs else []
        # The journal may need more time than one database operation may.
        ups_database.limit_time(db, ups_database.QUERY_SECONDS)
        for sample in found:
            last = add(db, last, sample)
            if sample.stamp in pairs:
                add_short_cuts(db, enrolled, short_cuts(
                    events, pairs[sample.stamp], sample))
        db.execute("DELETE FROM progress")
        db.execute("INSERT INTO progress VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                   last)
        db.execute("DELETE FROM outages WHERE id IN (SELECT id FROM outages "
                   "ORDER BY id DESC LIMIT -1 OFFSET ?)", (KEEP,))


def totals(rows: list[dict], now: datetime, days: int) -> dict:
    """Count the power cuts that started in the last days.

    An upper limit is given only if every one of them has one.
    """
    first = ups_history.utc_text(now - timedelta(days=days))
    recent = [row for row in rows
              if first <= row["started"] <= ups_history.utc_text(now)]
    least = [row["min_seconds"] for row in recent]
    most = [row["max_seconds"] for row in recent]
    known = None not in most
    return {"days": days, "count": len(recent),
            "min_seconds": round(sum(least), 3),
            "max_seconds": round(sum(most), 3) if known else None,
            "longest_min_seconds": max(least, default=0),
            "longest_max_seconds": max(most, default=0) if known else None}


def report(folder: Path, name: str, now: datetime) -> dict:
    """Return the power cuts of the last year, newest first, with totals.

    A log that does not exist yet is empty and has no "since".
    """
    first = ups_history.utc_text(now - timedelta(days=SHOWN_DAYS))
    since, found = None, []
    try:
        with closing(connect(folder / FOLDER / f"{name}.db", KIND,
                             False)) as db:
            db.execute("BEGIN")
            row = db.execute("SELECT since FROM progress").fetchone()
            since = row[0] if row else None
            found = db.execute(
                "SELECT started, ended, min_seconds, max_seconds, "
                "lowest_charge, outages.enrolled != progress.enrolled "
                "FROM outages, progress WHERE started >= ? "
                "ORDER BY id DESC", (first,)).fetchall()
    except FileNotFoundError:
        pass
    rows = [{"started": started, "ended": ended,
             "min_seconds": round(least, 3),
             "max_seconds": None if most is None else round(most, 3),
             "lowest_charge_percent": charge,
             "earlier_enrollment": bool(earlier)}
            for started, ended, least, most, charge, earlier in found]
    return {"schema": SCHEMA, "device": name, "since": since,
            "short_cuts_seen": ups_journal.watched(name),
            "reported_at": now.isoformat(), "outages": rows[:WINDOW],
            "totals": [totals(rows, now, days) for days in PERIODS]}
