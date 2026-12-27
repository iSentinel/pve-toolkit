# Power Management for PVE Toolkit

The optional [pve-toolkit-ups package](../../addons/ups/pve-toolkit-ups/)
may be installed and removed on lab nodes, also without a physical UPS.
It is published together with the standard packages. Its [CLI guide](../../addons/ups/pve-toolkit-ups/usr/share/doc/pve-toolkit-ups/README.md)
covers lab installation and checks in an extracted archive.
The repository commands below import the same package sources.

## Reading the node tab

Open a node, then PVE Toolkit and Power Management in its menu. The entry
appears a moment after the menu. If the web node has the package but the
selected node lacks it, the page explains what to install. The coloured
line says how the UPS is powered and what needs
attention: green for mains power, yellow for a warning, red for a low
battery, an announced shutdown or a missing reading.

The open tab asks the node again every 20 seconds and keeps the chosen
table, its sorting and the scroll position. It does not ask while the
browser tab is hidden. Refresh starts over at once.

A disconnected, starting or stale driver leaves the five current values
blank. The charts and event list keep earlier measurements. If no reading
was saved for 3 minutes, the tab says that collection has stopped and
shows the command that turns it on. Times are shown in the time zone of
the browser, like everywhere in PVE. Battery time is rounded down to
minutes. JSON and HTML exports keep UTC and seconds.

PVE reopens the last used tab of a node page. Right after a browser
reload the menu does not know yet whether the node has the package, so
PVE may open another entry; choose Power Management again.

If the tab cannot load the matching interface, check the connection and
reload the page. If it still fails, verify that the web node and the
selected node have identical UPS browser files. A missing permission or an expired poll clears the
display. No history is fetched from a different node as a fallback.

## Power cuts

The tab "Power cuts" lists the times on battery of the last 365 days with
totals for 30 and 365 days. A power cut of less than a minute that falls
between two readings is taken from the messages of upsmon in the journal,
if upsmon watches the UPS on this node. See "Power cuts" in the
[CLI guide](../../addons/ups/pve-toolkit-ups/usr/share/doc/pve-toolkit-ups/README.md)
for the accuracy and the file.

## Charts

The tabs "30 days" and "365 days" show the lowest, the mean and the
highest value of every hour or of every 24 hours, with gaps where readings
are missing. See "Charts of a month and a year" in the
[CLI guide](../../addons/ups/pve-toolkit-ups/usr/share/doc/pve-toolkit-ups/README.md#charts-of-a-month-and-a-year).

Tab to a measurement and use the arrow keys to move one interval at a
time. Home selects the oldest interval and End the newest. The slider
provides the local time, mean, range and percentage of time with readings
to screen readers. A gap says "No readings". Moving the mouse over the
chart previews another interval without changing the keyboard selection.
The regular 20-second history refresh leaves the chart controls in place.

```sh
python3 -B -m unittest tests.test_ups_trends tests.test_ups_outages
```

## Shutdown

The tab "Shutdown" says whether NUT can shut this node down safely in a
power cut: whether upsmon runs, watches the UPS and is signed in, whether
the battery lasts for the slowest shutdown, and whether HA gets in the
way. Each line has a next step if something is wrong. The tab only reads,
and it is also shown on a node without an own UPS. An open tab repeats the
check every 5 minutes, and "Refresh" repeats it at once. The codes, the
calculation and the limits are in "Shutdown check" in the
[CLI guide](../../addons/ups/pve-toolkit-ups/usr/share/doc/pve-toolkit-ups/README.md#shutdown-check).

```sh
python3 -B -m tools.ups_runtime.ups_shutdown --help
python3 -B -m unittest tests.test_ups_shutdown
```

## All UPSes of a cluster

"Datacenter", PVE Toolkit, Power Management shows all UPSes of the cluster
on one page: the state of each UPS, the nodes it powers, and whether upsmon
runs on each node. Nodes that are offline, lack the package or refuse the
answer stay in the list with the reason, and the line at the top is green
only if no data is missing and upsmon runs on every node. What the page can and cannot know is in "All
UPSes of a cluster" in the
[CLI guide](../../addons/ups/pve-toolkit-ups/usr/share/doc/pve-toolkit-ups/README.md#all-upses-of-a-cluster).

The line above the tables is a live region. A screen reader can announce
the complete message when it changes, for example when a UPS switches to
battery power. A change in charge alone updates the device table without
repeating the message.

### Save a cluster summary

Choose **Export observation report** in the Datacenter toolbar, or focus
the button and press Enter. The browser saves `ups-cluster-summary.json`.
The button is disabled as long as no node has returned a usable summary.
During a refresh it waits for the new readings and then saves one file.
After 30 seconds or a backward clock change the page refreshes first.
Closing or hiding the page cancels a pending download.

The file uses `ups-cluster-counts-v1`. It contains the browser time of the
last completed refresh in UTC and the following counts.

- `nodes` gives the total, the number that answered and the number reporting
  `upsmon_running`. If fewer nodes answered than the total, the list of
  power sources may be incomplete.
- `sources` counts each known UPS once, including a shared UPS. The power
  modes and `unavailable` add up to the total. An expired or withheld
  reading, a missing reading or an unrecognized mode counts as unavailable.
  The separate `warning` and `critical` counts can overlap the power modes.
  For example, a UPS on battery with low charge counts as both `battery`
  and `critical`.

The browser builds the file locally. It omits names, addresses, ports,
serial numbers, individual measurements, free text and the links between
nodes and power sources. Review the timestamp and cluster counts before
sharing them. The private history exports on a node are unchanged.

```sh
python3 -B -m tools.ups_runtime.ups_summary --help
python3 -B -m unittest tests.test_ups_summary
node --test tests/ups_cluster_ui_test.js
```

## Battery operation

The node overview uses the last 120 polls. Offline JSON and HTML exports
use up to 1,440 retained polls. The summary covers only the displayed
window. A response to a single write covers just that one observation.

The JSON field `battery_summary` includes the number of observed periods
(`periods`), battery readings (`samples`), elapsed seconds between
consecutive battery readings (`observed_seconds`) and the lowest recorded
charge during those readings (`minimum_charge_percent`).
`observed_time_basis` says which clock measured that time:
`steady_clock` (not changed by wall clock corrections) or
`wall_clock_estimate` (older histories without boot data). Zero charge
is a measurement. An unknown charge or duration appears as null in JSON and a
dash in the interface.

A missing reading, a gap longer than 180 seconds, a different mode or
calibration ends a period. For example, readings on battery at 12:01 and
12:02 followed by an online reading at 12:03 contribute 60 seconds. A
single battery reading counts as a period with unknown duration. No time
is added before the first or after the last battery reading. These numbers
cannot establish how long mains power was absent or predict runtime.

## Single observations

This development tool takes one UPS snapshot. It requires Python 3.13
and the Toolkit development environment with Loguru. It does not install a
service, configure a driver, open a serial port or control power.

## Try it offline

From the repository root, with the development environment active, run

```sh
python3 -B tools/ups_observation.py --help
python3 -B tools/ups_observation.py --simulate online
python3 -B tools/ups_observation.py --simulate low
python3 -B tools/ups_observation.py --ups lab --dry-run
```

Other examples include `battery`, `recovery`, `overload` and `calibration`.
Each example uses fixed values. A dry run shows the planned command
without starting it.

## Read an existing local NUT server

Use this mode only when a local NUT server already monitors the UPS.
Do not start a second driver for a device managed by another service.
The optional [upsc client](https://networkupstools.org/docs/man/upsc.html)
comes from the system's nut-client package. This tool neither bundles
nor redistributes it. Review licensing before any future packaging.

```sh
python3 -B tools/ups_observation.py --list
python3 -B tools/ups_observation.py --ups lab
```

Replace `lab` with a name from the list. The tool queries only 127.0.0.1.
It limits the client to five seconds and 64 KiB of standard output.
If a query fails, check that /usr/bin/upsc exists, the server is running
and the device name is correct. The client recognizes the exact
stale-data and disconnected-driver messages. Raw errors are discarded.

## Read the report

Standard output contains JSON. Loguru sends diagnostics to standard error.
Exit 0 and PASS mean the operation succeeded. A UPS on low battery can
still return PASS. Exit 1 means no usable result. Exit 2 indicates a
command-line usage error.

Check `source` and `dry_run` before interpreting the report. The UTC
`reported_at` time records when the tool created the report. It cannot
prove when the driver last sampled the device. Missing readings are null.
Voltage is in volts, runtime in seconds, charge and load in percent.

Read `flags` alongside `mode`. An online UPS can report an alarm.
Battery operation during calibration does not establish a mains outage.
Low battery remains visible even during calibration. No report permits
automatic shutdown, battery tests, calibration or changes to settings.

## Offline tests

```sh
python3 -B -m unittest tests.test_ups_observation
```

The tests use synthetic responses and temporary child processes.
Real driver behavior, hardware and PVE integration remain unverified.

## Record and review history

Use a trusted private directory. Keep a separate file per device and
a separate file for simulated data. Run the following in the development
environment to simulate a short battery cycle.

```sh
python3 -B tools/ups_history.py --help
python3 -B tools/ups_history.py demo.db --simulate online
python3 -B tools/ups_history.py demo.db --simulate battery
python3 -B tools/ups_history.py demo.db --simulate low
python3 -B tools/ups_history.py demo.db --simulate recovery
python3 -B tools/ups_history.py demo.db --show
python3 -B tools/ups_history.py demo.db --html > demo.html
```

Open demo.html locally. Do not redirect output to the database itself.
The HTML file contains no active scripts. It is a static report, so repeat
the export to see later samples. Treat the report as private because it
contains the local device name and operating history.

To inspect the plan and collect one sample for an existing local UPS, run

```sh
python3 -B tools/ups_history.py lab.db --ups lab --dry-run
python3 -B tools/ups_history.py lab.db --ups lab
```

Each write attempts one observation and returns the newest row. An
unsuccessful query appends a missing reading and exits 1. A database or
input error also exits 1 and may produce no JSON. Read requests never poll
the UPS. No background job is installed. The file retains 1,440 samples,
about one day at one-minute intervals. A gap over 180 seconds interrupts
the charts and mode comparisons. The first visible sample establishes a
baseline. Active warnings there may have started earlier.

A recent report can still contain old driver data. Check the source,
time, flags and findings. A communication recovery does not prove mains
recovery. Diagnostic findings describe reported conditions only. Neither
maintenance nor shutdown can be enabled from the report.

## Scheduled collection preview

Use the [CLI guide](../../addons/ups/pve-toolkit-ups/usr/share/doc/pve-toolkit-ups/README.md)
for the registration requirements and exit codes. Inspect a plan from the
repository without reading a database or contacting NUT.

```sh
python3 -B -m tools.ups_runtime.ups_enroll --help
python3 -B -m tools.ups_runtime.ups_collect --help
python3 -B -m tools.ups_runtime.ups_collect --ups lab --dry-run
python3 -B -m unittest tests.test_ups_collect tests.test_ups_enroll
```

The template polls one registered local device at a time. Installing the
package enables no timer. `pve-toolkit-ups schedule --ups NAME --enable`
collects every minute (every 10 seconds on battery) and again after each
reboot; `--disable` turns this off. A timer started by hand with
`systemctl start` does not come back after a reboot. Check the plan from
the repository:

```sh
python3 -B -m tools.ups_runtime.ups_schedule --help
python3 -B -m tools.ups_runtime.ups_schedule --ups lab --enable --dry-run
python3 -B -m unittest tests.test_ups_schedule
```

If the collector stops in the middle of a write, the web view reports the
history as unavailable. The next collection repairs the file and restores
the previous samples. The device list leaves out a device whose history
window cannot be read, is busy, or was not checked within 3 seconds, and
still shows the others. The list also counts the devices that were left
out, so the view can say "The saved UPS histories cannot be read" instead
of "No UPS is enrolled on this node". When some histories cannot be read,
the toolbar names each one and why, for example "Histories that cannot be
read: old (damaged or unknown format), slow (in use)". A node with an older package reports only the count. The
remaining devices stay selectable. Refresh clears the notice when all
histories recover or access is denied.

A missing NUT driver connection appears as
driver_disconnected. A stale reading appears as driver_stale. Both leave
a gap in the chart. The next usable reading records communication_restored.
See [integration details](INTEGRATION.md) and the [driver lab](LAB.md).

## Development checks

```sh
python3 -B -m unittest tests.test_ups_history tests.test_ups_observation
python3 -B -m unittest tests.test_ups_limits tests.test_ups_recovery
node --test tests/ups_view_ui_test.js
python3 -B -m unittest tests.test_ups_translation
```

Numeric examples were adapted from the public
[NUT device data library](https://networkupstools.org/ddl/APC/Smart-UPS_1500.html).
The tests reconstruct selected fields. They do not replay complete captures.
The [integration review](INTEGRATION.md) describes the offline ExtJS view
and the remaining permission and packaging checks.

## Replay a saved sample privately

From the repository root, use a regular file containing one upsc listing
or one commented NUT device library sample. Use a private directory.
The file may contain a serial number, location and other private settings.
Do not commit the file. Inspect the result before sharing it.

```sh
python3 -B tools/ups_observation.py --capture sample.dev
```

The command reads up to 64 KiB plus one byte to detect overflow. It skips
comment lines and exports only status flags and supported measurements.
It never starts a client or executes instructions from the file. The result
is marked offline-capture. Its timestamp is the replay time.

The collector treats WAIT as driver_starting and a stale response as
driver_stale. Both record a missing reading. Existing histories remain
readable. On a new driver error, SQLite adds a table for reasons. Expired
samples and their reasons are removed together. Older WAIT and STALE
snapshots are treated as missing on read without rewriting them.

A successful recent poll only establishes when the client returned data.
Driver freshness remains unverified even while the server reports OL.
See [the NUT lab](LAB.md) for a repeatable test.

```sh
python3 -B -m unittest tests.test_ups_reader
```

## Check local serial mappings

Run from the repository root using an existing NUT installation.
The check uses two rounds, at most 16 NUT names and a shared 15-second
client budget. It does not open a serial port, list unrelated processes,
change driver settings or start services.

```sh
python3 -B -m tools.ups_inventory --help
python3 -B -m tools.ups_inventory --dry-run
python3 -B -m tools.ups_inventory
```

It compares the driver and port reported by each local device. It uses
Linux device numbers for ttyS, ttyUSB and ttyACM character devices,
including links under /dev/serial/by-id and /dev/serial/by-path.
Repeated unresolved paths are also flagged. The JSON includes local UPS
names but omits driver ports, serial numbers and resolved paths.

| Result | Meaning |
| --- | --- |
| PASS, exit 0 | Both rounds found distinct, resolved serial mappings. |
| REVIEW, exit 1 | A duplicate, unsupported port, missing reading or simulator needs review. |
| FAIL, exit 1 | Discovery failed, the list was empty or oversized, or mappings changed. |

A unique mapping does not establish exclusive access. Another daemon can
still hold a port. Direct USB selection, network devices and automatic
port selection cannot be verified this way. No result enables maintenance.
The [NUT lab](LAB.md) verifies that a simulated driver requires review.
See [browser checks](BROWSER.md) for the ExtJS preview.

## Notifications

Power changes are sent through the notification system of Proxmox VE. The
[CLI guide](../../addons/ups/pve-toolkit-ups/usr/share/doc/pve-toolkit-ups/README.md#notifications)
lists the events, the fields for filters and the limits.

```sh
python3 -B -m tools.ups_runtime.ups_notify --help
python3 -B -m unittest tests.test_ups_notify
```

The dialog in the web interface has no entry for the fields `ups` and
`event`. These commands were checked on PVE 9.3.1. Replace TARGET with the
name of a notification target. The first rule sends only the start of
battery operation, the second one everything except UPS messages.

```sh
pvesh create /cluster/notifications/matchers --name ups-battery \
    --target TARGET --match-field 'regex:event=^on-battery$'
pvesh create /cluster/notifications/matchers --name no-ups \
    --target TARGET --match-field 'regex:type=^pve-toolkit-ups$' \
    --invert-match 1
```

## Migration notes

Power Management moved from a button and window in the PVE Toolkit
overview to a tab of its own in the node menu.

The node view uses GET /nodes/{node}/toolkit/ups. Core registers the
route through Nodes.pm. Blank lines left after `1;` in Storage/Scan.pm
by earlier Core builds remain until libpve-storage-perl replaces the file.
