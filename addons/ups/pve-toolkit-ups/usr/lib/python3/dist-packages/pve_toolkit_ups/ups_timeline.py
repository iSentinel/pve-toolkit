"""Explain saved UPS readings: events, gaps, findings and the report."""

import json
import sqlite3
from datetime import datetime

from . import ups_database
from .ups_report import BREAKS

# A longer pause between two readings counts as a gap: at exactly this
# time they still belong together.
GAP_SECONDS = 180
# A reading of this age is no longer current. The browser uses the same
# limit (STALE_MS), and tests/test_ups_limits.py compares both.
FRESH_SECONDS = 180
# Within one boot, wall time and the steady clock may drift apart by
# this many seconds between two samples before it counts as a jump.
CLOCK_TOLERANCE = 30
# Owner findings under which the newest reading is not shown as current.
# The saved samples stay readable as history.
WITHHELD = ("device_changed", "owner_unconfirmed", "owner_check_running")
# The owner state each finding leads to, strongest first. A history
# whose findings match none of them has a confirmed owner: it is
# enrolled with a serial number, not blocked and has no open check.
OWNER_STATES = (
    ("device_changed", "changed"),
    ("owner_unconfirmed", "unconfirmed"),
    ("owner_check_running", "check_running"),
    ("owner_unknown", "unknown"),
    ("identity_unverified", "unverified"),
)
EVENT_FLAGS = {
    "LB": "low_battery",
    "CAL": "calibration",
    "OVER": "overload",
    "RB": "replace_battery",
    "ALARM": "alarm",
    "FSD": "forced_shutdown",
}


def changes(previous: dict | None, current: dict) -> list[str]:
    """Compare consecutive readings without guessing mains availability."""
    events = []
    if previous and previous["mode"] != current["mode"]:
        events.append("mode_" + current["mode"])
    for flag, label in EVENT_FLAGS.items():
        active = flag in current["flags"]
        before = bool(previous and flag in previous["flags"])
        if active != before:
            events.append(label + ("_active" if active else "_cleared"))
    return events


def legacy(reading: dict | None, reason: str | None) -> tuple:
    """Older collectors could store a startup status as a reading."""
    if reading and "WAIT" in reading["flags"]:
        return None, "driver_starting"
    if reading and "STALE" in reading["flags"]:
        return None, "driver_stale"
    return reading, reason


def clock_events(before: tuple | None, after: tuple | None,
                 seconds: float, strict: bool) -> list[str]:
    """Compare two samples' boot data with the wall time between them.

    before and after are (boot id, steady clock), with None values when
    a sample has no boot data. "reboot" marks a new boot. "clock_jump"
    marks wall time that moved by more than CLOCK_TOLERANCE seconds
    apart from the steady clock in one boot. "clock_unknown" marks a
    pair where a reboot or a clock change cannot be ruled out: boot data
    is missing on one side, or the steady clock did not move forward.
    strict is set for format 1 histories, which always save boot data
    when the system provides it; there, two samples without boot data
    are "clock_unknown" too. Older histories never saved boot data, so
    such pairs get no mark and their rows say clock_known false.
    """
    known = [bool(side) and None not in side for side in (before, after)]
    if not any(known):
        return ["clock_unknown"] if strict else []
    if not all(known):
        return ["clock_unknown"]
    if before[0] != after[0]:
        return ["reboot"]
    steady = after[1] - before[1]
    if steady <= 0:
        return ["clock_unknown"]  # the steady clock never goes back
    if abs(seconds - steady) > CLOCK_TOLERANCE:
        return ["clock_jump"]
    return []


def steady_seconds(before: tuple | None, after: tuple,
                   events: list[str]) -> float | None:
    """Return the steady clock time between two samples of one boot.

    It is None when either sample lacks boot data or the pair is marked
    with any clock or continuity event, so it is only given for time
    that the steady clock itself confirms.
    """
    if (events or not before or None in before or None in after
            or before[0] != after[0]):
        return None
    return round(after[1] - before[1], 6)


def interval(before: tuple | None, after: tuple, seconds: float,
             strict: bool) -> tuple[list[str], float | None]:
    """Describe the time between two samples in a row.

    Return the events that break the comparison and the steady clock time,
    or None if that is not certain. The history, the log of power cuts and
    the charts all use this rule. Either clock may show the gap: a small
    correction of the wall clock can hide part of a long steady interval.
    """
    events = clock_events(before, after, seconds, strict)
    steady = steady_seconds(before, after, events)
    if max(seconds, steady or 0) > GAP_SECONDS:
        return [*events, "sampling_gap"], None
    return events, steady


def is_fresh(stamp: str, now: datetime) -> bool:
    """Tell whether a reading of this time may be shown as current."""
    age = now - datetime.fromisoformat(stamp)
    return 0 <= age.total_seconds() < FRESH_SECONDS


def timeline(db: sqlite3.Connection,
             limit: int = ups_database.KEEP) -> list[dict]:
    """Break comparisons across missing data and long polling intervals."""
    if not 1 <= limit <= ups_database.KEEP:
        raise ValueError("invalid history length")
    ups_database.limit_time(db, ups_database.QUERY_SECONDS)
    version = db.execute("PRAGMA user_version").fetchone()[0]
    strict = version == ups_database.VERSION
    result = []
    previous = last = clock = None
    for stamp, source, data, reason, *acquired in reversed(
            ups_database.history_rows(db, limit)):
        now = datetime.fromisoformat(stamp)
        reading, reason = legacy(json.loads(data) if data else None, reason)
        events, steady = [], None
        if last:
            seconds = (now - last).total_seconds()
            events, steady = interval(clock, acquired, seconds, strict)
        if any(event in BREAKS for event in events):
            previous = None
        if reading is None:
            if not last or previous or events:
                events.append("unavailable")
            if reason and (not result or result[-1]["error"] != reason):
                events.append(reason)
        else:
            if last and result[-1]["snapshot"] is None:
                events.append("communication_restored")
            events.extend(changes(previous, reading))
        result.append({"time": stamp, "source": source,
                       "snapshot": reading, "events": events,
                       "error": reason,
                       "clock_known": None not in acquired,
                       "steady_seconds": steady})
        previous, last, clock = reading, now, acquired
    return result


def reading_findings(current: dict) -> list[str]:
    """List what the newest reading itself reports as worth attention."""
    findings = []
    if current["mode"] != "online":
        findings.append("mode_" + current["mode"])
    for flag, label in EVENT_FLAGS.items():
        if flag in current["flags"]:
            findings.append(label)
    if "CHRG" in current["flags"]:
        findings.append("charging")
    if "DISCHRG" in current["flags"]:
        findings.append("discharging")
    for field in ("charge_percent", "runtime_seconds", "load_percent"):
        if current.get(field) is None:
            findings.append("missing_" + field)
    if (current.get("load_percent") or 0) > 100:
        findings.append("load_above_100_percent")
    return findings


def diagnostics(rows: list[dict], recent: bool,
                owner: list[str] | None = None) -> dict:
    """Summarize reported warnings without granting maintenance permission.

    When the owner findings withhold the newest reading, it is not
    described as current: only "current_reading_withheld" is added.
    """
    findings = list(owner or [])
    current = rows[-1]["snapshot"] if rows else None
    if current is None:
        findings.append("unavailable")
        if rows and rows[-1].get("error"):
            findings.append(rows[-1]["error"])
    elif any(item in WITHHELD for item in findings):
        findings.append("current_reading_withheld")
    else:
        if not recent:
            findings.append("stale_or_future_sample")
        findings.extend(reading_findings(current))
    return {"findings": findings, "maintenance_allowed": False,
            "shutdown_allowed": False}


def battery_summary(rows: list[dict]) -> dict:
    """Describe battery readings in this window without inferring outages.

    One reading starts a period but has no duration. Time is added
    only between consecutive battery readings of one stream, never
    across a gap, reboot or clock change, nor after the last reading.
    It comes from the steady clock where a row has it, otherwise (only
    in format 0 histories) from the wall clock as an estimate.
    """
    periods = samples = 0
    previous = None
    steady = estimated = 0.0
    charges = []
    for row in rows:
        reading = row["snapshot"]
        if (not reading or reading["mode"] != "battery"
                or "CAL" in reading["flags"]):
            previous = None
            continue
        stamp = datetime.fromisoformat(row["time"])
        if any(event in BREAKS for event in row["events"]):
            previous = None
        if previous is None or row["source"] != previous[0]:
            periods += 1
        else:
            interval = (stamp - previous[1]).total_seconds()
            if not 0 < interval <= GAP_SECONDS:
                periods += 1
            elif row.get("steady_seconds") is not None:
                steady += row["steady_seconds"]
            else:
                estimated += interval
        samples += 1
        previous = (row["source"], stamp)
        if reading.get("charge_percent") is not None:
            charges.append(reading["charge_percent"])
    return {"periods": periods, "samples": samples,
            "observed_seconds": round(steady + estimated, 3) or None,
            "observed_time_basis": time_basis(steady, estimated),
            "minimum_charge_percent": min(charges, default=None)}


def time_basis(steady: float, estimated: float) -> str | None:
    """Name the clock behind an observed battery time, if there is one."""
    if estimated:
        return "wall_clock_estimate"
    return "steady_clock" if steady else None


def owner_state(owner: list[str] | None) -> str:
    """Name the owner state for the report from the owner findings.

    None means the findings were not read, so the owner is unknown.
    """
    if owner is None:
        return "unknown"
    for finding, state in OWNER_STATES:
        if finding in owner:
            return state
    return "confirmed"


def report(rows: list[dict], now: datetime,
           owner: list[str] | None = None) -> dict:
    """Mark missing, old and future observations as unusable.

    owner holds extra findings from owner_findings(), if read. Two
    separate answers come from them. current_reading_withheld says the
    newest reading must not be shown as current (see WITHHELD); then no
    sample counts as recent, while the samples stay as history.
    owner_ready is true only when the owner is positively confirmed;
    owner_state says why not otherwise.
    """
    state = owner_state(owner)
    withheld = any(item in WITHHELD for item in owner or [])
    fresh = False
    if not withheld and rows and rows[-1]["snapshot"] is not None:
        fresh = is_fresh(rows[-1]["time"], now)
    return {"schema": "ups-history-v1", "recent_sample": fresh,
            "current_reading_withheld": withheld,
            "owner_state": state, "owner_ready": state == "confirmed",
            "reported_at": now.isoformat(), "samples": rows,
            "driver_freshness_verified": False,
            "battery_summary": battery_summary(rows),
            "diagnostics": diagnostics(rows, fresh, owner)}
