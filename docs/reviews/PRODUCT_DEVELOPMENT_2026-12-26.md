# PVE Toolkit — product and engineering review, 2026-12-26

## Scope and evidence

Reviewed branch `stage96bb3`, commit
`2c1ea9665e7e8b3d1048ace1b9207d6de229bf94`. The Git tree contains
945 tracked blobs. Reviewed the native API and integration contracts,
installer, Core overview and attention source, the UPS runtime, browser
asset, tests and lab reports, and the current ROADMAP/RESUME. This is a
targeted source audit, not an exhaustive line-by-line review of all
945 blobs or an authenticated visual inspection of an installed PVE.
The cited lab results are historical evidence, not newly executed tests.

The five standard packages and optional UPS package can be installed on
lab nodes. Optional QA execution and publication remain HOLD. Do not enable
Virtual NVMe mutations or disrupt running guests under this plan.

## Product direction

Make the Toolkit an operations and readiness layer, not a second PVE
management system. Keep native PVE API, ACL, task viewer, logs, notifications
and SAN control authoritative. The primary experience is: detect a problem,
show what is known and what is unknown, link to the appropriate native or
Toolkit page, and provide evidence to choose the next action.

| Area | Current value | Next development |
| --- | --- | --- |
| Overview | Cluster and node readiness, ordered issues, module alerts | Shared severity/freshness model; filtered and grouped issues; explicit observation timestamp, coverage and source |
| Storage | Native SAN and read-only connection inventory | Actual path/identity and multipath evidence; NVMe/RDMA gap review only after installed-schema verification |
| SR-IOV | PF/VF inventory and restore observation | Actual ACL-aware action UI; real adapter/pending mapping and reboot qualification; no unqualified recovery |
| Time Sync | Native task/host clock evidence | Explicit task ownership and stale/missing source state; historical drift and source timeline using bounded observations |
| Virtual NVMe | Inventory, repair preview and holds | Correct version negotiation separately; prove backup, migration, fencing and durable recovery before mutation |
| Diagnostics / Performance | Native logs, scoped observations and jobs | Structured redacted export, unified error states and bounded jobs; no unqualified benchmark execution |
| UPS | Local NUT reading, history, alerts, shutdown check, cluster view | See UPS stages below |

## Prioritized findings and acceptance

| ID | Priority | Evidence / gap | Acceptance |
| --- | --- | --- | --- |
| DEV-01 | P0 | Only privacy-audit workflow exists at baseline; it tests the audit tool, not the product. | Functional CI runs on exact candidate and merge SHA; Python, JS, Perl routes, generated assets, package reproducibility separated from privacy and hardware. Start with UPS regression. |
| DEV-02 | P0 | PVE integration patches four native paths; Qemu and VZDump guards are necessary but fragile across upstream updates. | Pinned package/version fixture matrix; repeat install/remove/update byte identity; unknown anchors fail closed without touching other packages; native lab verification. |
| DEV-03 | P0 | Virtual NVMe migration requests version 2.4 while package version is 0.1.0 (PR25). Existing durable recovery/mutation HOLD and Perl capture qualification remain open. | Define protocol capability independent of package version with compatibility and refusal tests; retain write HOLD until native backup/migration/worker/crash/quorum acceptance. |
| DEV-04 | P1 | RESUME header still describes PR1–11 and old HEAD; FRESH_STATE_REVIEW has old install-hold language. | Generate short current-checkpoint summary from verified HEAD/test artifacts, distinguish historical evidence; retain long ROADMAP as archive of stages. |
| DEV-05 | P1 | Core workspace source is 83.6 KB, generated main JS 512 KB; UPS browser asset 64.7 KB and history backend 36.1 KB (tree byte sizes). | Small source modules by domain, pure status/validation functions and bounded I/O; preserve generated bundle equality, native routing and package ownership. Measure initial/load/refresh cost before optimizing. |
| DEV-06 | P1 | Overview now orders critical over partial; UPS, Diagnostics and other modules maintain their own status/freshness logic. | Shared status contract with independent severity, coverage and evidence timestamp; missing data never presented as healthy; consistent loading/forbidden/timeout states and tests. |
| DEV-07 | P1 | Node fan-out is limited to four requests per queue, but overlapping views/users create independent queues. Shutdown was observed to lose 2/1600 requests at 16 concurrent checks. | Load tests with 2/8/16 concurrent viewers and simulated slow nodes, cancellation on navigation, per-view deadlines and measured API-worker use; no privileged cached response across users. |
| DEV-08 | P1 | Same-version APT rebuild requires explicit reinstall; UI has integrity checks. | Monotonic package revision and manifest/artifact fingerprint; installer dry-run explains exact changes, mixed-version states remain safe, test upgrade/rollback. |
| DEV-09 | P2 | Native browser and localized layout checks exist but some dialogs are held and width/accessibility gaps can regress. | Visual regression at 1280/1600 and narrow content width, light/dark, keyboard and both languages; status not conveyed by color alone; verify escaping and ACL states. |

## UI design direction

Preserve native PVE navigation and theme, with a distinct Toolkit
observation workspace. No duplicate hypervisor management UI.

- Datacenter Overview: status and freshness/coverage at top, followed by
  critical issues sorted by severity and affected nodes, compact module
  health, then drill-downs. Filters for node, module and severity.
- Node Overview: same severity semantics but only that node. Link directly
  to the native tabs or module action. Clearly distinguish read-only
  observations from actions requiring privileges.
- Every page: consistent Loading / Partial / Access denied / Unavailable /
  Unsupported / Stale states, contextual reason and safe next step.
  Preserve selection and sort while refreshing. Keep disabled controls
  labeled with the actual hold or capability reason.
- UPS Datacenter: affected nodes, power-source relationship, freshness and
  per-node shutdown status first; device table with charge, load, runtime,
  last observation and link to detail. For partial evidence, retain a visible
  coverage note even when a separate critical alert is shown.
- UPS node: current readings and compact trends, history with time range,
  power cuts, shutdown readiness with estimated runtime margin and
  qualifications, and configuration diagnostics. Separate monitoring state
  from shutdown readiness. Never imply that a running service proves safe
  shutdown. Display an unknown value as unknown, not 0.

The above is a design proposal; rendered native UI has not been inspected
during this review. Build changes in incremental verified slices.

## UPS-specific development sequence

| Stage | Priority | Work and acceptance |
| --- | --- | --- |
| UPS-01 | P1 | Summary integrity and local service status (this slice). Preserve settings_changed and unsafe MINSUPPLIES findings; reject duplicate device/dependency rows; invalidate retained Overview readings on failed summaries; warn for unreadable service on a known powered node. No change in schema, ACL or commands executed. |
| UPS-02 | P1 | CI: widen offline functional regression to collector, enrollment, notifications, outage log, shutdown facts, Perl ACL/route and package contracts; store test counts per SHA. |
| UPS-03 | P1 | Improve short-outage detection using observed NUT/upsmon events; correlate with poll samples, preserve idempotent event IDs, monotonic clock bounds and uncertain gaps, never replace existing NUT config or introduce a second driver. Test duplicate/reordered events, reboot and event loss with dummy-ups. |
| UPS-04 | P1 | Readiness evidence: local config warnings, observed NUT role/sign-in, expected shutdown duration vs low-battery runtime, unknown/estimated margin. Add per-node and source dependency summary with explicit incomplete topology and redundant power supplies; qualify on simulated cluster. |
| UPS-05 | P2 | Bounded hourly/day roll-ups for 30/365-day charts; retain count, min/max/mean, valid coverage, explicit gaps, no fabricated samples; migration and disk/rate limits, restart and crash tests. Preserve raw retention and original history until migration is verified. |
| UPS-06 | P2 | Native PVE notification matcher walkthrough, escalation and recovery correlation, test dry-run and deduplication; no parallel delivery service. |
| UPS-07 | P2 | UI refresh, sortable cluster power-source/dependency table, export redacted summary, responsive chart and event timeline; test labels/keyboard, both themes and languages. |
| UPS-08 | Gate | Physical UPS disconnect/reconnect, ownership change, low battery, multi-node shutdown/QEMU/LXC/HA and recovery on a dedicated approved lab. No production shutdown or UPS control added. |

The roadmap should not add an automated shutdown controller; NUT remains the
owner. A future guided configuration UX must be designed separately with
explicit admin ACL, preview, owner confirmation, backups and rollback.

## UPS-01 verification

Baseline: 55 JavaScript tests passed in the local source subset. New
regressions reproduced three failures in the cluster UI before the fix
(duplicate input, unreadable shutdown state, retained sample after refusal).
After the fix, 57 JavaScript tests passed (cluster, node, shared contract).
Python syntax parses; runtime unit tests were not executed locally because
Loguru is missing in this environment. The added read-only UPS functional
workflow is intended to run the selected Python and JS tests on GitHub.
No new package build, hardware, PVE lab, or release acceptance was performed.
