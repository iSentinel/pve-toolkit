# PVE Toolkit 0.1.0 — checkpoint, 2026-12-23

State of `stage96bb3` after pull requests 1 to 11. No pull request or
issue is open. The privacy check on GitHub is green on `a9b6128`.

Merged since 2026-12-15:

- Install hold lifted for the five standard packages (PR 6) and for the
  optional UPS package (PR 11), lab nodes only.
- Package lifecycle fixes from the lab, and the SR-IOV state folder at
  boot (PR 4, PR 7).
- Core preinst host checks and the installer receipt with staged
  packages (PR 10); run on the lab on 2026-12-17.
- SR-IOV restore ordered before guest start with a 600 s limit (PR 9);
  order, failure, timeout, HA guest start and the kept intent PASS on one
  lab node. The final SIGKILL path for stuck hardware I/O is NOT_RUN.
- Optional read-only UPS monitoring with a node history (PR 3, 5, 8, 11);
  lifecycle and permissions PASS on two lab nodes without a physical UPS.

Decisions of the owner on 2026-12-23: all code belongs to the owner and
was written by AI tools under the owner's direction; the licence is
AGPL-3.0-or-later. `LICENSE` and a `copyright` file in every package
state it (PRV-4, PRV-6). Publication stays on hold.

Next:

1. Unplug and reconnect a physical UPS (waits for hardware).
2. Decide the REVIEW items of the lab run of 2026-12-23
   (docs/LAB_QUALIFICATION_2026-12-23.md): installer and same-version
   rebuilds, SR-IOV write buttons for read-only users, status 500 for
   refusals, small layout and translation findings.
3. Qualification that needs hardware or a disruptive lab: Virtual NVMe
   durable recovery, SR-IOV with a real adapter, SAN, quorum and power
   loss. See ROADMAP.md.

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
UPS pass. A power cut between two readings, up to a minute long, is still
not seen.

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
