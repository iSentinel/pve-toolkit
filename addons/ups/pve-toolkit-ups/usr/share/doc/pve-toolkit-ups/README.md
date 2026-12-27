# PVE Toolkit UPS

Optional package of PVE Toolkit 0.1.0. It is not qualified for production
use: install it on lab nodes, also without a physical UPS. It starts no
service and never controls a UPS. The matching Core build supports an optional
node tab and native GET handler. The handler reads private local history
only. Installing the package starts no collector; you turn regular
collection on for each UPS. Native PVE qualification is pending.

## Install on a lab node

Install the five standard packages first, then this package next to
them. Installing it does not enable any collector, and nothing changes
until a UPS is enrolled.

In a cluster, install the same version on every node. A node without
the package refuses every UPS request with HTTP 501, also for nodes
that have it.

```sh
apt install ./pve-toolkit-ups_*_all.deb
apt remove pve-toolkit-ups
```

Installing and removing reload the PVE API and page loader through
Core, so the "Power Management" tab in the node menu appears or
disappears. Removal stops all collectors and turns their schedule off.
A reading that is being taken gets up to 20 seconds to finish first, and
a message that waits in the queue of Proxmox VE up to 15 seconds. If a
message is still waiting then, for example because `pve-notify-worker` is
stopped, removal goes on, says so, and that message is lost.
An upgrade leaves them running and keeps the schedule.

Removal does not hide a failed step:

- If a collector cannot be stopped, removal stops with exit 1 before
  any file is removed and names the unit. Stop it with
  `systemctl stop UNIT` and remove the package again.
  A refused removal can leave `pve-toolkit-core` waiting for its
  trigger (`dpkg -l` shows `it`). This is harmless and clears with the
  next successful package operation or with `dpkg --configure -a`.
- If the schedule cannot be turned off, removal stops with exit 1 as
  well. The message from `systemctl` above it names the reason.

APT can also deconfigure the package for a moment while it replaces a
package it depends on. Collection then stops but its schedule stays. It
returns with the next reboot, or at once with `schedule --enable`.
- If the PVE refresh cannot be queued, it is run at once. If that fails
  too, removal ends with exit 1 after the files are gone, because the
  removed UPS route may still be listed. Run `pve-toolkit-pve-refresh`
  as root to see the reason, then `apt remove pve-toolkit-ups` again.

Saved histories in /var/lib/pve-toolkit-ups
are kept, also on purge; delete them yourself if they are no longer
needed. Without a UPS the tab says that no UPS is enrolled.

## Add a UPS

A local NUT server must already read the UPS. Run as root on the node,
with the name from `upsc -l` instead of `lab`:

```sh
pve-toolkit-ups enroll --ups lab
pve-toolkit-ups schedule --ups lab --enable
```

The first command saves which UPS this is and one reading. The second
one collects a reading every minute, now and after every reboot, and
every 10 seconds while the UPS runs on battery. The tab
opens under PVE Toolkit in the menu of the node. From then on power
changes are also reported through Proxmox VE, see
[Notifications](#notifications).

The commands below also work from an extracted archive.

Use the following commands from the extracted archive root in an environment
with Python 3.11 or later and Loguru.

```sh
usr/bin/pve-toolkit-ups --help
usr/bin/pve-toolkit-ups observe --simulate low
usr/bin/pve-toolkit-ups inventory --dry-run
usr/bin/pve-toolkit-ups enroll --ups lab --dry-run
usr/bin/pve-toolkit-ups collect --ups lab --dry-run
usr/bin/pve-toolkit-ups schedule --ups lab --enable --dry-run
usr/bin/pve-toolkit-ups shutdown-check --dry-run
usr/bin/pve-toolkit-ups history demo.db --simulate online
usr/bin/pve-toolkit-ups history demo.db --show
usr/bin/pve-toolkit-ups history demo.db --html > report.html
```

Live observation requires an existing /usr/bin/upsc and local NUT server.
Check the existing driver before considering any configuration change.
Do not start multiple drivers for the same device. Use a private directory
and one history file per device. PASS describes the observation only.
A recent poll does not prove a fresh reading from the physical UPS.

## Notifications

After every scheduled reading the package compares the history with what
it reported before. It sends a message for each difference and nothing
while the state stays the same:

| Event | Sent when | Severity |
| --- | --- | --- |
| `on-battery` | The UPS runs on battery. A battery test does not count. | warning |
| `low-battery` | The UPS says that its battery is low. | error |
| `replace-battery` | The UPS asks for a new battery. | warning |
| `no-data` | No usable reading for 3 minutes, or another UPS answers to the name. The message names the reason. | warning |

The end of each state is reported as well, with `-ended` after the event
name and the severity `notice`, for example `on-battery-ended` when mains
power is back.

Proxmox VE delivers the messages, like those about backups. Set targets
and filters under Datacenter, Notifications. Without own settings they go
by mail to the address of `root@pam`. A filter can use these fields:

| Field | Value |
| --- | --- |
| `type` | `pve-toolkit-ups` |
| `hostname` | Name of the node |
| `ups` | NUT name of the UPS |
| `event` | Event from the table, or `test` |

In the web interface such a filter is called a notification matcher. This
is the way to one that sends only UPS messages, as in Proxmox VE 9.3:

1. Under Datacenter, Notifications, add a notification matcher and choose
   the target.
2. Add a rule. "Rule Type" is "Match Field", "Match Type" is "Regex",
   "Field" is `type` and the text is `^pve-toolkit-ups$`. "Exact" offers
   only the types of Proxmox VE itself.
3. "Invert Rule" turns this around: everything except UPS messages.
4. The rule type "Match Severity" selects by severity. With `error` only
   "battery is low" arrives, but also errors that are not from a UPS.

Every matcher works on its own. While the default one is still on, all
messages also go to its target.

The dialog cannot enter the fields `ups` and `event`. Make such a rule with
`pvesh`; the dialog shows it and keeps it when you save:

```sh
pvesh create /cluster/notifications/matchers --name ups-low \
    --target mail-to-root --match-field exact:type=pve-toolkit-ups \
    --match-field exact:event=low-battery
```

Send a test message as root to check the delivery:

```sh
pve-toolkit-ups notify --ups lab --test
pve-toolkit-ups notify --ups lab --dry-run
```

The second command only shows which events would be sent now. Both print
one JSON line. PASS and exit 0 mean that the messages are in the queue of
Proxmox VE, not that they arrived. FAIL and exit 1 mean at least one was
not accepted; it is tried again after the next reading. Exit 2 means wrong
options. See `journalctl -u pve-toolkit-ups-notify@lab.service` for the
reason. Problems with the delivery itself are in
`journalctl -u pve-notify-worker`.

Keep these limits in mind:

- Changes that start and end between two readings send no message. A short
  power cut is still in the log if upsmon saw it, see
  [Power cuts](#power-cuts).
- If power is back before a refused message could be repeated, that power
  cut is not reported.
- Nothing is sent while collection is turned off or its timer is stopped,
  because the check runs after a reading.
- If the node stops right after Proxmox VE accepted a message, the same
  message can be sent once more.
- Only one run for each UPS works at a time. A second one, for example a
  command typed during a scheduled run, exits with FAIL and sends nothing.
- During a power cut the network or the mail server may be down too.
  Proxmox VE does not repeat a delivery that a target refused.

What was reported is kept in /var/lib/pve-toolkit-ups/alerts, one small
file for each UPS. The texts can be changed like other PVE templates, with
files in /etc/pve/notification-templates/default/.

## Power cuts

The collector keeps a log of the times the UPS ran on battery. The tab
"Power cuts" shows those of the last 365 days, with the number, the total
time and the longest one for 30 and 365 days. The first line can only be
as old as the first reading. An update to this version takes over the
readings that are saved already, which is about one day.

While the UPS runs on battery it is read every 10 seconds instead of once
a minute. This is what that covers and what it does not:

| Situation | Result |
| --- | --- |
| Mains power returns or the battery gets low | Seen after about 10 seconds instead of up to a minute. |
| Power fails again soon after it returned | Seen only if a reading on mains power falls in between; otherwise it counts as one power cut. After that reading, readings follow once a minute again. |
| One reading fails during a power cut | The next one follows after a minute instead of 10 seconds. If mains power returns in that time, this is seen up to a minute late. |
| The start of a power cut | Still noticed up to a minute late. |
| A power cut that begins and ends between two readings on mains power, so up to a minute long | In the log if upsmon watches the UPS, see below. Otherwise not seen at all. No notification is sent in either case. The same is true for a longer one if all readings failed while it lasted. |

So the exact length of a power cut is not known, and the tab shows its
limits, for example "11 min – 13 min":

- The first value adds up the time between readings on battery that follow
  each other. Time next to a missing reading, a pause of more than 3
  minutes, a restart of the node or a changed clock is left out. This is
  an estimate and not a guaranteed minimum: a return of mains power
  between two readings on battery is not noticed.
- The second value is the time from the last reading on mains power before
  the power cut to the first one after it. It cannot have been longer.
- "Measured" means that there is only the first value: the power cut still
  lasts, the node restarted, for example because the battery ran empty, or
  there was no reading on mains power before it.

The times of the start and the end are those of the first reading on
battery and of the first one on mains power after it, by the clock of the
node at that moment. A clock that is set later does not change them.

### Short power cuts

`upsmon` asks the UPS every few seconds and writes a message to the journal
when it goes on battery and when mains power is back. After each reading
the collector looks for these messages between two readings on mains power
and adds a line for each power cut. It only reads the journal and
`/etc/nut/upsmon.conf`. NUT is not changed and nothing new runs.

This needs `nut-monitor` on this node with a `MONITOR` line for this UPS on
the NUT server of the same node. Own texts set with `NOTIFYMSG` are
recognized. If `NOTIFYFLAG` for `ONBATT` or `ONLINE` has no `SYSLOG`, or an
own text has no `%s`, short power cuts are not seen. The page says below
the totals whether they can be seen. In the JSON this is `short_cuts_seen`.

If the journal gives no answer, the collector reads the same time again after
the next reading, for about a day. If the messages are gone by then, the page
names the time for which a short power cut may be missing. In the JSON these
times are `gaps`.

What to keep in mind:

- upsmon itself asks only every few seconds (`POLLFREQ`, 5 seconds if not
  set). So it can miss a power cut of a few seconds, and its times are late
  by up to that long.
- The first value of such a line is the time between the two messages less
  `POLLFREQALERT` (5 seconds if not set), because mains power may have
  returned that long before the second message. So it can be 0. The
  second value is the time since mains power was last seen before the power
  cut. The charge is not known.
- If the end is not in the journal, for example because upsmon was
  restarted, the next reading on mains power is the end. The first value
  is 0 then, and also if upsmon was restarted or lost the UPS in between:
  nobody saw whether mains power returned for a moment.
- Messages of a battery test are not counted if the UPS reports the test
  as calibration.
- Messages that the journal no longer has cannot be read. Power cuts from
  before the update are added for as far back as the saved readings go,
  but only for a log that is new.

### Voltage, size and files

A UPS also uses its battery when mains voltage is too low or too high, so
an entry is not always a complete loss of mains power. A battery test does
not count.

The history would soon be full with a reading every 10 seconds. So the
collector keeps only about one a minute of those and always the newest
one. A reading with a change is never dropped.

The same data as JSON, as root on the node:

```sh
pvesh get /nodes/$(hostname)/toolkit/ups --device lab --report outages --output-format json
```

The log is one small private file for each UPS in
/var/lib/pve-toolkit-ups/outages. It belongs to the name of the UPS, so it
stays when another UPS is enrolled under the same name. Lines from before
that are marked "earlier enrollment" and still count in the totals. The
end of a power cut that was open at that moment is shown as "Not seen".
The log keeps the newest 10,000 power cuts.

A damaged file is never replaced by itself. The tab says that the log
cannot be read, the journal has the line "Log of power cuts of NAME not
updated", and readings are saved as before. Move the file away to start a
new log. The next reading fills it again from the saved history, so the
power cuts of about the last day come back.

## Charts of a month and a year

The tabs "30 days" and "365 days" show charge, load, time left and both
voltages. The line is the mean, the band goes from the lowest to the
highest value, so a short dip stays visible. Move the mouse over a chart
to read one point. The table below has the same values.

A point covers one hour in the first tab and 24 hours in the second one;
these 24 hours are counted in UTC. "Time with readings" tells how much of
that time is covered. A gap means that there are no readings. It is never
filled with a guess. An open tab asks for new values every 5 minutes.

The history of readings goes back about one day. For the charts the
collector keeps the lowest, the mean and the highest value of each hour in
/var/lib/pve-toolkit-ups/trends, one private file for each UPS. An update
to this version takes over the readings that are saved already. The file
keeps the newest 8,784 hours, which is a year and a day, and then stops
growing at a few megabytes. The mean is weighted by time, so the frequent
readings during a power cut do not count more than the others.

The same data as JSON, as root on the node, with `month` or `year`:

```sh
pvesh get /nodes/$(hostname)/toolkit/ups --device lab --report month --output-format json
```

The values belong to the name of the UPS and stay when another UPS is
enrolled under the same name. A damaged file is never replaced by itself:
the tab says that the values cannot be read, the journal names the UPS and
readings are saved as before. Move the file away to start again. The next
reading fills it from the saved history. An empty file counts as a new one.

## Shutdown check

The package never shuts anything down. In a power cut that is the task of
`upsmon`, a service of NUT. The tab "Shutdown" and this command check
whether it can do so on this node, and only read:

```sh
pve-toolkit-ups shutdown-check
pve-toolkit-ups shutdown-check --dry-run
```

The command runs as root and prints one JSON line. `result` is `ready` (no
problem found in the settings; a real shutdown was not tested), `attention` (something should be looked at or is not known) or
`not_ready`. Exit 0 means that the check ran, whatever the result is;
exit 1 that it failed, exit 2 wrong options. No UPS has to be enrolled, so
the check also works on nodes that watch the UPS of another system.

The same report through the API needs the privilege `Sys.Audit` on the
node:

```sh
pvesh get /nodes/$(hostname)/toolkit/ups --report shutdown --output-format json
```

| Code | Result | Meaning and next step |
| --- | --- | --- |
| `upsmon_running` | ok | upsmon runs and starts with the node. |
| `upsmon_missing` | fail | There is no `/etc/nut/upsmon.conf`. Install nut-client and set it up. |
| `upsmon_stopped` | fail | Set `MODE` in `/etc/nut/nut.conf`, then run `systemctl enable --now nut.target nut-monitor`. With `MODE=none` the service ends at once without an error. |
| `upsmon_not_at_boot` | warning | Run `systemctl enable nut.target nut-monitor`. |
| `upsmon_unknown` | unknown | The settings or the state of the service cannot be read. |
| `settings_changed` | warning | `upsmon.conf` is newer than the last start of `nut-monitor`. Run `systemctl restart nut-monitor`. A reload is not enough: upsmon then keeps the old `SHUTDOWNCMD`. |
| `no_shutdown_command` | fail | Set `SHUTDOWNCMD`. |
| `command_missing` | fail | The program in `SHUTDOWNCMD` does not exist or cannot be started. |
| `command_unverified` | warning | `SHUTDOWNCMD` is an own script or not one of the usual commands, so the check cannot tell what it does. Try it when the node may go down. |
| `command_usual` | ok | `SHUTDOWNCMD` is `shutdown -h +0`, `poweroff` or similar. It was not run. |
| `never_shuts_down` | fail | `MINSUPPLIES` is 0. Set it to 1 or more. |
| `supplies_too_few` | fail | `MINSUPPLIES` is higher than the sum of the power values of all `MONITOR` lines. upsmon ends with an error when it reads such settings. |
| `supplies_spare` | ok | More than one UPS powers this node and any one of them may fail: the others still reach `MINSUPPLIES`. |
| `supplies_all_needed` | ok | More than one UPS powers this node, but at least one of them cannot be spared: the node shuts down when that one has a low battery. If the node has two power supplies on two UPSes and runs on either, `MINSUPPLIES 1` with a power value of 1 each is usual. |
| `no_monitor` | fail | No `MONITOR` line has a power value of 1 or more. |
| `ups_not_watched` | warning | The UPS is enrolled here, but upsmon does not watch it. |
| `ups_no_answer` | fail | The NUT server does not answer for this UPS within 2 seconds. |
| `not_signed_in` | fail | upsmon is not signed in to the NUT server, usually because of a wrong user or password. |
| `sign_in_unclear` | warning | Other systems are signed in to the remote NUT server, but not the address of this node. Usually the user or password is wrong. With address translation (NAT) between them the check cannot tell; then look for `Login on UPS` in `journalctl -u nut-monitor`. |
| `role_primary`, `role_secondary` | ok | The role in `upsmon.conf` fits. `others` counts the other systems that are signed in. |
| `should_be_primary`, `should_be_secondary` | warning | The system with the NUT server of the UPS must be the primary, all others secondaries. |
| `battery_enough` | ok | See below. |
| `battery_estimate` | warning | The time is long enough but only estimated from the charge. |
| `battery_short` | fail | The battery may be empty before the shutdown is complete. |
| `battery_unknown` | unknown | The UPS does not report enough to tell. |
| `duration_ok` | ok | Longest time to shut the node down. |
| `duration_long` | fail | Longer than 30 minutes. Then systemd switches the node off at once. |
| `guests_locked` | warning | Proxmox VE does not shut down a guest with a lock, for example during a backup. |
| `guests_unknown` | unknown | Proxmox VE did not give the guests or the HA settings. |
| `ha_none`, `ha_stops` | ok | HA is not in the way. |
| `ha_restarts` | warning | Other nodes start the HA guests of this node again. This is the default. If the whole cluster depends on the UPS, choose the policy `freeze`. |
| `ha_migrates` | fail | With the policy `migrate` the shutdown waits until all HA guests have moved. |
| `ha_frozen` | fail | HA is disarmed with `freeze`: neither HA nor the node stops its guests. |

### Is the battery large enough?

upsmon starts the shutdown only when the UPS reports a low battery. So
the time that is left *then* counts, and not the time left now. The UPS
gives it as `battery.runtime.low`. Without it, it is estimated from the
charge at which the battery counts as low. Batteries often lose their last
charge faster, so this can be too optimistic and is only a warning.

It has to be longer than the time needed, which is the sum of

- the longest wait of upsmon: `POLLFREQALERT`, `HOSTSYNC` and `FINALDELAY`;
- the longest shutdown of all guests that run now. Each guest is given its
  whole "Shutdown timeout" (180 seconds if not set) and 10 seconds more.
  Guests of one start order stop together, as many as `max_workers`
  allows. HA guests follow afterwards with 60 seconds each, because HA
  ignores their own timeout;
- 60 seconds for the node itself. This is an assumption.

If the time is too short, let the driver report the low battery earlier.
For this the UPS must report the time left. In `/etc/nut/ups.conf` on the
system with the NUT server, with the needed time in seconds:

```ini
[lab]
    ignorelb
    override.battery.runtime.low = 600
```

Without `ignorelb` the second line only changes the number that is
displayed. The check notices this and does not use the number.

### What the check does not cover

- It compares settings and worst cases. It does not test a shutdown. Try
  one with `upsmon -c fsd` when the node may go down.
- The NUT server tells only the addresses of the programs that are signed
  in, not their users or roles. Another program on this node looks the
  same. The role is read from the settings. Messages of upsmon about a
  refused role or sign-in are in `journalctl -u nut-monitor`.
- Only guests that run at the moment of the check count.
- The primary does not wait until the guests of the other systems have
  stopped, only until those have started to shut down. Then it shuts
  itself down and switches the UPS off. So the others must be faster.
- When several nodes of a cluster go down, the rest may lose quorum. A
  node on which HA guests still run is then reset by the HA watchdog.
- An HA container that does not stop within 60 seconds is not ended by
  force.
- With several UPSes each one is checked as if it were the only one. The
  answers `supplies_...` tell from the settings whether one may fail. The
  check cannot see to which UPS a power supply is really connected. Two
  names of this node or of one cluster node count as one UPS. Two names of
  another system, such as its host name and its address, count as two, so
  use only one of them.
- Names of guests and settings of other systems are not part of the
  report. User names and passwords of NUT are never read into it.

## All UPSes of a cluster

In the web interface open "Datacenter", then PVE Toolkit and "Power
Management". The page shows every UPS of the cluster with its state,
charge, time left and the nodes it powers, and every node with its UPSes
and the state of upsmon. A double click or the arrow opens the page of the
node. The page only reads and refreshes itself every 30 seconds.

Each node gives its part with this command, which runs as root and prints
one JSON line:

```sh
pve-toolkit-ups summary
pve-toolkit-ups summary --dry-run
```

`devices` holds the newest saved reading of each UPS enrolled on this node.
`service` is a code of the shutdown check: `upsmon_...`, `no_monitor`,
`settings_changed`, `never_shuts_down` or `supplies_too_few`. The last one
is also given if upsmon ended because of it. `powered_by` names the UPSes that upsmon watches here and where they
are connected, with the port of the NUT server if it is not 3493, and the
`power` value of each. `minimum_supplies` is `MINSUPPLIES`, or null if the
settings cannot be read. The command asks no UPS and no other system. Exit 0 means
that the report is complete, exit 1 that it failed, exit 2 wrong options.

If several UPSes power a node, the page adds what happens when one fails:
"runs on without it by its settings" next to the node in the table of UPSes,
and "by the settings any one of them may fail" or "by the settings not every
one of them may fail" in the table of nodes. This is worked out from
`MINSUPPLIES` and the power values only. "Not confirmed now" follows if
upsmon does not run with these settings, or if a UPS has no current reading
on mains power, for example because it is off or belongs to another system. The
column "Powers nodes" ends with "not all nodes answered" while a node is offline
or has no package, because that node may use the UPS as well.

Limits:

- A node counts as powered by a UPS only if its `/etc/nut/upsmon.conf` has
  a `MONITOR` line for it with a power value of 1 or more. The page cannot
  see the cables.
- Install the package on every node. A node without it is shown as such,
  and the menu entry is there only if the node that serves the web
  interface has the package.
- You see the nodes for which you have the privilege `Sys.Audit`.
- A `MONITOR` line should name another node by its node name or its cluster
  address. With another name, or an address of a second network, the UPS
  is shown a second time as "Other system".
- A UPS on another system, for example a NAS, is listed by name only,
  because no readings of it are collected.
- The line at the top warns if a UPS has a problem or if upsmon does not run,
  does not start with a node that has a UPS, has unapplied settings, or
  has an unsuitable MINSUPPLIES value. It is green only if every node
  answered, every UPS is fine and no local service concern is reported.
- Readings are collected only from the NUT server on port 3493 of a node.
  A UPS of another port is listed by name only.
- "upsmon runs" does not mean that a shutdown would work. The tab
  "Shutdown" of the node checks that in detail.

## Battery history

Use `history demo.db --show` or `history demo.db --html` to review
battery periods and minimum charge. Only time between consecutive battery
readings counts. Calibration, missing polls and gaps over 180 seconds
interrupt a period. An isolated reading has unknown duration. This summary
does not establish mains outage duration.

## History file limits

Every history file is checked before use, both when it is read and when
a sample is added:

- The history file and its `-journal` file may each be at most 8 MiB.
  A full history needs well under 2 MiB. Writes that would grow the file
  past 8 MiB fail instead.
- The file may contain only the `samples` table and the optional
  `driver_errors` table, with their exact definitions. Any other table,
  index, view or trigger, a changed column list or a newer format number
  makes the file unreadable for the toolkit.
- The file must use the classic rollback journal. A history switched to
  WAL mode, or with `-wal` or `-shm` files next to it, is refused before
  SQLite opens it, so nothing is replayed or changed. The `-journal` file
  must be a plain file, not a link or folder, owned by the same account,
  and not readable or writable by others. It may be at most 8 MiB plus
  an allowance for page numbers, checksums and headers. This is a cap on
  what is opened, not a proof of the largest journal SQLite could write.
  A journal that breaks these rules is never deleted, so it can still be
  examined; the history stays unavailable until someone looks at it.
- After opening, the toolkit checks that the path still names the file
  it examined first. This only notices a replacement; SQLite opens the
  file by name and may already have recovered a journal at that point.
  The real protection is the private 0700 directory: only the service
  account can replace files there.
- One read or one write may use at most 2 seconds of database work.
  Waiting for another process that holds the file is limited separately.
  Slow disk access is not covered by these limits. The PVE route stops
  the helper after 6 seconds, and systemd stops a collector after 15.

Only toolkit programs may write a history. The collector, `enroll`
and the manual `history` command all take the same lock on the history
file, so two of them never write it at once; a second writer fails at
once instead of waiting.
Other programs, such as the `sqlite3` shell, must not write a history.

A file refused before SQLite opens it is left unchanged. The device list shows it only in the
count of unavailable devices.

## Scheduled observations

The package includes a systemd timer template. Installing it enables no
timer. `schedule` turns the timer of one UPS on or off:

| Command | What it does |
| --- | --- |
| `schedule --ups lab --enable` | Collect every minute, on battery every 10 seconds, now and after each reboot. |
| `schedule --ups lab --disable` | Stop collecting and do not start again. |
| `schedule --ups lab --enable --dry-run` | Only show the `systemctl` call. |

Repeating a command is safe. The result is one JSON line. It shows what
systemd reports after the change: `boot` (`enabled` or `disabled` for the
next reboot) and `timer` (`active` or `inactive` now). PASS and exit 0
mean both are as requested. FAIL and exit 1 mean at least one is not, or
that systemd did not answer (`unknown`). Only half of the change may be
done then, for example `"boot": "enabled", "timer": "inactive"`. Look at
`systemctl status pve-toolkit-ups-collect@lab.timer` and repeat the
command. Exit 2 means wrong options. A reading that is being taken while
you turn collection off is still finished and saved.
`--enable` refuses a UPS that is not enrolled or whose history is blocked,
because nothing would be saved. The reason names the command that helps.
Histories are never changed.

If no reading was saved for 3 minutes, the tab says that collection has
stopped and shows the command that turns it on again. A UPS that does not
answer is something else: the collector runs and saves a missing reading.

Each instance selects one local NUT name. Before the first collection,
enroll the device once:

```sh
usr/bin/pve-toolkit-ups enroll --ups lab
```

Enrollment creates /var/lib/pve-toolkit-ups (mode 0700) if needed and
lab.db (mode 0600), reads the UPS once and saves that reading. It also
saves a fingerprint of the maker, model and serial number the driver
reports. The fingerprint is a keyed hash with a random key per history,
so the values themselves are never stored, logged or shown. The key is
stored next to the hash, so someone who can read the file could still
test guessed serial numbers; the private folder is what protects it.
Repeated or disagreeing identity fields make enrollment fail.

Two units of the same model can only be told apart by the serial number.
If the UPS reports none, enrollment fails unless you add
`--accept-unverified`. The history then always shows the finding
`identity_unverified`, because a swapped unit of the same model would not
be noticed.

If the UPS cannot be read, nothing is enrolled; run the command again
later. Enrolling an already enrolled history fails and changes nothing.
A file left behind by an enrollment that could not read the UPS (no
owner, no samples) is completed by the next enrollment. Any history that
already holds samples is never taken over. Histories in the older format
0 have no owner: they stay readable, but `enroll`, `collect` and
`history` never write them, and check this from the file header before
SQLite opens the file. Move such a file aside and enroll the UPS to start
a new one.

The collector only writes enrolled histories of the current format. The
manual `history` command never writes an enrolled history. The collector
refuses empty, simulated, linked or mixed histories, and never starts a
driver. Both files must belong to the service account.

DEVICE_CHANGED and exit 1 mean a different UPS now answers to this name
(another fingerprint, or a usable reading missing the enrolled identity). No
sample is saved. The history is marked as blocked and stays blocked, even
if the first UPS answers again later; the view shows the finding
`device_changed`. To start a new history for the new UPS, move the old
file out of the folder, or rename it so it no longer ends in `.db`, then
enroll again. A missing reading cannot be checked and is still recorded
as unavailable. A driver that reports only `WAIT` or `STALE` without its
serial leaves a missing reading. Collection continues when it recovers.
A different serial still blocks the history, even during driver startup.

Before each NUT query the collector saves an open check, and it closes
that check in the same write that saves the result (a sample, or the
block). If the collector stops in between, for example after a power
cut, it is not known which UPS answered, and that answer is not saved.
The next regular reading checks the UPS again: the enrolled UPS lets
recording continue, a different one blocks the history. Until then the tab
says that the UPS is not confirmed and hides the current values.

You can also check the UPS at once, for example while regular collection
is turned off:

```sh
usr/bin/pve-toolkit-ups enroll --ups lab --resume
```

Resume first checks the enrollment and the sources of the saved samples.
It then reads the UPS once. A usable reading with the enrolled identity
closes the check. The next regular collection saves the next sample.
An empty answer, a driver still starting (`WAIT`) or stale data (`STALE`)
cannot confirm the owner. Retry after the driver has recovered. A different
identity, or a usable reading missing the enrolled identity, blocks the
history. A device enrolled without a serial number remains unverified.

One rare case is not noticed: a different UPS answered, the block could not
be saved, for example because the disk was full, and the enrolled UPS is
back before the next reading. The journal then only shows a failed
collection. Readings of the other UPS are never saved.

Every report states the owner separately from the readings.
`owner_state` is `confirmed` (enrolled with a serial number, no open
check), `unverified` (enrolled without a serial number), `unknown` (not
enrolled, or an older history), `changed`, `unconfirmed` or
`check_running`. `owner_ready` is true only for `confirmed`. An
unverified or unknown owner does not hide the readings; the view names
the owner state next to them.

While a history is blocked (`changed`) or its check is open, the
newest reading is not shown as current: the report sets
`current_reading_withheld: true` and `recent_sample: false`, adds the
finding `current_reading_withheld`, and the view leaves the current
values blank. The saved samples stay visible as history. An open check seen
while the collector is running is named `owner_check_running`, because
it normally closes within seconds. An open check with no collector
running is `owner_unconfirmed` until the next reading.

A dry run shows the command without opening the directory. An actual poll
returns PASS and exit 0 on success. UNAVAILABLE and exit 1 mean a missing
reading was recorded. CLOCK_BEHIND and exit 1 mean the system clock is
not later than the newest saved sample, for example after a time correction
or a wrong hardware clock at boot. The `clock` field says which:
`clock_set_back` (same boot, the wall clock was moved back),
`after_reboot` (a new boot with a clock that is behind) or `unknown`.
Nothing is saved and the existing history is not changed. Recording resumes once the clock passes that sample. A
sample saved while the clock was ahead also blocks recording until then;
the view marks such a sample as not recent. FAIL and exit 1 mean collection
failed. A busy collector does not wait or append another sample. Exit 2
indicates invalid command syntax.

### Recovering from CLOCK_BEHIND

Samples are kept in time order, so a poll with a time that is not later
than the newest saved sample is refused. This is deliberate: nothing is
rewritten and no sample is guessed. In the usual cases nothing has to
be done.

- `clock_set_back` or `after_reboot` with a clock that is only a little
  behind: fix the system time (for example, let chrony or
  systemd-timesyncd synchronize). Recording resumes by itself with the
  first poll after the newest saved sample. That sample is marked
  `clock_jump` or `reboot`, so charts and battery time are not joined
  across the change.
- The clock was far ahead when a sample was saved (a sample "from the
  future"): recording would only resume when real time reaches it. To
  start again now, keep the old file under another name and enroll
  again. The old file stays readable with the history command.

```sh
NAME=lab
systemctl stop "pve-toolkit-ups-collect@${NAME}.timer"
mv "/var/lib/pve-toolkit-ups/$NAME.db" "/var/lib/pve-toolkit-ups/$NAME.db.clock-ahead"
usr/bin/pve-toolkit-ups enroll --ups "$NAME"
systemctl start "pve-toolkit-ups-collect@${NAME}.timer"
```

Only files named NAME.db are listed as devices, so the kept file does
not appear in the node tab. A refused poll leaves the owner check
closed and the history unblocked.

Each sample also stores the boot it was taken in and the time of the
steady system clock, which does not move when the wall clock is changed.
The history then marks `reboot` when a new boot starts and `clock_jump`
when, within one boot, wall time and the steady clock moved apart by more
than 30 seconds between two samples. `clock_unknown` marks a pair where
neither can be ruled out: a sample without boot data next to any other
sample, or a steady clock that did not move forward. These values are
never shown. A sampling gap is marked when either the wall clock or the
steady clock shows more than 180 seconds between two samples. As with a
sampling gap, the charts are not joined, readings are not compared and
battery time is not added across such a mark.

Battery time between two samples of one boot is taken from the steady
clock (`observed_time_basis: "steady_clock"`), so a small wall clock
correction does not change it. Histories saved before boot data existed
(format 0) only have the wall clock. Their samples carry
`clock_known: false`, are not broken up, and their battery time is
marked as an estimate (`observed_time_basis: "wall_clock_estimate"`).

### Pre-release history format

The open-check column was added to format 1 before any release, without
a new format number. A history made by an earlier private test build is
therefore refused as an unexpected schema. It is never changed or
deleted. Keep it as it is (for example, export it with
`sqlite3 lab.db .dump`), move it out of /var/lib/pve-toolkit-ups and
enroll the UPS again to start a new history.

A disconnected driver does not prove loss of mains power.
