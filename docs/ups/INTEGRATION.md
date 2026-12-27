# Power Management integration

The Core and UPS packages must be tested as a
pair. Neither has been installed. The standard and QA installer profiles
are unchanged. The optional package includes inactive systemd
templates. It provides no driver, credentials or UPS control.
It suggests nut-client because
the Debian package conflicts with apcupsd.

## Native GET

Core loads the package-owned optional-api/UPSHistory.pm when present.
The handler registers GET /nodes/{node}/toolkit/ups in the
shared Toolkit namespace. No private HTTP proxy is added.

| Parameter | Response |
| --- | --- |
| Explicit node, no device | ups-devices-v1 with local names and node |
| Explicit node and device | ups-history-v1 with at most 120 rows, node and diagnostics |
| The same with report=outages | ups-outages-v1 with the power cuts of the last 365 days, at most 500, and totals |
| The same with report=month or report=year | ups-trend-v1 with 720 points of one hour or 365 points of 24 hours: low, mean and high of five measurements and the share of time with readings |
| Explicit node and report=shutdown, no device | ups-shutdown-v1 with the answers of the shutdown check |
| Explicit node and report=summary, no device | ups-summary-v1 with the newest reading of each UPS, the state of upsmon and the UPSes that power the node |

The device list has three parts. `devices` holds the readable names.
`unavailable` counts the other histories. `states` names every history
once with `ok`, `busy` (another program is writing it), `unreadable`
(damaged, wrong format or not enrolled correctly) or `not_checked` (the
3 second listing time ran out first). No paths or error texts are sent.
The PVE route refuses a list whose states do not match the names and the
count. The browser view also accepts a list without `states` from a node
with an older package, and then shows only the count.

The native RPC context supplies the caller, including any token suffix.
The declared privilege is Sys.Audit on /nodes/{node}. The protected
handler checks the node, actor and privilege before and after a bounded
Python helper. The checks use the current RPC environment and its ACL
cache. They do not guarantee immediate detection of an external change
during one request. The helper has a six-second command timeout and a
128 KiB response limit. Client parameters cannot supply paths or hosts.
Only report=shutdown runs upsc. The reports shutdown and summary have 4
seconds. No request writes a sample. A node with an older package answers
HTTP 400 to report=summary, month and year.

A valid device name with no history on the node answers HTTP 404. The
helper reports this case with exit code 4; every other failure stays a
general HTTP 500 without details. The 404 is sent only after the second
permission check, so a caller without Sys.Audit learns nothing from it.

### Clusters where only some nodes have the package

**Requirement: in a cluster, install the same UPS package version on
every node.** Only this layout is supported. A cluster where some nodes
lack the package works only in part, as described below.

PVE looks up the route on the node that receives the request, before it
forwards the request to the node named in the path. Two limits follow:

- A node without the UPS package answers HTTP 501 for every UPS request,
  also for a node that has the package. Open the web interface on a node
  that has the package, or install the package on all nodes.
- A node with the package lists `ups` in the Toolkit index of every node,
  because the index is built from the packages of the answering node.
  A request forwarded to a node without the package then answers 501.

Nothing is damaged in either case; the request is only refused.

## Local histories

The helper searches only /var/lib/pve-toolkit-ups on the selected node.
The directory must belong to the execution account with mode 0700. Each
NAME.db must be a regular private file with mode 0600, a single link,
the same owner and source nut:NAME. Use only the Toolkit history format.
It accepts at most 16 devices and 64 directory entries. A missing directory
returns an empty list. Untrusted files or invalid records fail the query.
A simulated history cannot populate this endpoint. The package does not
create that directory. The existing history CLI writes a single sample
when explicitly invoked. No polling schedule is configured.

## Scheduled collection

The static pve-toolkit-ups-collect@.timer template targets one matching
oneshot service. The timer has an Install section for timers.target, so
`pve-toolkit-ups schedule --ups NAME --enable` can start it at boot. The
package itself enables no instance and has no startup hook. Removing the
package disables the template, which removes the boot links of all its
instances; an upgrade keeps them. The intended first poll is five seconds after
activation. Later polls are due 60 seconds after each service completion.
While the UPS runs on battery the collector itself starts
pve-toolkit-ups-battery@NAME.timer after each reading. It elapses once,
after 10 seconds, and starts the same service, so there is still one
collector per UPS. Nothing starts it again when mains power is back. It
requires the regular timer to be active and stops together with it, so
`schedule --disable` and a removal also end the frequent readings. If it
cannot be started, the next reading follows after 60 seconds as usual.
The service timeout is 15 seconds. The client timeout is five seconds.
The sandbox isolates devices, permits loopback IP traffic and makes the
system tree read-only except for private history and temporary storage.
No package script creates or changes the owner of the history directory.

Registration is separate. A trusted operator must have created NAME.db
with `pve-toolkit-ups enroll --ups NAME`. The collector locks that file
without waiting, checks every source and refuses to initialize a file.
Other devices can be polled independently. The lock coordinates
collectors. Do not schedule separate manual history writers in parallel.
The GET route remains read-only and does not require an active timer.

### Recovery after a collector stops

An unfinished owner check survives loss of the process lock. The next
regular reading compares the UPS with the enrolled one and closes the check
(owner decision, 2026-12-27). `pve-toolkit-ups enroll --ups NAME --resume`
does the same at once. A failed attempt to record a different UPS leaves the
same marker as an interrupted read. If the enrolled UPS answers again
before the next reading, that change is only visible as a failed collection
in the journal. No reading of the other UPS is saved in any case.

An interrupted check counts as a missed reading for the notifications: the
message `no-data` follows only when readings stay away for 3 minutes.

Run `python3 -B -m unittest tests.test_ups_enroll.IdentityTests` to check
recovery. One child process receives SIGKILL inside a simulated NUT query
while holding the lock on a temporary history. The test checks that the
API withholds the reading, that the next collection asks the UPS again and
that the saved samples are preserved. This exercises
process interruption only. A physical loss of power remains untested.

### One collector per UPS

Each UPS has exactly one collector and one history owner: the
pve-toolkit-ups-collect@NAME instance that writes NAME.db. Do not enable
a second collector for the same device, from this package or any other
tool, on this node or another one. The native PVE route and the node
tab are a read-only adapter: they read the history and never ask NUT
or write. A future UPS Manager may replace the collector only by taking
over this role, not by running beside it, and must read and write the
same versioned report (`ups-history-v1`). Changing that report needs a
new schema name and checks for both versions in mixed clusters.

The PVE side is a read-only projection of that report. It never opens
another collector's database or depends on its SQLite layout; a future
UPS Manager provides an adapter that produces the same versioned report.
Three things stay separate and are checked on their own:

- the contract version (`schema`), which only says how to read the
  report;
- the physical UPS identity (`owner_state`, `owner_ready`), which says
  whether the readings come from the enrolled UPS;
- control admission (`maintenance_allowed`, `shutdown_allowed`), which
  stays false in this module whatever the other two say.

## Log of power cuts

The collector updates outages/NAME.db right after it has saved a reading,
under the same lock. It is a file of its own, so the format of the
histories does not change and existing ones stay in use. One transaction
adds all saved readings that the log does not contain yet and notes the
newest of them. An interrupted or failed update is therefore made up for
by the next run, and a repeated one changes nothing. A failure never
affects the reading; it is one line in the journal.

Readings are samples, so the log gives limits and no exact length:

- min_seconds adds up the steady clock time between samples in a row that
  are both readings on battery, of one boot, at most 180 seconds apart on
  both clocks and without a clock change of more than 30 seconds. This rule
  is `ups_timeline.interval()`; the history and the charts use it too. A missing reading is a
  sample too and breaks the row. This is a sampled estimate and not a
  guaranteed minimum, because a return of mains power between two such
  readings is not noticed. The browser says so and calls it "measured"
  when there is no upper limit.
- max_seconds is the steady clock time from the last reading on mains
  power before to the first one after the power cut. Missing readings and
  changes of the wall clock do not affect it. It is null while the power
  cut lasts and when one of these readings is missing or is from another
  boot.

Totals add up both; their upper limit is null if one line has none. Lines
dated in the future by a wrong clock are listed but not in the totals.

A history refuses a sample that is not newer than its last one, and the
log takes only samples newer than the last one it contains. So nothing is
added twice. A new enrollment starts a new series of samples: the log goes
on under the same name, and earlier lines carry earlier_enrollment. An
open line stays without an end, which the browser shows as "Not seen". So
a new enrollment after a wrong clock never gives an end before its start.

Short power cuts come from upsmon. After a reading, `ups_journal` reads the
journal of `nut-monitor.service` for the time between two readings on mains
power that follow each other, and `short_cuts()` turns the messages ONBATT
and ONLINE into lines. This happens in the same transaction, so a repeated
update adds nothing twice. A pair with a reading on battery in between is
left out, because that reading already made a line. The messages are
ordered by time. A repeated ONBATT starts nothing new, an ONLINE without a
start is ignored, and CAL takes the start back. min_seconds is the steady
time between the two messages less `POLLFREQALERT`. It is 0 if upsmon did not report the end,
and time before a restart of upsmon (another `_SYSTEMD_INVOCATION_ID`) or
before COMMBAD or NOCOMM does not count. max_seconds is the steady time from
the last sign of mains power to the end, or null after a restart of the node
in between. Messages of the last second before a reading belong to the next
pair of readings, so the journal is read from one second before the first.
The report field `short_cuts_seen` says whether the settings of upsmon
allow all this at the moment.

If the journal gives no answer within 3 seconds, only the readings count and
the journal has one warning. The time without messages is saved in the table
`unread` and read again after the next reading, also after a restart of the
node. A power cut with the same enrollment and start is not added twice. An
answer with 5000 lines is not complete: the newest part is used, and the
earlier part is read next time. If not even the messages between two
readings fit, what came before the newest 5000 is lost. A time is lost for good (`lost`) if the
journal keeps nothing from it, if the readings around it have left the
history (about a day), or after a new enrollment. The report lists all of
this as `gaps`, and the browser names the newest three. Readings on battery
do not depend on any of it. A log of the first format gets the new table
with the next reading.

These facts were checked with upsmon 2.8.1 on a PVE 9.3.1 node with a
simulated UPS (2026-12-26): a message goes to the journal once, comes up to
POLLFREQ seconds late, `OB CAL` gives ONBATT and CAL together, and a restart
of upsmon on battery repeats ONBATT.

The report is limited to one year when it is read. The file is limited by
number, 10,000 lines, and not by age, so a wrong clock cannot delete the
log.

The rules for the start and the end of a power cut are the same function
for the log, the frequent readings and the notifications.

## Values for the charts

`ups_trends` updates trends/NAME.db after each reading, like the log of
power cuts and independent of it: if one fails, the other one still goes
on. Readings are only thinned out after both have taken them over. The
table has one row for each hour and measurement with the lowest and the
highest value, the sum of value times seconds, and the seconds. So the
mean over any number of hours is exact and no mean of means.

A reading stands for the steady time since the sample before it, or for one
second after a gap, a restart or a changed clock. Hours without a reading
have no row and give null. The file is limited by number, 8,784 hours for
each measurement, and not by age. It has no format in common with the
histories, whose format stays the same.

## Shutdown check

`pve_toolkit_ups.ups_shutdown` runs on request only, from the GET route or
the command line. It writes nothing and changes no setting. The README of
the package explains every answer. It reads from three places:

- `/etc/nut/upsmon.conf` and the state of `nut-monitor.service` and
  `nut.target`. The file is split into words like in NUT 2.8.1. User and
  password are dropped at once and never logged.
- The NUT servers that this file names, with `upsc` and `upsc -c`. These
  can be other systems, so this is the only request that may use the
  network. Only root can change the file. All servers are asked at the same time and have
  2 seconds.
- `UPSShutdownFacts.pm`, which asks the PVE modules for the cluster
  files, HA and guests. The route calls it inside the API worker, where
  these modules are loaded already; the command line starts it through
  `shutdown-facts`. It returns numbers, not names, and the report gives only counts, because a caller with `Sys.Audit` on the node
  may lack the right to see its guests.

`upsc -c` lists the addresses of the programs that have logged in, which
needs a right password. The address of this node has to be among them. This
is strong evidence but no proof for the settings that were read: the list
has no users or roles, so another program on this node looks the same.
upsmon keeps the settings it has read. The check compares the time of the
file with the last start of the service and warns if the file is newer. It
also warns after a reload, because upsmon 2.8.1 then keeps the old
`SHUTDOWNCMD`.

These facts were read from the sources installed on a PVE 9.3.1 node
(2026-12-24) and have to be checked again for a new release:

| Fact | Source |
| --- | --- |
| Guests without an order stop first, then from the highest order down; 180 s without `down`; `max_workers`, else CPUs - 1, at most 8 | `stopall` in PVE/API2/Nodes.pm |
| Guests of HA are left to HA, except while it is disarmed with `ignore` | PVE/HA/Config.pm, `vm_is_ha_managed` |
| Only `PVE::HA::Env::PVE2` makes the HA resource types known; without it `resources.cfg` looks empty | PVE/HA/Env/PVE2.pm |
| HA gives each guest 60 s and ignores `down`; `max_workers`, else 4 | PVE/HA/Resources/PVEVM.pm and PVECT.pm, PVE/HA/Env/PVE2.pm |
| HA stops its guests after all others | order of pve-guests and pve-ha-lrm |
| While HA is disarmed the LRM ends without stopping guests | PVE/HA/LRM.pm |
| The power is cut after 30 minutes | `JobTimeoutSec` of poweroff.target |

A change there makes the time wrong but breaks nothing. If a module or a
function is gone, the answer is `guests_unknown`.

A pvedaemon worker handles one request at a time. It closes connections on
which nothing was read for 5 seconds, also when it was busy itself, and
pveproxy then answers "596 Broken pipe" to a request that waited there. The
first version of the check needed 2 to 5 seconds because it loaded all PVE
modules again, and one answer was lost in the lab. So the route now has a
limit of 4 seconds, and an open tab repeats the check only every 5 minutes.

Measured on two lab nodes at bd85cef: 0.55 seconds for one check (median),
and no lost request with 4 or 8 checks at once. With 16 at once 2 of 1600
got error 596, and on an overloaded host some got error 500 because of the
limit.

## Page of the Datacenter

The page asks every online node for `report=summary`, at most a few at the
same time, and puts the answers together in the browser. No node asks
another one. `pve_toolkit_ups.ups_summary` reads only local files and the
state of `nut-monitor.service` and `nut.target`. The shutdown check is not
part of it, because that check may wait 2 seconds for a NUT server.

The short report also carries local shutdown findings when the running
service has older settings, MINSUPPLIES is zero or the configured power
sum is insufficient. A known powered node with unreadable upsmon state
requires attention in Overview. These checks do not verify NUT sign-in,
battery endurance or guest shutdown: the detailed Shutdown tab is still
required. The schema and read-only privilege are unchanged.

The browser rejects repeated device names and repeated power sources.
After a refused or malformed summary, Overview discards that node's
cached readings. Losing the module inventory also clears them. If requests
overlap, only the most recent request for that node can update the cache.
An earlier reply cannot restore a discarded reading or clear a newer one.
The same rule applies to the single retry while the collector is busy.

`minimum_supplies` and the `power` of each source were added on 2026-12-26.
Both are optional in the browser: an older package on another node leaves
out only the hint whether a UPS may fail. The browser works the hint out
from the configured values and says "by the settings". It adds "not confirmed
now" if upsmon does not run with these settings, or if a UPS has no current
reading on mains power. It never guesses how the cables are connected.

- A UPS is known by its name, the node it is connected to and the port of
  the NUT server. Saved readings always belong to port 3493. The host in
  a `MONITOR` line is compared with the names and addresses of the nodes
  in `/etc/pve/.members`. Names are not looked up in the DNS.
- An open page asks again every 30 seconds, but not while the browser tab
  is hidden. Readings expire after 180 seconds like in the node tab.
- A reading that is being checked by the collector at this moment does not
  replace the one before.
- The menu entry needs `Sys.Audit` on `/`, like the other Toolkit pages of
  the Datacenter, and the package on the node that serves the page. Each
  node checks `Sys.Audit` for its own part again.
- HTTP 501, 403 and 400 are shown as a missing package, a missing
  permission and an older package. Every other failure is "no usable
  answer".
- The node that serves the page has to know the route. If its package is
  removed while the page is open, all nodes are shown as without a package.
- Core and the UPS package of a node belong together. A newer Core shows no
  menu entry for an older UPS package.

Measured on two lab nodes at c256e67 (2026-12-24): 0.4 to 0.5 seconds for
one summary (median), at most 0.8. With 8 at once for a minute on each node
no request was lost; the longest took 1.3 seconds. An open page made no
measurable difference to the load.

## Notifications

The collector unit starts pve-toolkit-ups-notify@NAME.service in
ExecStopPost, so after every reading, also after a missing one. The
notifier reads the history through the same bounded reader as the
GET route, compares it with /var/lib/pve-toolkit-ups/alerts/NAME.json and
hands each change to a small Perl program that calls
`PVE::Notify::notify`. It never asks NUT and never writes a history. The
state is saved after each accepted message. This is not exactly one
message per change: if the node or the program stops between the two
steps, the message is repeated, and a change that is over before the next
reading, or before a refused message is tried again, is never sent. A lock
file per UPS keeps two runs from sending the same change.

Reviewed on the installed libpve-notify-perl 9.1.18 and pve-notify-worker
1.2.1 of a PVE 9.3.1 lab node (2026-12-24):

- PVE::Notify writes one file into
  /var/lib/pve-manager/notifications/queue. The root service
  pve-notify-worker reads the PVE settings and delivers the message. The
  sender therefore needs that folder only: no network, no capabilities
  and no access to notification passwords. The unit is limited to that.
- Three template files with the package's own name lie next to those of
  pve-manager and pve-ha-manager in
  /usr/share/pve-manager/templates/default. No PVE file is changed, so
  PVE updates do not affect them.
- `PVE::Notify::common_template_data` is not used. It looks up the domain
  name of the node and stops if that fails, which is likely during a
  power cut. Templates of this package get the node name only.
- The types offered for "Exact" rules in the web interface are a fixed
  list in PVE/API2/Cluster/Notifications.pm. The type `pve-toolkit-ups`
  is not in it and the list is not patched; a "Regex"
  rule needs no entry there. The dialog offers no rules for `ups` and
  `event`; `pvesh` and the API accept them.

Removal waits for a running notifier like for a running reading, and
stops it after the collectors because their end starts it. The templates
are read at delivery, not when a message is queued, so removal also waits
up to 15 seconds while the queue holds a message of this package. After
that it goes on and reports on standard error that the message is lost: a
stopped PVE service must not block a removal.

## Node overview

Core adds the Power Management entry to the node menu only when the node
reports the configured UPS package, its runtime assets and the registered
GET handler. The menu is built before that answer arrives, so Core adds
the entry afterwards with `insertNodes`, the function of
`PVE.panel.Config` that PVE uses for its own late entries. If a later PVE
release drops that function, the entry stays away and nothing else
changes. No further PVE file is patched. A node that is known to have the
package gets its entry at once, and Core asks again in the background. So
after a removal an open page keeps the entry until the node is opened the
second time or the page is reloaded. Opening the tab checks the
package once more.

The selected node reports a SHA-256 digest of its UPS JavaScript file.
Missing, empty, redirected or oversized files (over 256 KiB) prevent
readiness. The browser requests the file from the web node with that
digest in the cache key and the script integrity attribute. A matching
version string alone cannot identify the file across private rebuilds.

One page can use one verified UPS build. A missing or mismatched file
blocks the view before it can request any UPS history. If the browser
already loaded another build, check both packages and reload the page
after aligning them. This detects inconsistent deployment. It does not
establish the origin of a package or grant any API rights.

The device picker refreshes inventory before requesting history. It clears
old content on refresh and rejects late responses. When a selected device
disappears, the user must select another device. A recent poll with no
data shows the driver condition, blank current values and historical
charts. 180 seconds after the last poll, or when the node no longer
calls the reading recent, the tab switches to history only: charts
and tables of the same node and device stay, every current value is
blank and the status says "History only". A report for another node or
device, or with a newest sample in the future, clears the tab. The
poll time cannot establish driver freshness.

A newer node sends `owner_state`, `owner_ready` and
`current_reading_withheld` together, and the tab accepts them only
as one coherent set: `owner_ready` exactly for `confirmed`, withheld
exactly for `changed`, `unconfirmed` and `check_running`, and a withheld
reading never marked recent. A report from an older node sends none of
them. Any other mix is refused and nothing is shown.
The tab repeats both requests every 20 seconds and keeps the shown report
until the next one has arrived. A refused or invalid answer clears it at
once, and a report that is not replaced still becomes history only after
180 seconds. A `check_running` answer does not replace a shown report,
because the collector opens such a check for a moment before every
reading. Closing the tab stops the requests and clears the data.

## Offline checks

GitHub Actions runs all offline UPS suites and reports counts for the
checkout SHA. The route fixture runs inside test_ups_api. Native ACL and
registration require trusted extracted PVE libraries as described below.
The package test builds and extracts a temporary DEB without installing it.

To reproduce the offline run with Python 3.13, pytest 8.4.2, Loguru 0.7.3,
Perl, dpkg-deb, systemctl and Node.js, run from the checkout root.

```sh
PYTHONPATH=.:tools python -B -m pytest -p no:cacheprovider -q -rs tests/test_ups_*.py
node --test tests/ups_*_test.js
```

For a focused API and route check use the Python development environment.

```sh
python3 -B -m unittest tests.test_ups_api tests.test_ups_reader
perl -T tests/ups_route.pl
```

The contract check feeds hand-written `ups-history-v1` reports, as an
independent collector would send them, through the browser adapter and
the static report. The cases in tests/fixtures/ups_contract_v1.json
cover unknown and unverified owners, a changed UPS, stale data, a driver
that stopped answering, a clock gap, an incompatible report version and
a node with no or unreadable histories. The Python part also checks
that this module sends exactly the fields the fixture uses.

```sh
node --test tests/ups_contract_ui_test.js
python3 -B -m unittest tests.test_ups_contract
```

The default Perl check uses test doubles. For the native registration
check, point PVE_UPS_TEST_PERL at a trusted extracted usr/share/perl5 tree
with the required Perl modules and their dependencies.

```sh
PVE_UPS_TEST_PERL=/path/to/usr/share/perl5 python3 -B -m unittest tests.test_ups_api
```

The native run used libpve-common-perl 9.2.9 with PVE::RESTHandler,
PVE::JSONSchema and PVE::Cmd. Routing, RPC permission behavior and the
asset directory were reviewed against pve-manager 9.3.1 and
libpve-access-control 9.2.4. The fixture substitutes the caller, node,
history directory and module search path. It invokes the real Python
reader on disposable SQLite data. No ticket, identity store, PVE proxy
or running cluster is involved. See [browser checks](BROWSER.md).

## Native ACL evaluation with synthetic users

The same PVE_UPS_TEST_PERL setting runs tests/ups_acl.pl. The fixture
loads the native RPC environment, access control parser and permission
checks. It supplies temporary user.cfg files through init_request, replaces
cluster access, login providers, worker dependencies, the local node and
the history command, and runs no authentication. Fifteen scenarios exercise
both the declared route ACL and direct GET. They cover group propagation,
NoAccess, a different node, a different privilege, restricted and shared
tokens, unknown tokens and revocation between requests. A denial must be
HTTP 403 at both checks and must never invoke the history command.

## Remaining acceptance

Installation on lab nodes is authorized; a physical UPS is not needed
for it.

Done on two PVE 9.3 lab nodes without a physical UPS (2026-12-18 and
2026-12-23): absence, installation on one node only, installation on
both nodes, upgrade, PVE package replacement, removal, purge and
rollback. Authenticated non-root access, restricted API tokens,
wrong-node denial, revocation across requests and an unknown device
name gave the expected 200, 403, 404 and 401, also through the other
node. The histories in these runs came from the built-in simulation.

The node tab was checked on the same nodes on 2026-12-23 at commit
a2f2561 with two simulated NUT devices: scheduling, reinstall, reboot,
menu entry, navigation, automatic refresh, a revoked permission,
different builds on the two nodes and a stopped timer passed. Removal
during a reading left failed units and an interrupted check behind. That
was fixed, and removal during a reading, an interrupted check, the menu
entry after a removal and an upgrade passed at commit 2a1d993.

The notifications were checked on both nodes on 2026-12-24 at commit
069f860 with simulated devices and a local mail sink: every event and its
end, delivery from each node, regex and inverted rules, an interrupted
reading, two runs at once, reinstall, and removal during a reading, right
after a message and with a stopped pve-notify-worker.

Still open:

- Notification rules in the web dialog after a real sign-in.
- The 20 second limit of the removal: the readings on the lab ended
  earlier.
- `dpkg --auto-deconfigure`, the tab's own answer to HTTP 403 while the
  node stays visible, and HTTP 501 from a node without the package.
- Physical UPS ownership and USB disconnect testing.

## Shared integration and updates

UPS owns its Perl module and browser asset. It never patches a PVE file.
Its dpkg declaration requests the existing pve-toolkit-pve-refresh trigger.
Core also watches index.html.tpl and Nodes.pm for replacement by PVE.
The Core loader checks the optional module at runtime. Removing UPS leaves
the shared Core integration in place for the other modules. Removing Core
must remove its own markers from the current upstream files.

Core registers the Toolkit path in the Nodeinfo package of Nodes.pm.
The UI adapter requires one complete bootstrap line. Unknown layouts
stop the update.

For an offline check, provide trusted extracted package trees. Set
PVE_UPS_TEST_PERL to the shared usr/share/perl5 directory containing
libpve-common-perl, libpve-access-control and the Perl dependencies.
Extract pve-manager into the same tree for the UI template.

```sh
python3 -B -m unittest tests.test_ups_integration tests.test_ups_api
```

The test modifies disposable copies of the template and Nodes.pm. It
repeats the update, simulates an upstream replacement and checks removal
twice. The tests load Toolkit with the native REST handler, with and
without UPS. The device is a query parameter on a fixed path. External
commands are stubbed. These checks do not run dpkg transactions.
