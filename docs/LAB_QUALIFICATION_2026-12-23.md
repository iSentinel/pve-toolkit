# Lab qualification run, 2026-12-23

Two nested Proxmox VE 9.3.1 lab nodes in one cluster with a QDevice
(pve-manager 9.3.1, kernel 7.0.14-34-pve, qemu-server 9.2.24). Both test
VMs were snapshotted first and rolled back at the end. Only the two lab
VMs were touched. Nothing was published.

Builds: `stage96bb3` at `a9b6128` with the five standard packages and
`pve-toolkit-ups` (build 1), then the UI fix of this change (build 2,
Core and Storage only differ). Both builds are reproducible.

Verdicts: PASS was run and seen. REVIEW was run and needs a decision.
NOT_RUN was not executed.

## 1. Install, native integration and PVE updates

| Case | Observed | Verdict |
| --- | --- | --- |
| Packages, units, doctor | six packages installed on both nodes, no failed unit, doctor ok | PASS |
| Patched PVE files | `index.html.tpl`, `Nodes.pm` and `VZDump/QemuServer.pm` one block each, `Qemu.pm` ten blocks; `Scan.pm` and `AnyEvent.pm` stock; same bytes on both nodes | PASS |
| `Nodes.pm` anchor | one block, placed between two `register_method` calls | PASS |
| Sockets | folders 0700 root, sockets 0600 root, no Toolkit TCP listener | PASS |
| Repeat install and two refreshes | sizes and hashes of all patched files unchanged; `pvedaemon` and `pveproxy` reloaded, not restarted | PASS |
| PVE update on one node | `qemu-server` went from 9.2.24 to 9.2.26 and `pve-manager` was reinstalled; the dpkg trigger re-applied every patch with no manual step; the patch added the same 3,777 bytes to the new `Qemu.pm` | PASS |
| Installer over an older build with the same version | APT reports "already the newest version" and installs nothing; `apt-get install --reinstall` is needed | REVIEW |

## 2. Permissions of every route

`tools/lab_acl_matrix.py` (see `tools/README.md`) read 101 routes below
`/nodes/{node}/toolkit` from the installed API classes: Core, SR-IOV,
Time Sync, Virtual NVMe and UPS. It ran on each node with six test users
(no rights, `Sys.Audit`, `Sys.Modify`, `Sys.Syslog`, `VM.Audit` on one
VM, and all of these), each by login ticket and by API token, plus two
tokens with rights smaller than their owner.

After this run the tool was changed following review: test names carry a
run ID and only recorded names are deleted, `--dry-run` changes nothing,
the evidence file is written safely, a task start needs a task ID, and
writes that accept unknown parameters are never sent.

The changed tool (commit `3e12c2e`) ran on the lab again the same day,
with packages built from that commit. Totals, the same on both nodes:
4,242 permission rows, 101 no-login rows, 42 no-CSRF rows and 36 task
rows PASS; 90 reads PASS and 16 REVIEW (as below); no FAIL, no NOT_RUN.

| Tool safety case | Observed | Verdict |
| --- | --- | --- |
| Run killed with SIGKILL during the matrix | six users and six roles of one run ID stay; the root-only record lists exactly them | PASS |
| `--dry-run` with these leftovers | warns about the unfinished run; user database, record and its time stamp unchanged | PASS |
| `--cleanup-only` | removes only the recorded names; a hand-made user and role with the same name prefix and all other accounts stay; `user.cfg` has its earlier hash | PASS |
| Second run on the same node | exit code 2, nothing changed; the first run finishes | PASS |
| Runs on both nodes at the same time | both finish with the same totals; neither removes the other's accounts | PASS |
| Evidence file over an existing 0644 file and over a link | a root-only regular file replaces it; the link target is untouched | PASS |
| After all runs | `user.cfg` and the ACL list equal the state before the runs | PASS |
| Kill between saving a name and creating the account | | NOT_RUN |

| Check | Rows per node | Verdict |
| --- | --- | --- |
| Refused identity gets 403, allowed identity passes the permission check; local, forwarded from the other node, and to the other node where no rights were granted | 4,242 | PASS |
| No login gives 401 | 101 | PASS |
| Write with a ticket but no CSRF token gives 401 | 42 | PASS |
| Real read of GET routes | 90 answer 200 | PASS |
| Real read of GET routes | 16 answer 400 or 500 | REVIEW |

The 16 rows are eight routes, each local and forwarded: four need a
parameter the tool does not send; `qa-last` reports the absent QA add-on;
three retired Virtual NVMe routes answer their HOLD text with status 500.

## 3. Native tasks started by non-root identities

Time Sync `host.inspect` and `node.inspect`, started by a `Sys.Audit`
user (ticket), its token and a token with separated rights, on each node.

| Check | Verdict |
| --- | --- |
| Task starts and returns a UPID (6 per node) | PASS |
| Task record names the right user and token | PASS |
| Task ends with `OK` | PASS |
| Owner can read the task log | PASS |
| A user without rights gets 403 for the task status | PASS |
| Killing a task worker while it runs; state changes across workers | NOT_RUN |

Sending a VM ID with a host action is refused with status 500
("Unexpected VM ID"); 400 would be the fitting status. REVIEW.

## 4. Failure and recovery

| Case | Observed | Verdict |
| --- | --- | --- |
| SR-IOV or Time Sync service stopped | its routes answer 503 "Toolkit service is not running on this node" at once; other modules answer 200; 200 after start | PASS |
| Service killed with SIGKILL | systemd restarts it (`Restart=on-failure`); 200 again after about 5 s; modes 0700 and 0600 | PASS |
| Socket file deleted | 503; 200 after a service restart | PASS |
| `pvedaemon` reload and restart, `pveproxy` restart | routes answer 200; Toolkit services keep their process IDs | PASS |
| Web service or API daemon of the other node down | forwarded call ends with 595 within 0.05 s; local routes answer 200 | PASS |
| Reboot of one node | back with quorum after 51 s, no failed unit, SR-IOV restore unit succeeded, patched files unchanged, API answers locally and forwarded both ways | PASS |
| Quorum loss, power loss during an install | | NOT_RUN |

## 5. Browser and themes

Real login form of the PVE web UI in headless Chrome 159, as an
`Administrator` user and as a `PVEAuditor` user. 58 screenshots were
reviewed.

| Case | Observed | Verdict |
| --- | --- | --- |
| Toolkit scripts and style sheets | all load with 200; no uncaught page error | PASS |
| Datacenter and node workspace, Performance, SR-IOV, Time Sync, Diagnostics, Virtual NVMe VM tab, UPS window | open and show data or their empty state | PASS |
| Storage inventory, build 1 | never opened ("Cannot read properties of null"), and left all later views blank until a page reload | FAIL, fixed |
| Storage inventory, build 2 | 28 rows for both users, light and dark; later views in the same tab are fine | PASS |
| A view that fails while it is built, build 2 | the card shows the error text; the next view opens | PASS |
| Light and dark theme | Toolkit panels use the native colours; no white panel in the dark theme, no unreadable text | PASS |
| Russian | workspace is translated; the "Power Management" button is not | REVIEW |
| Auditor, Time Sync host clock | fields greyed, apply button disabled, text names the missing right | PASS |
| Auditor, SR-IOV write buttons | look enabled; two give no feedback when pressed (the lab has no adapter); the API refuses the user with a clean 403 | REVIEW |
| Auditor, Time Sync VM tab | still loading when read | NOT_RUN |

Cause of the failure: `pve-toolkit-storage.js` runs in strict mode and
called ExtJS `callParent()`, which does not work there. The view now
calls its parent class directly, and the module card restores the ExtJS
layout state when a view fails to build.

The console message "Permissions policy violation: unload is not allowed"
comes from PVE's own ExtJS file, not from Toolkit code.

Cosmetic findings at 1600 px width, all REVIEW: the note line under the
Storage inventory grid and the last Virtual NVMe toolbar button are cut
at the right edge; SR-IOV adapter column titles are cut; the Time Sync
"Reference" tile breaks a long host name over four lines; Storage
inventory cells show changed-record marks; the Diagnostics log view shows
the refusal for a user without `Sys.Syslog` twice.

## 6. Other observations (REVIEW)

* SR-IOV and Time Sync answers are wrapped in `data` twice.
* SR-IOV `health` and Time Sync `status` take 2 to 4 seconds.

## Not covered by this run

Real UPS, real SR-IOV adapter, SAN LUNs, Virtual NVMe writes and durable
recovery, the QA add-on, quorum and power loss, and the native storage
matrix in `docs/NATIVE_ACL_QUALIFICATION.md`.

## Follow-up to the REVIEW items

Changed after the run and then checked on the lab the same day (commit
`2fab525`, results below):

* Installer: new `--reinstall` option, and a note when a selected package
  is already installed in the same version. APT compares versions only, so
  replacing a same-version rebuild stays an explicit choice.
* Time Sync task: a missing or unexpected VM ID now answers 400.
* SR-IOV: "Configure firmware / VFs" explains that an adapter must be
  selected instead of ignoring the click; two cut column titles are wider.
* Russian text for "Power Management".

| Follow-up case on the lab | Observed | Verdict |
| --- | --- | --- |
| Installer over a same-version build, no option | exit 0, note names the packages and `--reinstall`; installed bytes unchanged | PASS |
| Installer with `--reinstall` | all packages replaced; `pvedaemon` reloaded only; patched PVE files unchanged | PASS |
| `--reinstall` run killed while packages were configured, then retried without the option | the installer resumes from its receipt and installs the recorded packages; no mix of old and new files; receipt removed | PASS |
| Same, retried with the option | all new files, `dpkg --audit` clean | PASS |
| Kill while packages are unpacked; receipt that does not match | | NOT_RUN |
| Refresh twice, `pve-manager` reinstall, purge, fresh install | patches unchanged, re-applied by the trigger, stock files after purge | PASS |
| Time Sync task with an unexpected or missing VM ID, direct and through the other node | 400 with the message; 403 without rights, 401 without login or CSRF token; a valid task still runs | PASS |
| "Configure firmware / VFs" without a selection, English and Russian | message box with the hint | PASS |
| "Power Management" in Russian | translated | PASS |
| Column titles at 1600 px | "Runtime cap." readable; "FW SR-IOV" lies beyond the visible width and needs sideways scrolling | REVIEW |

New REVIEW findings from this check: several Russian column titles in the
SR-IOV adapter grid are cut, SR-IOV tab titles stay English in the Russian
UI, and the hint box shows the error icon.

Left as they are, on purpose:

* SR-IOV write buttons for a read-only user. The view takes the allowed
  actions from the service and its dialogs open read-only; the API refuses
  the user with 403. Whether "Apply safe fixes" is really enabled for such
  a user needs a lab node with an adapter.
* Retired Virtual NVMe routes keep status 500 with their HOLD text, like
  every other Virtual NVMe hold; changing three of them alone would make
  the module inconsistent.
* The remaining layout findings need a browser to check a change.
