# PVE Toolkit UPS

Private prototype. Package installation, removal and publication are held.
The executable is intended for checks in an extracted private archive.
It starts no service and never controls a UPS. The matching Core
build supports an optional node overview window and native GET handler.
The handler reads private local history only. No background collector
is configured. Native PVE qualification is pending.

Use the following commands from the extracted archive root in an environment
with Python 3.11 or later and Loguru.

```sh
usr/bin/pve-toolkit-ups --help
usr/bin/pve-toolkit-ups observe --simulate low
usr/bin/pve-toolkit-ups inventory --dry-run
usr/bin/pve-toolkit-ups collect --ups lab --dry-run
usr/bin/pve-toolkit-ups history demo.db --simulate online
usr/bin/pve-toolkit-ups history demo.db --show
usr/bin/pve-toolkit-ups history demo.db --html > report.html
```

Live observation requires an existing /usr/bin/upsc and local NUT server.
Check the existing driver before considering any configuration change.
Do not start multiple drivers for the same device. Use a private directory
and one history file per device. PASS describes the observation only.
A recent poll does not prove a fresh reading from the physical UPS.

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

Only toolkit programs may write a history, and they cooperate through
SQLite locks. The collector also takes its own lock, so two timer runs
never write at once. The manual `history` command does not take that
lock: do not run it against a file that a collector timer is using.
Other programs, such as the `sqlite3` shell, must not write a history.

A file refused before SQLite opens it is left unchanged. The device list shows it only in the
count of unavailable devices.

## Scheduled observations

The archive includes inactive systemd templates. No schedule is enabled.
Keep them inactive during private review. Static checks and isolated
collector tests are possible without installing or starting any unit.

Each instance selects one local NUT name. The collector needs an existing
/var/lib/pve-toolkit-ups/NAME.db created by an explicit history observation
for that same NUT device. The directory must have mode 0700 and the file
must have mode 0600. Both must belong to the service account. The collector
refuses empty, simulated, linked or mixed histories. It never starts a driver.

A dry run shows the command without opening the directory. An actual poll
returns PASS and exit 0 on success. UNAVAILABLE and exit 1 mean a missing
reading was recorded. CLOCK_BEHIND and exit 1 mean the system clock is
not later than the newest saved sample, for example after a time correction
or a wrong hardware clock at boot. Nothing is saved and the existing history
is not changed. Recording resumes once the clock passes that sample. A
sample saved while the clock was ahead also blocks recording until then;
the view marks such a sample as not recent. FAIL and exit 1 mean collection
failed. A busy collector does not wait or append another sample. Exit 2 indicates invalid
command syntax. A disconnected driver does not prove loss of mains power.
