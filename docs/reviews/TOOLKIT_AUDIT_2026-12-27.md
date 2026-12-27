# PVE Toolkit engineering audit, 27 December 2026

[Tracker #75](https://github.com/iSentinel/pve-toolkit/issues/75) · [Roadmap](../../ROADMAP.md#toolkit-audit-and-development-plan-2026-12-27) · [Interactive overview](toolkit-overview-demo.html) · [Baseline eea8437](https://github.com/iSentinel/pve-toolkit/tree/eea8437a2ce1208656d61d5c55955f0601d211a1)

The priority for PVE 9.3 is to make the overview reliable under partial failure.
A skipped check can leave the cluster marked Healthy. A shared storage alert
can change severity when the same rows arrive in a different order.
The host clock editor can also leave a new configuration on disk after
both service restart attempts fail.

Download the HTML demo and open it locally. Its three synthetic states
show how to present conflicting storage reports, a missing module check
and a successful refresh. It makes no network requests.

## Scope and limits

Reviewed selected paths in Core, Storage, Performance, SR-IOV, Time Sync,
Virtual NVMe, the standard installer and package tooling. The optional UPS
audit has its own [tracker #64](https://github.com/iSentinel/pve-toolkit/issues/64) and [documentation PR #74](https://github.com/iSentinel/pve-toolkit/pull/74).
For QA this review covers the admission boundary only.

The selected offline baseline passed 175 tests. The extra scenarios below
were separate probes. A passing baseline does not establish that these
cases are covered. No live workload, physical device, full package rebuild
or release qualification was part of this audit. Keep publication,
QA admission and Virtual NVMe writes on HOLD. A corrected implementation
can receive code approval while its lab result remains NOT_RUN.

## Findings

P1 affects operator decisions, diagnostics or configuration recovery.
P2 addresses reliability and observability. P3 hardens malformed input handling.
The issue links track implementation. This document does not close any of them.

| ID | Priority | Stage | Work item |
|---|---|---|---|
| 01 | P1 | DEV-10 | [#76 Core: Mark skipped module checks as partial during node backoff](https://github.com/iSentinel/pve-toolkit/issues/76) |
| 02 | P1 | DEV-10 | [#77 Storage: Preserve critical per-node utilization when shared reports disagree](https://github.com/iSentinel/pve-toolkit/issues/77) |
| 03 | P1 | DEV-10 | [#78 Time Sync: Recover managed chrony configuration after a failed restart](https://github.com/iSentinel/pve-toolkit/issues/78) |
| 04 | P1 | DEV-10 | [#79 Core: Bound cluster reads and release waiting views when callbacks disappear](https://github.com/iSentinel/pve-toolkit/issues/79) |
| 05 | P1 | DEV-10 | [PR #62 SSH Trust: Restore the process runner import after the Performance split](https://github.com/iSentinel/pve-toolkit/pull/62) |
| 06 | P2 | DEV-11 | [#80 Core: Invalidate deferred inventory reads and pending requests together](https://github.com/iSentinel/pve-toolkit/issues/80) |
| 07 | P2 | DEV-11 | [#81 SR-IOV: Separate access errors from offline nodes and discard late cluster rows](https://github.com/iSentinel/pve-toolkit/issues/81) |
| 08 | P2 | DEV-11 | [#82 SR-IOV: Expose unknown boot restore status in the overview](https://github.com/iSentinel/pve-toolkit/issues/82) |
| 09 | P2 | DEV-11 | [#83 Time Sync: Distinguish failed observations from an inactive service or clock drift](https://github.com/iSentinel/pve-toolkit/issues/83) |
| 10 | P2 | DEV-11 | [#84 Performance: Report allocated disk blocks and incomplete scans separately](https://github.com/iSentinel/pve-toolkit/issues/84) |
| 11 | P2 | DEV-14 | [#85 Release: Guarantee increasing package versions despite commit timestamp collisions](https://github.com/iSentinel/pve-toolkit/issues/85) |
| 12 | P2 | DEV-14 | [#86 Core: Show different Core package builds during rolling updates](https://github.com/iSentinel/pve-toolkit/issues/86) |
| 13 | P3 | DEV-13 | [#87 History: Count unique nodes in each RRD sample bucket](https://github.com/iSentinel/pve-toolkit/issues/87) |

### 01 — Core: Mark skipped module checks as partial during node backoff

**Evidence**

Load a valid inventory with one installed, ready SR-IOV module. Before checking it, let another request record status 596 for the same node. In the isolated UI fixture, the check ran zero times yet the snapshot reported `complete=true`, `Healthy` and no problems. This is the gap between inventory success and module polling.

**Proposed change**

Record an outcome and skip reason for every planned check. If node backoff interrupts the list, preserve completed checks and set incomplete coverage. Preserve independently confirmed critical alerts.

**Acceptance**

Cover 595, 596 and 599 before the first check and between two checks. Require partial coverage while checks are missing, then allow Healthy only after a complete successful refresh.

[suite-attention.js L133](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ui/suite-attention.js#L133) · [50-snapshot.js L96](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ui/core/50-snapshot.js#L96) · [20-requests.js L25](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ui/core/20-requests.js#L25)

### 02 — Storage: Preserve critical per-node utilization when shared reports disagree

**Evidence**

Two available nodes report the same 100 GiB shared storage. A reports 10 GiB used, B reports 98 GiB. A then B yields only an inconsistency warning and `Action required`. B then A adds a critical alert and `Degraded`. Both correctly hide the aggregate percentage, but `usedDisk` and the threshold check still use the first row.

**Proposed change**

Separate conflicting evidence from capacity aggregation. Exclude conflicting totals from the sum, show the observed range and identify the node reporting high usage. Ask the operator to compare identities, sample ages and paths before suggesting cleanup.

**Acceptance**

Permuting the same rows must leave totals, severity and alerts unchanged. Keep B’s 98% visible. Test 85% and 95% boundaries, an unavailable peer and consistent reports counted only once.

[50-snapshot.js L115](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ui/core/50-snapshot.js#L115) · [50-snapshot.js L136](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ui/core/50-snapshot.js#L136)

### 03 — Time Sync: Recover managed chrony configuration after a failed restart

**Evidence**

In a temporary confdir fixture, change `old.example` to `new.example` with preference enabled. Both mocked restart commands return exit 1. `configure_sources` raises `RuntimeError` after writing `server new.example iburst prefer`. The UI warns about an uncertain result, but the on-disk configuration has changed. No live service was involved.

**Proposed change**

Validate the candidate, retain the prior contents or absence and serialize the change. Verify the restart and read back state. On confirmed failure, restore only if the file still matches this operation’s write. Reconcile timeouts before retrying. Return the failed stage and recovery outcome.

**Acceptance**

Exercise missing prior file, failed write, failed restarts, ambiguous timeout, concurrent external edit and failed rollback. Do not overwrite another writer’s changes or claim success without verification. Immediate NTP convergence is not required.

[host_time.py L47](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-timesync/usr/lib/python3/dist-packages/pve_toolkit_timesync/host_time.py#L47) · [host_time.py L103](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-timesync/usr/lib/python3/dist-packages/pve_toolkit_timesync/host_time.py#L103) · [30-host.js L86](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-timesync/usr/lib/pve-toolkit-timesync/pve-integration/src/30-host.js#L86)

### 04 — Core: Bound cluster reads and release waiting views when callbacks disappear

**Evidence**

Replace `API2Request` with a transport that invokes neither callback. Trigger two forced reads of cluster node state. The fixture recorded one request, no independent timer and two waiting clients. A normal transport timeout is configured, but the cluster path lacks the fallback used by node reads. Overview keeps Refresh disabled until completion. Storage also calls the native helper directly, as seen in source review.

**Proposed change**

Use a bounded shared GET helper with exactly-once completion. Release all waiting clients, clear pending state and ignore late callbacks. Apply per-row completion to Storage. Keep retries restricted to eligible reads.

**Acceptance**

Simulate lost callbacks, invalid responses, late success, duplicate completion and panel destruction. After the deadline, loading ends and Refresh works. Another read must actually start. Retain the existing per-node limit.

[20-requests.js L104](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ui/core/20-requests.js#L104) · [20-requests.js L177](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ui/core/20-requests.js#L177) · [25-nodes.js L50](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ui/core/25-nodes.js#L50) · [80-overview.js L171](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ui/core/80-overview.js#L171) · [pve-toolkit-storage.js L223](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-storage/usr/share/pve-manager/js/pve-toolkit-storage.js#L223)

### 05 — SSH Trust: Restore the process runner import after the Performance split

**Evidence**

On the baseline, invoking `ssh_trust.run` with `/usr/bin/printf` failed to import `run` from `performance`. With the helper from #62 on the same offline fixture the command returned exit 0 and stdout `ok`. No SSH connection was made.

**Proposed change**

Use the existing fix in #62. Exercise lazy imports through a safe subprocess call and check that import tests recognize only actual module exports. The reviewer has already documented this on the PR.

**Acceptance**

Run the smoke test from the installed Core tree and cover a bounded timeout. Verify the current PR candidate in CI. Keep any live peer test separate.

[ssh_trust.py L24](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ssh_trust.py#L24) · [perf_process.py L104](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-core/usr/share/pve-toolkit/perf_process.py#L104) · #62

### 06 — Core: Invalidate deferred inventory reads and pending requests together

**Evidence**

A cache hit schedules `Ext.defer`. Invalidate the cache before the callback executes and reading `data.core_version` fails with a TypeError. In a second fixture, start a read, invalidate, then force a refresh. One request serves both clients with the old data.

**Proposed change**

Track a generation per node, including deferred callbacks. Retire old waiters explicitly on invalidation. Never let an older response fill the new cache. Use monotonic elapsed time for TTL checks.

**Acceptance**

Cover both completion orders, a deferred cache hit followed by reset, per-node and global invalidation, a new 403 after old success, and a backward wall-clock adjustment. A force refresh after reset must start a new request.

[45-inventory.js L11](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ui/core/45-inventory.js#L11) · [45-inventory.js L71](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ui/core/45-inventory.js#L71) · [80-overview.js L173](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ui/core/80-overview.js#L173)

### 07 — SR-IOV: Separate access errors from offline nodes and discard late cluster rows

**Evidence**

The cluster view maps a mocked 403 from B to `offline`. Start a second refresh before A’s first status arrives. A fresh two-adapter row and a late one-adapter row then coexist for A. The nested local status promise is also missing from the outer rejection chain.

**Proposed change**

Use a generation and stable node key, verify response identity, return the nested promise and distinguish denied, unknown, unavailable and confirmed offline. Continue showing useful peer data if only local version lookup fails.

**Acceptance**

Exercise overlapping reloads in reverse order, 403, failure of local status and a destroyed panel. Require one current row per node. An access denial alone cannot establish power or cluster state.

[25-cluster.js L32](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-sriov/usr/lib/pve-toolkit-sriov/pve-integration/src/25-cluster.js#L32) · [70-grouped.js L53](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-sriov/usr/lib/pve-toolkit-sriov/pve-integration/src/70-grouped.js#L53)

### 08 — SR-IOV: Expose unknown boot restore status in the overview

**Evidence**

When service observation fails, the backend can return `observation=unknown` and `ok=false`. With an empty drift list and `reboot.required=false`, the overview reader returned no problem lines. A service installed since boot may separately be `unconfirmed`.

**Proposed change**

Mark unknown evidence as incomplete and show why inspection failed. Keep actual service failure visible. Explain unconfirmed observations separately when a run is not yet expected. Do not advise a reboot on an unknown observation alone.

**Acceptance**

Cover completed, unconfirmed, unknown and failed states with and without drift. Require consistent coverage and reasons between the overview and node details. Retain any manual recovery notice.

[restore_status.py L14](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-sriov/usr/lib/python3/dist-packages/pve_toolkit_sriov/restore_status.py#L14) · [restore_status.py L105](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-sriov/usr/lib/python3/dist-packages/pve_toolkit_sriov/restore_status.py#L105) · [suite-attention.js L70](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ui/suite-attention.js#L70)

### 09 — Time Sync: Distinguish failed observations from an inactive service or clock drift

**Evidence**

Mock `systemctl` and `timedatectl` with exit 1, empty stdout and an error on stderr. Both observation helpers returned False. The overview can then advise starting chrony or report that the clock is unsynchronized without a reliable observation.

**Proposed change**

Model each signal as positive, negative or unknown with an error reason. Parse valid active, inactive, failed and yes/no outputs in the context of the command’s documented exit semantics. Propagate incomplete evidence to the host page and overview.

**Acceptance**

Keep valid negative results actionable. Test a D-Bus error, malformed output, unavailable commands and unexpected exit codes. An observation failure must not trigger a recommendation to restart the service.

[host_time.py L111](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-timesync/usr/lib/python3/dist-packages/pve_toolkit_timesync/host_time.py#L111) · [suite-attention.js L51](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ui/suite-attention.js#L51)

### 10 — Performance: Report allocated disk blocks and incomplete scans separately

**Evidence**

A sparse 1 GiB file with a second hard link produced a 2 GiB directory sum with zero allocated file blocks in the fixture. Denying `scandir` on the scan root yielded `ok=true`, `entries=0`, `truncated=false`. The current path-size sum cannot establish reclaimable space. Filesystem capacity is calculated separately.

**Proposed change**

Label apparent bytes and allocated blocks separately. Deduplicate allocated blocks by device and inode with bounded memory, explain attribution across directories and avoid reclaim estimates for shared CoW extents. Surface skipped entries and incomplete reads.

**Acceptance**

Exercise sparse images, ordinary files, hard links across directories, denied root and nested directories, scan limits and cancellation. An unreadable root must differ from an empty directory. Preserve read-only operation.

[perf_storage.py L95](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-core/usr/share/pve-toolkit/perf_storage.py#L95) · [perf_storage.py L143](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-core/usr/share/pve-toolkit/perf_storage.py#L143)

### 11 — Release: Guarantee increasing package versions despite commit timestamp collisions

**Evidence**

Three distinct successive commits in the disposable VersionTests repository used UTC times 05:00:00, 05:00:00 and 04:59:59 on 26 December 2026. The generated suffixes were `20261226050000`, `20261226050000` and `20261226045959`. The installer compares same-version rebuild contents, but APT still sees a collision and an older timestamp can look like a downgrade.

**Proposed change**

Keep a reproducible commit-to-release assignment per channel. Assert strict growth against the previous retained package using `dpkg --compare-versions`. Rebuilding the same commit must retain its version. A short commit hash alone cannot establish ordering.

**Acceptance**

Test identical timestamps, backward clock steps, multiple release branches, repeated builds and transition from existing versions without a forced downgrade. Preserve explicit downgrade controls.

[package_release.py L33](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/tools/package_release.py#L33) · [install.py L668](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/installer/standard/install.py#L668) · [test_package_release.py L1](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/tests/test_package_release.py#L1)

### 12 — Core: Show different Core package builds during rolling updates

**Evidence**

Two inventories have the same Core product version `0.1.0` and identical module versions but different `core_observed` package revisions. The isolated snapshot returned Healthy with no indication of the different builds. The backend already supplies the full versions.

**Proposed change**

Expose installed and observed Core package versions in the node matrix. Track rollout differences separately from compatibility with the loaded UI. Keep the existing module version checks.

**Acceptance**

Upgrade only Core on one node. Display both builds and their node names without incorrectly declaring incompatibility. Cover equal builds, partially configured packages and missing observations.

[module_inventory.py L134](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-core/usr/share/pve-toolkit/module_inventory.py#L134) · [45-inventory.js L73](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ui/core/45-inventory.js#L73) · [50-snapshot.js L84](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ui/core/50-snapshot.js#L84)

### 13 — History: Count unique nodes in each RRD sample bucket

**Evidence**

Synthetic malformed input only. For a two-node chart, A returns two identical points at time 100 with CPU 0.5 and memory 2/4. B returns no points. The aggregate reports CPU and memory at 50%. This audit did not establish duplicate samples on a real PVE node.

**Proposed change**

Track unique node contributions separately per metric and time bucket. Deduplicate identical rows, reject conflicting duplicates and show gaps for missing evidence. Keep zero measurements distinct from unknown values.

**Acceptance**

A duplicate from A cannot fill in for B. Cover conflicting values, missing CPU only, genuine zero and complete weighted aggregates. Measure request concurrency on large clusters before choosing a fan-out limit.

[55-history.js L26](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ui/core/55-history.js#L26)

## Workspace design

### Overview and diagnostics

Keep the native PVE look and extend the existing [status format](../PRODUCT_DESIGN.md#status-format).
For each problem show the object, observation time, evidence and available
next action. Report severity, coverage and freshness independently. A critical
observation remains visible when another check is missing. Show the count
of completed checks alongside reachable nodes. Allow filters for changes,
unavailable observations and actionable problems.

Preserve selection, keyboard focus and scroll position by stable object ID.
Use text in addition to color and announce only changed status through a polite
live region. Test both supported languages, both themes and 125–150% zoom.

### Storage and Performance

Compare the same volume across nodes with capacity, path state and sample age.
Distinguish a confirmed path loss from missing telemetry. Direct edits to native
PVE management. For benchmarks include units, direction, duration and coverage.
Show gaps in charts with the missing contributors listed. Explain apparent file
length, allocated blocks and why shared extents affect reclamation estimates.

### SR-IOV and Time Sync

Show desired and active VF counts, assignment owners, restore state and
the exact reason for a blocked operation. Distinguish a reboot request from
manual recovery. In the chrony editor compare the current configuration with
the draft. Flag concurrent edits when a dirty draft is refreshed. Show the
current prefer setting separately from the operator’s explicit choice.
Require renewed confirmation if the reviewed plan becomes stale.

### Virtual NVMe and UPS

The [VM tab](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-vnvme/usr/lib/pve-toolkit-vnvme/pve-integration/src/40-vm-tab.js#L165)
can advise stopping a guest while mutation is independently held. Lead with
read-only status, keep recovery and repair preview visible, and explain why
other actions are unavailable. Stopping the guest cannot lift this gate.
For UPS, represent transitions to battery, mains recovery and telemetry gaps
separately. Keep confirmed duration distinct from unobserved time.

## Delivery and acceptance

### DEV-10 and DEV-11 — Reliability first

Ship independent fixes with regression tests for findings 01–10. Reuse #62.
Run the same delayed response fixtures across two open panels and confirm
successful refresh after a failure. Extend the existing status contract to
SR-IOV. Keep observation reasons and available next steps consistent between
node details and the cluster overview.

### DEV-12 and DEV-13 — Usability and scale

Exercise all three demo states against actual workspace components. Test
with keyboard-only navigation, translated labels and both PVE themes.
Preserve the existing per-node read queue. On simulated clusters of 2, 8, 32
and 64 nodes, measure median and p95 time to first usable data and completion,
peak concurrent requests, 503 rate and requests still active after closing a view.

The generated [Core bundle](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-core/usr/share/pve-manager/js/pve-toolkit.js)
and [Time Sync bundle](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/source/pve9/pve-toolkit-core/usr/share/pve-manager/js/pve-toolkit-pve-timesync.js)
contained an identical 231,879-byte translation block. The files were 548,555
and 292,989 bytes respectively before compression. Evaluate a versioned shared
catalog with fallback for mixed package builds. Compare compressed traffic,
JS parse time and cold load time before changing packaging.

### DEV-14 — Upgrades and project status

Exercise findings 11–12 during a rolling update. Keep the current milestone,
open constraints and next measurable goal near the top of the roadmap. Move
historical runs to a SHA-indexed log over time. Refresh the [checkpoint](../../RESUME.md)
from GitHub when preparing a handoff. At the audited baseline, its header
still calls #50 open although the merge is already in the source tree.

### DEV-15 — Lab evidence

The [existing DEV-03 record](https://github.com/iSentinel/pve-toolkit/blob/eea8437a2ce1208656d61d5c55955f0601d211a1/ROADMAP.md#L746)
reports 19 refused write attempts on two PVE 9.3.1 nodes with a quorum device.
This checks the write hold only. Recovery qualification calls for three
voting nodes and a separately admitted lab. Retain the seven fault cases
covering competing writers, lock expiry, quorum loss, worker crash, authority
drift, corrupt records and descendant containment.

Verify backup, restore and migration against actual volume contents. Exercise
single and total SAN path loss, physical SR-IOV after reboot, RDMA and chrony
recovery. Define disposable VM eligibility, resource limits, cleanup and stop
conditions before any QA campaign. Keep code review and lab evidence separate.

### DEV-16 — Product proposals

1. **Incident timeline.** Correlate power, SAN, time and native task events
   by node and timestamp. Mark clock uncertainty and telemetry gaps.
   Temporal proximity alone cannot establish causation.
2. **Maintenance preflight.** Read path redundancy, VF bindings, unresolved
   disk recovery, power state and peer availability. Explain missing evidence
   and link to native controls without initiating changes.
3. **Configuration comparison.** Compare authorized snapshots. Distinguish
   configuration changes from lost visibility. Export only fields visible
   to the operator with timestamps and package versions.

## Offline evidence

Python 3.13.5 and Node.js 22.24.0 were used with temporary directories,
PVE stubs, simulated ExtJS and mocked system calls. The first Python group
covered 84 tests for installer recovery, versions and Performance process,
state and cancellation handling. Another 30 covered Virtual NVMe recovery
and admission plus listener state. The 61 UI tests comprised Core 36,
SR-IOV 11, Time Sync 5 and Virtual NVMe 9. See [test prerequisites](../../tests/README.md).

From the repository root, run the selected baseline with the following commands.

```sh
set -eu
PYTHONDONTWRITEBYTECODE=1 \
PYTHONPATH=source/pve9/pve-toolkit-core/usr/share/pve-toolkit:.:tools:tests \
python3 -m unittest \
  test_installer_recovery test_package_release.VersionTests \
  test_performance_process_runner test_performance_cancel_durability \
  test_performance_state_boundary test_performance_state_durability \
  test_performance_worker_reconciliation test_vnvme_recovery_authority \
  test_vnvme_mutation_admission test_listener_reconciliation \
  test_listener_snapshot_boundary
node tests/workspace_ui_test.js
node tests/sriov_workspace_ui_test.js
node tests/timesync_workspace_ui_test.js
node tests/vnvme_workspace_ui_test.js
```

### GitHub Actions snapshot, 27 December 2026

These are historical results on specific PR heads, separate from the local run.

| PR | Head | Successful runs | Workflows |
|---|---|---|---|
| [#59](https://github.com/iSentinel/pve-toolkit/pull/59) | `dc19410` | 3/3 | [Privacy audit](https://github.com/iSentinel/pve-toolkit/actions/runs/52010084390) · [Product tests](https://github.com/iSentinel/pve-toolkit/actions/runs/52010084366) · [Page layout](https://github.com/iSentinel/pve-toolkit/actions/runs/52010084382) |
| [#61](https://github.com/iSentinel/pve-toolkit/pull/61) | `a734e36` | 3/3 | [Privacy audit](https://github.com/iSentinel/pve-toolkit/actions/runs/52010882977) · [Product tests](https://github.com/iSentinel/pve-toolkit/actions/runs/52010882955) · [Page layout](https://github.com/iSentinel/pve-toolkit/actions/runs/52010882933) |
| [#62](https://github.com/iSentinel/pve-toolkit/pull/62) | `ef2d73a` | 0/4 | [PVE update matrix](https://github.com/iSentinel/pve-toolkit/actions/runs/52014284215) · [Privacy audit](https://github.com/iSentinel/pve-toolkit/actions/runs/52014284731) · [Product tests](https://github.com/iSentinel/pve-toolkit/actions/runs/52014284209) · [Privacy audit](https://github.com/iSentinel/pve-toolkit/actions/runs/52014284207) |
| [#63](https://github.com/iSentinel/pve-toolkit/pull/63) | `af8dcd1` | 0/3 | [Privacy audit](https://github.com/iSentinel/pve-toolkit/actions/runs/52014833404) · [Privacy audit](https://github.com/iSentinel/pve-toolkit/actions/runs/52014832093) · [Product tests](https://github.com/iSentinel/pve-toolkit/actions/runs/52014832190) |
| [#74](https://github.com/iSentinel/pve-toolkit/pull/74) | `6f06322` | 2/2 | [Privacy audit](https://github.com/iSentinel/pve-toolkit/actions/runs/52039470071) · [Product tests](https://github.com/iSentinel/pve-toolkit/actions/runs/52039470084) |

At capture time these five heads had no active runs. The seven failed runs
for #62 and #63 contained 15 jobs with empty step lists. No individual test
failure could be identified from these records. Recheck Actions availability
and rerun on the current candidate before relying on those results. No separate
workflow runs were returned for the baseline merge commit.
