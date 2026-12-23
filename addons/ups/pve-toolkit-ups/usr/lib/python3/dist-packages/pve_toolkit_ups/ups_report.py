"""Render a standalone UPS report without scripts or network I/O."""

from datetime import datetime
from html import escape

# Events after which two samples must not be compared or joined. The
# history and the browser view use the same list.
BREAKS = ("sampling_gap", "reboot", "clock_jump", "clock_unknown")

STYLE = """
*{box-sizing:border-box}
body{background:#f3f5f8;color:#152c42;margin:0;font:15px/1.5 system-ui}
main{max-width:1100px;margin:auto;padding:28px 4%}
header{border-top:4px solid #e97912;padding-top:14px}
h1{font-size:28px;margin:8px 0}
h2{font-size:17px;margin:0 0 8px}
small,footer{color:#4c6276}
section,article{background:white;border:1px solid #dce3ea;border-radius:8px;
padding:16px;margin:10px 0}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));
gap:10px}
strong{display:block;font-size:22px}
section{overflow:auto}
svg{display:block;width:100%;height:120px;margin:10px 0}
.axis{display:flex;justify-content:space-between;color:#52697e;font-size:13px}
table{border-collapse:collapse;width:100%;text-align:left;font-size:14px}
td,th{padding:8px;border-bottom:1px solid #dce3ea}
th{background:#edf2f6}
.warn{color:#923600;background:#fff2dd;padding:10px}
@media print{section,.grid{break-inside:avoid}body{background:white}}
"""
SCHEMA = "ups-history-v1"
METRICS = (
    ("charge_percent", "Charge", "%", "#007768"),
    ("load_percent", "Load", "%", "#3456ab"),
    ("input_volts", "Input", "V", "#a64e00"),
    ("output_volts", "Output", "V", "#57538b"),
    ("runtime_seconds", "Runtime", "s", "#374f62"),
)


def display(value: float | None, unit: str) -> str:
    """Show missing data explicitly, including on the last failed poll."""
    return "—" if value is None else f"{value:g} {unit}"


def clock(row: dict) -> str:
    """Format UTC timestamps without fractional seconds."""
    return datetime.fromisoformat(row["time"]).strftime("%Y-%m-%d %H:%M:%S")


def graph(rows: list[dict], key: str, title: str, unit: str,
          color: str) -> str:
    """Plot actual time intervals and break paths at missing samples."""
    times = [datetime.fromisoformat(row["time"]).timestamp() for row in rows]
    values = [(row["snapshot"] or {}).get(key) for row in rows]
    known = [value for value in values if value is not None]
    if not known:
        return f"<section><h2>{title}</h2>No measurements</section>"
    top = max(100 if unit == "%" else 1, max(known))
    span = times[-1] - times[0] or 1
    path = []
    start = True
    for row, stamp, value in zip(rows, times, values):
        if value is None:
            start = True
            continue
        x = 4 + 992 * (stamp - times[0]) / span
        y = 116 - 112 * value / top
        # Never join a line across a gap, reboot or clock jump.
        move = start or any(event in BREAKS for event in row["events"])
        point = f"{x:.3f},{y:.2f}"
        path.append(("M" if move else "L") + point)
        if move:
            path.append("l0.01,0")
        start = False
    return f"""<section><h2>{title} · {unit}</h2>
    <small>Range {min(known):g} – {max(known):g} {unit}
    · Scale 0 – {top:g}</small>
    <svg viewBox="0 0 1000 120" preserveAspectRatio="none" role="img"
         aria-label="{title} over time">
    <path d="M0 4H1000 M0 60H1000 M0 116H1000" stroke="#dde5ed"/>
    <path d="{' '.join(path)}" fill="none" stroke="{color}" stroke-width="3"
          stroke-linecap="round" vector-effect="non-scaling-stroke"/></svg>
    <div class="axis"><span>{clock(rows[0])}</span>
    <span>{clock(rows[-1])}</span></div></section>"""


def event_table(rows: list[dict]) -> str:
    """Show the most recent changes first, including failed observations."""
    lines = []
    for row in reversed(rows):
        if row["events"]:
            labels = ", ".join(row["events"]).replace("_", " ")
            flags = " ".join((row["snapshot"] or {}).get("flags", []))
            lines.append(f"<tr><td>{clock(row)}</td><td>{escape(labels)}"
                         f"</td><td>{escape(flags)}</td></tr>")
    if not lines:
        return "<section><h2>Events</h2>No changes recorded</section>"
    return f"""<section><h2>Events</h2><table><thead><tr>
    <th>Time UTC</th><th>Observation</th><th>Flags</th></tr></thead>
    <tbody>{''.join(lines)}</tbody></table></section>"""


def battery_section(summary: dict) -> str:
    """Keep historical battery use separate from the latest measurements."""
    seconds = display(summary["observed_seconds"], "s")
    # Older reports said "observed_time_clock_verified" instead.
    estimate = (summary.get("observed_time_basis") == "wall_clock_estimate"
                or summary.get("observed_time_clock_verified") is False)
    if estimate and summary["observed_seconds"] is not None:
        seconds += " (wall clock estimate)"
    charge = display(summary["minimum_charge_percent"], "%")
    return f"""<section><h2>Battery operation in this window</h2>
    <p>Periods: {summary['periods']} · Samples: {summary['samples']} ·
    Observed time: {seconds} · Minimum charge: {charge}</p>
    <small>Only intervals between consecutive battery readings count.
    Calibration and gaps are excluded. Mains outage duration is unknown.
    </small></section>"""


# Plain words for the owner states of a report.
OWNER_LABELS = {
    "confirmed": "confirmed",
    "unverified": "not verified (the UPS reported no serial number)",
    "unknown": "unknown (not enrolled or an older history)",
    "changed": "a different UPS answered",
    "unconfirmed": "not confirmed (an earlier check was interrupted)",
    "check_running": "check in progress",
}


def latest_section(report: dict, reading: dict, withheld: bool) -> str:
    """Describe the newest sample and the findings above the cards."""
    last = report["samples"][-1]
    mode = escape(reading.get("mode", "unavailable"))
    flags = escape(" ".join(reading.get("flags", [])))
    html = (f"<h2>{escape(last['source'])} · "
            f"{len(report['samples'])} samples</h2>")
    if withheld:
        html += ('<p class="warn">Current reading withheld: the UPS '
                 'answering to this name is not confirmed</p>')
    elif not report["recent_sample"]:
        html += '<p class="warn">No recent usable reading at export</p>'
    html += f"<p>Last sample · {clock(last)} · {mode} · {flags}</p>"
    if "owner_state" in report:
        owner = OWNER_LABELS.get(report["owner_state"], "unknown")
        html += f"<p>UPS owner · {escape(owner)}</p>"
    findings = report["diagnostics"]["findings"]
    if findings:
        message = ", ".join(findings).replace("_", " ")
        html += f'<p class="warn">{escape(message)}</p>'
    return html


def render(report: dict) -> str:
    """Label synthetic data and separate old readings from current reports.

    This is an internal step of the history command: it only turns a
    report that this module built into HTML. It is not an input boundary
    for reports from other programs; those are checked by the node
    window. A report of another schema is still refused here, so an
    unknown format is never drawn as if it were understood.
    """
    if report.get("schema") != SCHEMA:
        raise ValueError("unsupported UPS report schema")
    rows = report["samples"]
    header = f"""<!doctype html><html lang="en"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy"
          content="default-src 'none'; style-src 'unsafe-inline'">
    <title>UPS history · PVE Toolkit</title><style>{STYLE}</style>
    <main><header>PVE Toolkit / Power Management
    <h1>UPS history</h1>Static report · UTC ·
    {escape(report['reported_at'])}</header>"""
    if not rows:
        return header + "<p>No observations</p></main></html>"
    # A withheld reading may come from a different or unconfirmed UPS,
    # so it is kept in the history but not shown as the latest values.
    withheld = report.get("current_reading_withheld") is True
    reading = {} if withheld else rows[-1]["snapshot"] or {}
    header += latest_section(report, reading, withheld)
    cards = "".join(
        f"<article>{title}<strong>{display(reading.get(key), unit)}"
        "</strong></article>" for key, title, unit, _ in METRICS
    )
    charts = "".join(graph(rows, *metric) for metric in METRICS)
    return (header + f'<div class="grid">{cards}</div>'
            + battery_section(report["battery_summary"]) + charts
            + event_table(rows) + "<footer>Report times do not establish "
            "driver freshness. Gaps over 180 seconds break the charts."
            "</footer></main></html>")
