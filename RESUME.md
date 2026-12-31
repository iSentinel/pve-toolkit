# PVE Toolkit 0.1.0 — checkpoint, 2026-12-31

State of `stage96bb3` after pull requests 1 to 111 (28 was closed without
merging). PR 112 to 117 are open and build on each other: merge them in
this order, each after its own review.

- Version 0.1.0 is the first public version, published on 2026-12-27 (tag
  `v0.1.0`). It holds the
  five standard packages and the optional UPS package. The QA package is
  internal, for testing and qualifying the product, and is not published;
  QA campaign admission stays on hold. Writes of Virtual NVMe stay switched off.
- All code belongs to the owner and was written by AI tools under the
  owner's direction. The licence is AGPL-3.0-or-later (decided 2026-12-23).
- GitHub runs four checks: private data (docs/PRIVACY_AUDIT.md), offline
  tests of the whole product with the package build (tests/README.md), the
  page layout in a real browser (tools/README.md) and, every day, the
  patches of PVE files against the public PVE packages
  (docs/NATIVE_API_INTEGRATION.md, "Update matrix"). They do not replace
  checks on a lab node.

Merged since 2026-12-15:

- Install hold lifted, package lifecycle fixes from the lab, host checks
  before installation and an installer that resumes an interrupted run
  (PR 4, 6, 7, 10, 11).
- SR-IOV restore ordered before guest start with a 600 s limit (PR 9). The
  final SIGKILL path for stuck hardware I/O is NOT_RUN.
- Licence and `copyright` files (PR 13, 14).
- Lab run of 2026-12-23 and its follow-up (PR 15, 16).
- Connection states in Storage inventory (PR 21), the overview tab
  "Requires attention" (PR 22, 24, 26) and the Russian translation (PR 25).
- Optional read-only UPS monitoring: history, notifications, log of power
  cuts, shutdown check and Datacenter page (PR 3, 5, 8, 17 to 20, 23, 27).
- Offline tests of the whole product on GitHub (PR 29, DEV-01) and the
  daily check of the PVE patches (PR 30, DEV-02).
- Virtual NVMe: a record before each change, a check after a failure and
  a protocol number compared between nodes (PR 32, 35, DEV-03). Writes
  stay switched off.
- A busy API worker answers 503 instead of losing requests, one read
  queue for all views, and packages with the commit time in their version
  (PR 33, 40, 41, DEV-07, DEV-08).
- Layout check of all pages in a real browser and its repairs (PR 37 to
  39, DEV-09).
- UPS: short power cuts from the messages of upsmon, several UPSes for
  one node, charts of a month and a year with keyboard access (PR 31, 34,
  36, 42).
- Storage over NVMe/RDMA and, experimental and off by default, iSER
  (docs/RDMA_STORAGE.md). The run on the lab nodes passed with software
  RDMA; real adapters are open.
- Smaller source files and one status format for all pages (PR 47, 51,
  54, 58, 60, 94, DEV-05, DEV-06).
- Corrections of the audits of 2026-12-27 (PR 93, 96) and a package
  version that grows with every commit (PR 100).
- UPS recording continues by itself after an interrupted reading (PR 102).
- The pages Maintenance check (PR 101, 108) and Disk health (PR 107).
- Storage, read-only: use of storages on a node, comparison of nodes and
  the first part of the configuration advisor (PR 109, 110, 111).

PR 107 to 111 were not run on lab nodes. Merged after version 0.1.0 and
not published: everything from PR 96 on, except PR 97 and 98, which
change only documents.

Next, without hardware (details: ROADMAP.md, "Product development
review"):

1. Review of PR 112 to 117 (VM Manager and the next parts of the storage
   views, read-only), then a lab run of PR 107 to 117.
2. The owner's decision on the switched-off tools of the QA add-on, and
   the code that only tests call.
3. The release audits of source and packages.

Hardware (owner, 2026-12-26): the physical UPS, an APC Smart-UPS 1400INET,
is tested when its cable arrives, a USB to serial cable with the APC wiring
940-0024C. An SR-IOV or RDMA adapter is not expected soon. Emulation
on the lab passed (PR 50, docs/SRIOV_RESTORE_REVIEW.md); firmware and real
adapters stay unverified. A SAN with several paths is built on the lab from
test VMs with targets. A lab where nodes and power may be cut is still
needed for quorum and power-loss tests.

Waits for a decision of the owner: the open REVIEW items of the lab run of
2026-12-23. Of these, `--reinstall`, status 400 for VM ID mistakes and the SR-IOV button
hint are done (PR 16). The rest is listed in
docs/LAB_QUALIFICATION_2026-12-23.md.

## Results by date

Lab run of 2026-12-23: permissions of all 101 routes for non-root users
and tokens, Time Sync tasks, service failure and recovery, a real
`qemu-server` update and the browser UI in both themes PASS. The Storage
inventory view did not open in a browser and is fixed.

2026-12-24: the optional UPS package sends power changes through the
notification system of PVE (docs/ups/INTEGRATION.md, "Notifications").
Offline tests and the lab run on two nodes without a physical UPS pass.

2026-12-24: the UPS is read every 10 seconds while it runs on battery, and
a log keeps its power cuts for a year (docs/ups/INTEGRATION.md, "Log of
power cuts"). Offline tests and the lab run on two nodes without a physical
UPS pass. Power cuts between two readings came later (UPS-03).

2026-12-24: a read-only shutdown check says whether NUT can shut the node
down safely (docs/ups/INTEGRATION.md, "Shutdown check"). Offline tests and
the run on two lab nodes with a simulated UPS pass.

2026-12-24: the lab nodes connect to two target VMs over iSCSI and NVMe/TCP
(docs/SAN_OBSERVATION_REVIEW.md). Storage inventory now shows connection
states; offline tests and the browser run on a lab node pass.

2026-12-24: the overview opens on the tab "Requires attention" with the
node, the problem, the next step and a jump to the native page, and it
refreshes itself every 30 seconds (operations/overview-health.md in the
Core package). Offline tests and the browser check on a lab node pass; a
node that really goes offline is NOT_RUN. States inside the modules came
later, see below.

2026-12-24: the optional UPS package has a page in the Datacenter with all
UPSes of the cluster and the nodes they power (docs/ups/INTEGRATION.md,
"Page of the Datacenter"). Offline tests and the run on two lab nodes
with simulated UPS devices pass.

2026-12-24: the tab "Requires attention" also lists problems inside the
modules: UPS, SR-IOV and Time Sync (operations/overview-health.md in the
Core package). SR-IOV has a new short report for it,
`GET /nodes/{node}/toolkit/sriov/attention`. Offline tests and the run on
two lab nodes with a simulated UPS pass. SR-IOV drift was only shown with a
changed answer in the browser; a real adapter is NOT_RUN.

2026-12-24: SR-IOV, Virtual NVMe, Time Sync, Storage inventory and
Diagnostics are translated into Russian, with the server messages they show.
Columns and toolbars that cut their text at 1280 px are wider or wrap.
Offline tests and the browser run on two lab nodes pass (ROADMAP.md,
"Russian translation and cut-off text").

## Native API integration, 2026-12-14

Stage 97 moved all Toolkit API calls to the native node API at
`/nodes/{node}/toolkit/...`. PVE now does ticket, CSRF, TFA, token and
privilege checks and forwards calls between nodes. The SR-IOV and Time Sync
services listen on root-only Unix sockets instead of HTTPS ports. PVE files
patched: `index.html.tpl`, `Nodes.pm`, and the `Qemu.pm` hook and guards
(kept on purpose, known risk). Details: docs/NATIVE_API_INTEGRATION.md.

Offline results on 2026-12-14: 1,381 Python tests, the only 37 failures need
`/proc/self/net/tcp6`, which this container lacks; 122 JavaScript tests
pass; six private packages rebuild with 286 files and no collisions.

Patches are idempotent and re-applied after PVE package updates through
dpkg triggers, followed by a `pve-api-updates` reload.

Generated UI bundles must be rebuilt with `python3 tools/build_ui_assets.py`
after any UI source change.

Carried over from 2026-12-13: V4 prefix observation is complete; do not
replay V4 or retry blocked V1. The QA dependency is still an admitted
operational report producer and independent retention of context and receipt
pins (docs/QA_DIAGNOSTIC_OPERATIONAL_ADOPTION_REVIEW.md).

2026-12-15: the install hold is lifted for the five standard packages.
Their maintainer scripts, `pve-toolkit-pve-refresh`, `integration.py`,
`deferred_refresh.py` and `installer/standard/install.py` now run.
`tools/private_build_check.py --output DIR` keeps the built DEBs; steps in
the Core INSTALLER.md. Publication (license and rights review not done),
the optional QA package and QA campaign admission stay on hold.

The lab repeat of install, refresh, PVE update and purge with the
committed entry points was done on 2026-12-15 (ROADMAP.md).

## Page layout check, 2026-12-26

`tools/ui_layout_check.js` opens all Toolkit pages in a browser, inside the
real PVE 9.3.1 web interface with made-up data, and reports layout mistakes.
The GitHub check "Page layout" runs it for changed pages and every day. The
mistakes that it found first are repaired; `tools/ui_layout/known.json` lists
what it accepts. The run on two lab nodes on 2026-12-26 found no text that is
cut off or covered; what was NOT_RUN there is listed in ROADMAP.md, DEV-09.
