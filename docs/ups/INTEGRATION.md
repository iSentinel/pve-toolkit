# Power Management integration

This is a private build. The Core and UPS packages must be tested as a
pair. Neither has been installed. The standard and QA installer profiles
are unchanged. The optional package includes inactive systemd
templates. It provides no driver, credentials or UPS control.
It suggests nut-client because
the Debian package conflicts with apcupsd.

## Native GET

Core loads the package-owned optional-api/UPSHistory.pm when present.
The handler registers GET /nodes/{node}/scan/pve-toolkit-ups in the
existing PVE storage scan namespace. No private HTTP proxy is added.

| Parameter | Response |
| --- | --- |
| Explicit node, no device | ups-devices-v1 with local names and node |
| Explicit node and device | ups-history-v1 with at most 120 rows, node and diagnostics |

The native RPC context supplies the caller, including any token suffix.
The declared privilege is Sys.Audit on /nodes/{node}. The protected
handler checks the node, actor and privilege before and after a bounded
Python helper. The checks use the current RPC environment and its ACL
cache. They do not guarantee immediate detection of an external change
during one request. The helper has a six-second command timeout and a
128 KiB response limit. Client parameters cannot supply paths or hosts.
The request never runs upsc or writes a sample.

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
oneshot service. Neither file has an Install section. There is no active
instance or startup hook. The intended first poll is five seconds after
activation. Later polls are due 60 seconds after each service completion.
The service timeout is 15 seconds. The client timeout is five seconds.
The sandbox isolates devices, permits loopback IP traffic and makes the
system tree read-only except for private history and temporary storage.
No package script creates or changes the owner of the history directory.

Registration is separate. A trusted operator must have populated NAME.db
using the history command for that local NUT name. The collector locks
that file without waiting, checks every source and refuses to initialize
a file. Other devices can be polled independently. The lock coordinates
collectors. Do not schedule separate manual history writers in parallel.
The GET route remains read-only and does not require an active timer.

## Node overview

The Power Management button is hidden unless an online node reports the
configured UPS package, its runtime assets and the registered GET handler.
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
charts. Both normal and unavailable reports expire 180 seconds after
the last poll. The poll time cannot establish driver freshness.
Closing the window or refreshing the parent clears the displayed data.

## Offline checks

From the checkout root use the Python development environment.

```sh
python3 -B -m unittest tests.test_ups_api tests.test_ups_reader
perl -T tests/ups_route.pl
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

On a dedicated PVE 9.3 lab after installation is authorized, verify
absence, partial installation, complete installation and rollback.
Check authenticated non-root access, restricted API tokens, wrong-node
denial, revocation across requests, web asset availability and the
unavailable-driver display. Keep all lifecycle and publication holds.
Physical UPS ownership and USB disconnect testing remain open.

## Shared integration and updates

UPS owns its Perl module and browser asset. It never patches a PVE file.
Its dpkg declaration requests the existing pve-toolkit-pve-refresh trigger.
Core also watches index.html.tpl and Storage/Scan.pm for replacement by PVE.
The Core loader checks the optional module at runtime. Removing UPS leaves
the shared Core integration in place for the other modules. Removing Core
must remove its own markers from the current upstream files.

The scan loader is inserted before the final Perl success statement.
Every inserted line belongs to the marked block. Repeated refreshes no
longer add a blank line per pass. The UI adapter requires a single complete
bootstrap line. Unexpected layouts stop the update. Lifecycle scripts and
host refresh entry points retain the private checkpoint refusal.
Blank lines that the old version already added after `1;` stay in place.
They are harmless and disappear at the next libpve-storage-perl update,
which replaces the file.

For an offline check, provide trusted extracted package trees. Set
PVE_UPS_TEST_PERL to the shared usr/share/perl5 directory containing
libpve-common-perl, libpve-access-control and the Perl dependencies.
Extract pve-manager into the same tree for the UI template. Set
PVE_UPS_TEST_STORAGE to the extraction root of libpve-storage-perl.

```sh
python3 -B -m unittest tests.test_ups_integration tests.test_ups_api
```

The test modifies disposable copies of the template and Scan.pm. It
repeats the update, simulates an upstream replacement and checks removal
twice. With pve-manager 9.3.1 and libpve-storage-perl 9.0.10 the native
REST handler registered the standard scan methods and Core with the add-on
absent and present. Storage services and external commands are substituted.
The device is a query parameter. There is no variable segment beside the
fixed scan paths. These checks do not run dpkg transactions.
