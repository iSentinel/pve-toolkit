# Native PVE API integration

Status: tested on a nested two-node PVE 9.3.1 lab (see the lab results
below). Version 0.1.0 is not qualified for production use.

## Why

Proxmox VE has no official extension point for the web UI or the API. The
older design patched four PVE files and ran two extra HTTPS listeners
(SR-IOV on port 9876, Time Sync on port 9877). Those listeners checked PVE
tickets and CSRF tokens with their own code, and a Perl hook in
`APIServer/AnyEvent.pm` forwarded browser requests to them.

The new design keeps the PVE footprint as small as possible and lets PVE do
all security work.

## What is patched in PVE files

| PVE file | Change | Why it is still needed |
| --- | --- | --- |
| `/usr/share/pve-manager/index.html.tpl` | `<script>` and `<link>` tags | Loads the Toolkit UI. No native alternative. |
| `/usr/share/perl5/PVE/API2/Nodes.pm` | one block that registers `/nodes/{node}/toolkit` | Same mechanism PVE uses for its own children (`hardware`, `disks`). No native alternative. |
| `/usr/share/perl5/PVE/API2/Qemu.pm` | pre-start hook and nine operation guards | **Known risk, kept on purpose.** PVE hookscripts cannot refuse migration, snapshot, clone and similar actions before they start. |
| `/usr/share/perl5/PVE/VZDump/QemuServer.pm` | one backup guard at the start of `prepare()` | **Known risk, kept on purpose.** vzdump saves only the disks in the VM config, so a backup of a Virtual NVMe VM would silently miss that disk. A vzdump hook script can be replaced per job or by `--script`; the guard cannot. |

`Storage/Scan.pm` and `APIServer/AnyEvent.pm` are no longer patched. On
upgrade, `integration.py install` removes the old blocks from them. Both
files stay in the rollback snapshot so that an upgrade can still be undone.

Old releases also left one extra empty line at the end of `Scan.pm` on every
install. Those lines are removed only when the result has exactly the
checksum that dpkg recorded for the original file
(`/var/lib/dpkg/info/libpve-storage-perl.md5sums`). If that checksum is
missing or does not match, only the old block is removed and a warning
suggests `dpkg --verify libpve-storage-perl`.

The Nodes.pm block is wrapped in `eval`. A broken Toolkit module only prints
a warning; `pvedaemon` and the rest of the PVE API keep working. The block
goes before the first `__PACKAGE__->register_method(` line of the
`PVE::API2::Nodes::Nodeinfo` package. The search stops at the next `package`
line, so the block can never end up in another package.

## Proxmox VE updates

Toolkit must keep working across every PVE update, and its patches must
never make a PVE file grow.

* **No growth.** Every block sits between fixed begin and end markers.
  Install first removes any existing block, then inserts it once, so a
  second install gives exactly the same bytes. Removal gives back the stock
  bytes. A write that would grow a file by more than 1 MiB, or past the size
  limit of that file, is refused before anything is written.
* **Re-applied after updates.** `pve-toolkit-core/DEBIAN/triggers` watches
  all three patched files. When `pve-manager` or `qemu-server` replaces one
  of them, dpkg runs the Core `postinst` with `triggered`, which re-applies
  the patch. It then activates PVE's own `pve-api-updates` trigger, so
  `pve-manager` reloads `pvedaemon` and `pveproxy` at the end of the same
  dpkg run and the restored patch is live.
* **Rollback by hand.** `python3 /usr/share/pve-toolkit/integration.py
  rollback` puts back the copies saved before the last change. It does not
  restart services; it prints the command that loads the restored files:
  `systemctl reload-or-restart pvedaemon pveproxy`. After two installs in
  a row the newest saved copy is already patched, so this rollback changes
  nothing visible.
* **Unknown layout.** If an update changes a file so that the anchor is no
  longer found, nothing is written and the refresh fails with a clear
  message; the stock file stays intact.

`tests/test_integration_idempotence.py` checks all of this with synthetic
copies of the three files: repeated install, install after a simulated
package update, removal, legacy cleanup, growth limits and trigger coverage.

### Update matrix

The GitHub check "PVE update matrix" runs every day and for changes of Core.
It uses the signed packages of the public Proxmox repository, `pve-test`
included, so a PVE version that breaks a patch shows up early.

| Job | What it does | Result on 2026-12-26 |
| --- | --- | --- |
| `files` | unpacks the patched files of every version and walks from the oldest to the newest: placement, repeated install, removal | 60 steps PASS: pve-manager 9.2.x to 9.3.1, qemu-server 9.2.0 to 9.2.26 |
| `dpkg` | installs PVE and Core in a container and updates PVE with APT: dpkg trigger, Perl check with the real PVE modules, removal | 6 steps PASS: pve-manager 9.3.1, qemu-server 9.2.23 to 9.2.26 |

Limits: Core supports pve-manager 9.3 and newer; the 9.2 versions only show
how the files change. The repository has a single 9.3 version so far, so an
update between two 9.3 versions of pve-manager is NOT_RUN; the `dpkg` job
replaces its files with the same version instead. No service or VM runs in
the container. The tools are described in `tools/README.md`.

`pve-toolkit-pve-refresh` applies the patches (`integration.py install`)
and then queues the reload of `pvedaemon` and `pveproxy`. `--no-restart`
only applies the patches, `--dry-run` checks them (`integration.py verify`)
and `--status` prints the last result.

## How a request travels

```
browser or API token
  -> pveproxy -> pvedaemon            (ticket, CSRF, TFA, token, ACL checks)
  -> PVE::API2::PVEToolkit::*          (Perl, "proxyto => 'node'")
  -> /run/pve-toolkit-<name>d/api.sock (Unix socket, root only, mode 0600)
  -> pve_toolkit_<name> service        (Python, receives the checked user id)
```

* All URLs live below `/nodes/{node}/toolkit/`, so they appear in `pvesh`,
  the API viewer and API token permissions like any native PVE method.
* PVE forwards each call to the node that owns it (`proxyto => 'node'`).
  The old peer proxies, peer certificate pinning and cross-node HTTP code
  are gone.
* The services keep their own fine-grained checks (`authorize`,
  `authorize_vm`) as a second line of defence. Two short read-only reports,
  `sriov/attention` and `timesync/host`, rely on the native check alone: the
  overview asks for them every 30 seconds, and the second check starts
  `pvesh`, which costs about two seconds of CPU time.

### Socket protocol

One JSON line each way, one request per connection:

```
request:  {"method": "GET", "path": "/api/nodes/n1/v1/status", "body": {}, "userid": "root@pam"}
response: {"status": 200, "payload": {"data": ...}}
```

The service refuses callers that are not root (checked with `SO_PEERCRED`)
and requests larger than 1 MiB. A service error keeps its HTTP status in the
native API answer. If the service is not running the API answers 503.

Code: `PVE/PVEToolkit/Bridge.pm` (Perl client and route registration) and
`pve_toolkit_bridge.py` (Python server), both in Core.

### Many requests at once

`pvedaemon` has three workers. A worker handles one call at a time and does
not look at its other connections meanwhile. It accepts all waiting
connections at once, handles the ones whose request has arrived, one after
the other, and then closes every connection on which nothing was read for 5
seconds. So a request that arrives a moment after its connection is lost
when the calls before it take longer than that. `pveproxy` reports this as
error 596. The request can belong to any page of PVE, not only to Toolkit.
This explains the 2 of 1600 requests lost in the lab with 16 shutdown checks
at once.

`limited()` in `PVE/PVEToolkit/Bridge.pm` therefore limits how long Toolkit
calls that waited together may take: 4.5 seconds in total. The first call
always runs. A later one is answered with HTTP 503 ("busy, nothing was
started, try again") if it would probably take longer than what is left. As
soon as the worker looks at its connections again, the count starts anew.

- It covers all SR-IOV, Time Sync and Virtual NVMe routes and all protected
  routes of the class `PVE::API2::PVEToolkit`, which includes the UPS route.
- Nothing is stored or shared between users, and every call that runs has
  passed the permission check of PVE as before.
- A single call longer than 5 seconds, or calls of PVE itself, can still
  delay a worker too long. The limit cannot prevent that.
- The Toolkit pages repeat a refused call by themselves, up to two times
  after 1 to 3 seconds. This is safe for every call, because a refused one
  was never started. Other errors are not repeated.
- All views that are open in one browser tab share one queue for each node
  (`nodeRequest()` in `ui/core/20-requests.js`): at most four reads run at
  the same time and the others wait. Changes and cancellations do not wait. Several
  browser tabs or users do not know of each other; the limit on the node
  covers them.
- An answer that is not JSON, for example the sign-in page of a proxy, is
  shown as an invalid server response 5 seconds after the time limit of the
  call. PVE itself reports nothing in this case.
- No PVE file is patched for this. A script that calls the API should wait
  for a few seconds after a 503 and repeat the request.

Measured with the web server of libpve-http-server-perl 6.0.7 in a local
container, not on a node (2026-12-26, three workers, 40 seconds each;
`tools/api_load_check.py`):

| Clients | One call | Without the limit | With the limit |
| --- | --- | --- | --- |
| 8 | 0.55 s | 224 answered, 0 lost | 224 answered, 0 refused, 0 lost |
| 16 | 0.55 s | 232 answered, 2 lost | 229 answered, 11 refused, 0 lost |
| 32 | 0.55 s | 247 answered, 4 lost | 241 answered, 74 refused, 0 lost |
| 8 | 2 s | 63 answered, 2 lost | 63 answered, 11 refused, 0 lost |
| 16 | 2 s | 69 answered, 5 lost | 66 answered, 50 refused, 0 lost |

Measured on two PVE 9.3 lab nodes with the UPS shutdown check, a simulated
UPS and a new connection for each request (2026-12-26). "Before" is commit
80a363f, "after" is 2640a97:

| Build | Node | At once | Requests | Answered | Refused | Lost | Median | Longest |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| before | A | 16 | 1600 | 1600 | 0 | 0 | 2.23 s | 7.04 s |
| after | A | 16 | 1600 | 1593 | 7 | 0 | 2.27 s | 5.70 s |
| after | B | 16 | 1600 | 1599 | 1 | 0 | 1.71 s | 5.68 s |
| after | A | 32 | 400 | 391 | 9 | 0 | 3.93 s | 8.35 s |
| after | A | 8 | 400 | 400 | 0 | 0 | 1.31 s | 3.78 s |
| after | A, asked for B | 16 | 400 | 399 | 1 | 0 | 1.80 s | 5.23 s |

- The older build lost nothing in this run either. So the lab shows that no
  request is lost with the limit, but not that the limit made the difference.
  Only the container runs above show that.
- A test client that repeated refused calls got an answer to all 1600 calls;
  17 had to be sent again. The repeat in the browser pages was not part of
  the lab run.
- 17056 short requests to PVE itself ran next to the "after" runs. All were
  answered.
- NOT_RUN: an overloaded host, and "before" on node B.

Commit 5811805 with the shared queue and the Virtual NVMe limit on node A of
the same lab (2026-12-26):

- 1200 reads of a Virtual NVMe layout with 16 and 32 at once: all answered,
  none lost. None was refused either, so the limit of these routes was not
  reached there. A unit test shows that every route has it.
- Six views in one browser tab, opened quickly one after the other: at most 4
  reads at once, before the change 6. All views loaded.
- NOT_RUN: the message for an answer that is not JSON was added after this
  run and has only offline tests.

## API layout

| Path | Class | Package |
| --- | --- | --- |
| `/nodes/{node}/toolkit` | `PVE::API2::PVEToolkit` | Core |
| `/nodes/{node}/toolkit/sriov/...` | `PVE::API2::PVEToolkit::SRIOV` | SR-IOV |
| `/nodes/{node}/toolkit/timesync/...` | `PVE::API2::PVEToolkit::TimeSync` | Time Sync |
| `/nodes/{node}/toolkit/virtual-nvme/...` | `PVE::API2::VirtualNVMe` | Virtual NVMe |
| `/nodes/{node}/toolkit/storage-paths` | `PVE::API2::PVEToolkit::StoragePaths` | Storage |

Optional classes are attached only when their package is installed.

Access levels used by the SR-IOV and Time Sync route tables:

| Level | Native check |
| --- | --- |
| `node-read` | `Sys.Audit` or `Sys.Modify` on `/nodes/{node}` |
| `node-write` | `Sys.Modify` on `/nodes/{node}` |
| `vm-audit` | `node-read` and `VM.Audit` on `/vms/{vmid}` |
| `vm-read` | `node-read` and `VM.Audit` or `VM.Config.HWType` on `/vms/{vmid}` |
| `vm-write` | `node-write` and `VM.Config.HWType` on `/vms/{vmid}` |

Core endpoints lost their `pve-toolkit-` prefix, for example
`/nodes/{node}/scan/pve-toolkit-modules` is now `/nodes/{node}/toolkit/modules`
and the Time Sync task method is `/nodes/{node}/toolkit/timesync/task`.

## Browser side

`PVEToolkit.toolkitRequest(node, path, method, params)` in `ui/core/20-requests.js`
is the one helper for module calls. It uses `Proxmox.Utils.API2Request`, so
the browser never talks to a Toolkit port directly. Lists are sent as one
comma-separated value and split again by the native API.

`pve-toolkit.js` and `pve-toolkit-pve-timesync.js` are generated. Edit the
source files and run `python3 tools/build_ui_assets.py`; see
`tools/README.md`.

## Services

`pve-toolkit-sriovd` and `pve-toolkit-timesyncd` no longer open network
ports. systemd creates `/run/pve-toolkit-sriovd/` and
`/run/pve-toolkit-timesyncd/` (mode 0700). The socket directory names end in
`d` so that they never collide with other runtime files such as
`/run/pve-toolkit-sriov/reboot-required.json`.

Removed with the HTTPS listeners: `peer_proxy.py`, the ticket and CSRF code
in `pve_auth.py`, `PVE/PVEToolkit/Proxy.pm`, both module proxy modules,
`TimeSyncTasks.pm` (moved into `TimeSync.pm`), and the dependencies
`python3-cryptography` and `libanyevent-http-perl`.

## Tests

* `tests/test_module_socket_bridge.py`: request checks, error mapping and a
  real socket round trip with an allowed and a refused caller.
* `tests/test_native_api_routes.py`: loads the Perl modules with small
  stand-ins from `tests/perl_stubs/`, checks names, permissions and path
  values, and sends a real request from Perl to a Python socket service.
* `tests/toolkit_request_test.js`: the browser helper.
* `tests/test_ui_assets_generated.py`: generated files match their sources.

## Lab results on PVE 9.3.1 (2026-12-15)

Nested lab node, packages built from this branch with the install holds
removed in a local copy only.

* The Nodes.pm, Qemu.pm and index.html.tpl blocks land at the expected
  anchors; `pvedaemon` and `pveproxy` reload and serve `/nodes/{node}/toolkit`.
* The SR-IOV class failed to load: PVE refuses a `{value}` path part next to
  fixed names at the same level (`backups/{backup_id}/readiness` beside
  `backups/readiness`). Fixed by the native path
  `backups/readiness/{backup_id}` with a separate `service_path`; a route
  test now checks this rule. The `eval` in Nodes.pm kept the rest of the
  API working while the class was broken.
* Sockets are `0600 root` in `0700` folders; no TCP listeners. Through
  HTTPS: auditor ticket and token 200, no rights 403, no login 401, POST
  without CSRF 401, `Sys.Modify` missing 403, service stopped 503.
* Three refreshes and two Core reinstalls leave the patched files byte
  for byte unchanged. `apt reinstall pve-manager qemu-server` restores the
  same bytes through the trigger and reloads `pvedaemon`.
* Purge returns all five PVE files to their original hashes.
* `deferred_refresh.py` did not create its queue folder in `/run`; fixed.

Two-node cluster `pvetk-lab` (second nested node, 2026-12-15):

* `/nodes/{other}/toolkit/...` is forwarded both ways; ticket and API token
  200, no rights 403.
* Live migration with local disks failed for every VM: the pre-start hook
  ran on the target node, where the VM config does not exist yet. The hook
  now gets `$migratedfrom` and returns early; migration works both ways.
  VMs with Virtual NVMe disks are still refused by the `migrate_vm` guard.
* After purge and a new install the SR-IOV and Time Sync services stayed
  disabled, because postrm never cleared the deb-systemd-helper state.
  Both postrm scripts now do this on purge.

Follow-up fixes for the single-node findings (offline tests in
`tests/test_lab_lifecycle_fixes.py`, not yet repeated on the lab node):

* Right after an install the deferred refresh held the APT/dpkg locks, so
  `apt-get` without a lock timeout failed. The worker now checks Toolkit
  jobs and tasks before it takes the locks, and reloads `pvedaemon`,
  `pveproxy`, `pvestatd` and `pvescheduler` with `reload-or-try-restart`
  like pve-manager does, instead of a full restart. SR-IOV package installs
  wait up to 10 minutes for the lock (`DPkg::Lock::Timeout=600`).
* Core postrm removes `/usr/share/pve-toolkit/__pycache__` and the empty
  folder on remove and purge. Each worker deletes its own script copy in
  `/run/pve-toolkit-deferred-refresh/` when it exits.
* The package builder sets file modes (0644, or 0755 for executables), so
  a checkout made with umask 002 builds the same packages.

Lab run of these fixes on both cluster nodes (2026-12-15):

* umask 002 checkout: `tools/private_build_check.py` passes and gives the
  same archive hashes as a umask 022 checkout; DEB entries are 0644/0755.
* `apt-get` without a lock timeout, started again and again right after
  the install: at most one attempt hit the lock, during the 4-5 seconds the
  worker reloads the services. `pvedaemon` and `pveproxy` were reloaded,
  not restarted, and `/nodes/{node}/toolkit` answered afterwards.
* Purge leaves no `/usr/share/pve-toolkit` and no new worker copy in
  `/run`; the five patched PVE files match the dpkg md5sums again.
* Qemu.pm guards with a hand-made Virtual NVMe VM: start, migrate (offline
  and online), snapshot, rollback, delsnapshot, clone, move disk, template
  and deleting the backing `unused0` are refused with a clear message. A
  normal VM still starts and live-migrates both ways.
* Upgrade from the `stage96bb3` Core after three of its installs (each one
  added a byte to Scan.pm): Scan.pm and AnyEvent.pm are byte-identical to
  the stock packages again and stay so after two reinstalls.
* Service calls with a frozen (SIGSTOP) SR-IOV service: two Bridge.pm bugs
  were found and fixed, with tests in `tests/test_native_api_routes.py`:
  * The 35-second limit was longer than the 30 seconds pveproxy waits for
    pvedaemon, so users got a bare HTTP 596. The limit is now 25 seconds
    and the call ends with the 504 message.
  * A signal to the pvedaemon worker (a daemon reload) ended the wait at
    once with a false 504. The wait now goes on after EINTR.
  POST calls were sent once and never repeated. Calls that wait for a free
  pvedaemon worker can still get pveproxy's 596 after 30 seconds.

* `vzdump` of the Virtual NVMe VM was **not** refused: it started the VM
  without the pre-start hook, saved only `scsi0` and reported success.
  Fixed by the backup guard in `PVE/VZDump/QemuServer.pm` (see the table
  above), with tests in `tests/test_backup_guard.py`. Lab check on
  qemu-server 9.2.24: the anchor is found once in `prepare()`; vzdump of
  the Virtual NVMe VM is refused from the CLI, the API and a scheduled job
  (job ends with errors), a normal VM still backs up, three reinstalls and
  `apt install --reinstall qemu-server` give the same bytes, purge gives the
  stock bytes, and doctor reports `backup_guard`.

Not tested: browser UI rendering.

## Still open

* The lab runs above used packages with the holds removed by hand. The
  committed entry points (`integration.py`, `deferred_refresh.py`,
  `pve-toolkit-pve-refresh`, `installer/standard/install.py`) were run on
  the lab later (2026-12-15 and 2026-12-17); see ROADMAP.md.
* Browser UI rendering was tested on a lab node on 2026-12-23; see
  `docs/LAB_QUALIFICATION_2026-12-23.md` for the open REVIEW items.
* The snapshot and clone refusal text mentions "Offline transfers", which
  does not fit these actions.
