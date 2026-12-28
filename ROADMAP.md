# PVE Toolkit 0.1.0 — development roadmap

Target: Proxmox VE 9.3, Debian 13. Five standard packages and two optional packages (QA and UPS).
Version 0.1.0 was published on 2026-12-27 with the five standard packages and the optional UPS package, for lab nodes. The QA package is internal; QA campaign admission is HOLD.

## Toolkit audit and development plan, 2026-12-27

Follow [tracker #75](https://github.com/iSentinel/pve-toolkit/issues/75),
[the audit and acceptance cases](docs/reviews/TOOLKIT_AUDIT_2026-12-27.md) and
[the offline overview demo](docs/reviews/toolkit-overview-demo.html).
These stages extend DEV-01 through DEV-09. Keep the optional UPS work
under [#64](https://github.com/iSentinel/pve-toolkit/issues/64).

- [ ] DEV-10 — Fix skipped checks (#76), inconsistent shared capacity
  alerts (#77), chrony recovery (#78) and stalled reads (#79).
  Verify the existing SSH Trust repair in PR #62.
- [ ] DEV-11 — Fix inventory invalidation (#80), SR-IOV cluster and
  restore reporting (#81, #82), clock observations (#83) and disk
  scan accounting (#84). Share coverage and freshness rules.
- [ ] DEV-12 — Compare per-node observations, retain keyboard focus
  on refresh and explain unavailable actions in each workspace.
- [ ] DEV-13 — Count unique RRD contributors (#87). Measure request
  fan-out and translation overhead on 2, 8, 32 and 64 simulated nodes.
- [x] DEV-14 — Core build differences are shown during rolling updates
  (#86). The package version grows with every commit, also with equal
  commit times or a clock that was set back, and a build can be compared
  with all packages given out before (#85). Offline tests.
- [ ] DEV-15 — Qualify recovery, backup, migration, SAN paths, SR-IOV,
  RDMA and clock recovery in the lab. Retain the DEV-03 write hold.
- [ ] DEV-16 — Prototype the incident timeline, maintenance preflight
  and configuration comparison using read-only native observations.
  - [x] Maintenance preflight: the page "Maintenance check" of a node
    (operations/maintenance-check.md in the Core package). Offline tests
    and the layout check pass. Lab run on two PVE 9.3.1 nodes with a real
    QDevice, 2026-12-27 (a8f7246, repeat of the corrected cases e7e7c6c):
    install, quorum, HA, guests, backups, rights, SAN paths and only GET
    requests PASS. Nodes were rolled back and the snapshots deleted.
    NOT_RUN: a real SR-IOV adapter, a real UPS, a failed verification of
    a backup, and a stopped QDevice in a cluster of three or more nodes.
  - [ ] Incident timeline and configuration comparison: not started.

Code review and hardware acceptance have separate outcomes. No stage
here lifts the publication, QA or Virtual NVMe write holds.

### Order of the new features (owner, 2026-12-27)

The plans [#99](https://github.com/iSentinel/pve-toolkit/issues/99),
[#105](https://github.com/iSentinel/pve-toolkit/issues/105) (ST-01–16) and
[#106](https://github.com/iSentinel/pve-toolkit/issues/106) (VM-01–12) are
all accepted. The goal is a strong add-on for the management of storage
and virtual machines that adds useful functions which Proxmox VE does not
have. The owner started the read-only storage and VM work on 2026-12-28.
Later operations still require their own qualification. The order:

1. Disk health history (#99, part of ST-08).
   - [x] The page "Disk health" of a node reads the files that smartd of
     PVE writes (operations/disk-health.md in the Core package). No
     service and no database of the Toolkit. Offline tests pass. NOT_RUN:
     a node with real disks; the lab nodes are virtual machines, where
     smartd does not start. Used life of SATA disks is not in the files.
2. Storage, read-only: dashboard and node comparison (ST-01, ST-02), then
   advisor, dependencies and multipath (ST-03 to ST-05).
   - [x] #109 and #110 provide the first node dashboard, guest references
     and cross-node comparison. Guest coverage and SAN identity are partial.
   - [ ] ST-03 started. Configuration advisor covers literal alias candidates,
     capacity, placement, plugin and SAN findings. Continue with dependency
     evidence, MTU, policy, thin metadata, backup and snapshot checks.
   - [ ] ST-04 started. Disk dependencies follows one VM or CT through
     current slots, pending changes and up to 16 recent snapshots to visible
     storage and explicit LVM base connections. Guest services now covers
     HA placement, visible replication configuration and explicit disk
     exclusions. Physical paths, host consumers, actual sync results and
     backup jobs remain open.
   - [ ] ST-05 started. Multipath separates observed DM/ALUA and native
     NVMe ANA access by volume from controller and session counts. It now
     shows NVMe I/O policy, controller timers and iSCSI/iSER recovery
     timers. Verified DM legs now include SCSI command timeouts, expected
     path counts and explicit PVE retry settings. Effective daemon policy,
     additional transport timers and shared failure domains remain open.
3. VM Manager, read-only: inventory, device views, diff engine (VM-01 to
   VM-03), then the creation planner (VM-04).
   - [ ] VM-01 started. Select a QEMU guest for current and pending settings,
     runtime, visible storage slots, installed versions and VM permissions.
     Schema-specific capability checks and destination evidence remain open.
   - [ ] VM-02 started. Inspect devices correlates Virtual NVMe namespaces,
     SR-IOV assignments and visible storage. Named PCI mappings, physical
     controller identification and hardware qualification remain open.
   - [ ] VM-03 started. Preview CPU and memory compares current, pending
     and proposed values locally. It checks locks, templates, vcpus and
     balloon limits and shows HA and replication dependencies. An optional
     destination now adds native migration preconditions, CPU and memory
     figures, visible storage and SAN comparison. Static huge page budgets
     use per-node free counts and display observed VF counts. Installed
     schema, hotplug, reservations, actual device placement and lifecycle
     qualification remain open.
   - [ ] VM-04 started. The node-level VM creation planner offers four
     editable profiles, native VMID checks, firmware, CPU, NUMA, memory,
     disk, bridge and VLAN proposals. It checks one host and visible
     storage including explicit LVM base paths. Next steps include media,
     machine versions, additional disks, PCI mappings, boot order, guest
     agent, cloud-init, multiple destinations and the final diff.
4. Storage connect preflight and backend coverage (ST-06 to ST-10).
5. Changes: VM creation and edits, VF assignment (VM-05 to VM-09) and
   storage maintenance (ST-12), each after its own lab qualification.

The maintenance check also reads the Toolkit paths of NVMe/RDMA and iSER
on every online node (review note in #99): a storage with a lost path is
named with its node, and a missing report is Unknown. Offline tests with
made-up answers pass; NOT_RUN on lab nodes and with RDMA adapters. Release integrity
(#99) is done before the next published version. The Virtual NVMe write
hold stays (VM-10). ST-16 needs real hardware.

## Current source and architecture
- [x] Product-specific package metadata, version, names, UI and private proxy routes.
- [x] Native-first observation workspace, storage inventory and diagnostic delegation.
- [x] Independent package ownership boundaries; no automatic adoption or removal of foreign configuration.
- [x] Current-state documentation and independent QA source scope.
- [ ] Audit remaining internal generic names and dormant/unreachable lifecycle and QA code; retain explicit refusal until qualified.
  - [x] Unreachable code outside SR-IOV and QA is removed (2026-12-26, about 900 lines): the Core modules `fencing.py`, `remote_block.py` and `inventory_cache.py`, which nothing imported; the command `pve-toolkit-fencing-fence-agent-proof`, whose only consumer was `fencing.py`, with its `Suggests: fence-agents`; functions without any caller in `performance.py` (start and stop of measurement servers), Time Sync `guest_time.py` and `task_runner.py`, the Virtual NVMe engine, and the second node-level route `register_into_nodes()` of `VirtualNVMe.pm`. No reachable behavior changed; offline tests only.
  - [ ] Still to decide: code that only tests call (the Performance listener functions, the support bundle jobs of `suite_support.py`, the Time Sync `logs_support.py`). It belongs to features on HOLD and is kept until they are qualified or dropped.
  - [x] SR-IOV: the package is written for one adapter family (module `mellanox.py`, dependency `mstflint`, vendor names in texts). The owner keeps it as an explicit exception to the rule "no vendor-specific integration" (2026-12-26, ENGINEERING_RULES.md).
  - [x] SR-IOV: unreachable Python code is removed (2026-12-26, about 1600 lines): the modules `workflow.py`, `ui.py`, `preflight.py` and `support.py`, the writer of per-interface boot services in `service.py`, and single functions and constants that nothing called. The command `pve-toolkit-sriov` stays and still answers that it is retired. The dependency `python3-rich` is dropped. Offline tests.
  - [x] SR-IOV: lab install of that change (2026-12-27, af8dcd1, two PVE 9.3.1 nodes, no adapter). Upgrade over the earlier packages, `dpkg --audit`, absence of the removed files, import of all 42 modules, the daemon and the boot restore service after a reboot, the read-only commands of `pve-toolkit-sriovctl`, the read-only API routes and all pages in a real browser in English and Russian: PASS. The old command answers that it is retired when an adapter or `--interactive` is given; without arguments it prints its usage hint and exits with code 2, as before. Work with a real adapter: NOT_RUN. Nodes were rolled back and the snapshots deleted.
  - [x] SR-IOV, found in that run and present before the change, now fixed: a request for a snapshot that does not exist answers 404 instead of 500; missing IOMMU parameters or kernel modules no longer show "Host reboot required", because a reboot does not add them. The notice still appears when configured boot parameters are not active yet and after the preflight repair has changed the boot files. Offline tests.
  - [x] Lab repeat of both fixes (2026-12-27, af8dcd1 with the two fixes, two PVE 9.3.1 nodes, no adapter, real browser, English and Russian). No notice while IOMMU parameters and modules are missing, and the Preflight tab still lists them: PASS on both nodes. After the preflight repair on one node the notice appears with its reasons and is gone after the reboot: PASS. Readiness and plan of a snapshot that does not exist answer 404: PASS on both nodes; with an existing backup folder checked on one node. No traceback in the daemon journal. Reboot reasons of adapter firmware and a restore with an unknown snapshot id: NOT_RUN. Nodes were rolled back and the snapshots deleted.
  - [ ] SR-IOV: `JobManager.recovery_observation()` is called only by tests. Fields of result records that only the API output carries were left alone. The browser files of the package were not scanned; they are being changed for the status contract.
  - [ ] QA add-on: reviewed (2026-12-26), nothing removed. Its command line tools answer `QA_MIGRATION_PENDING` before any work, so most of their helper functions cannot be reached (about 260 names in 30 files, 6300 lines). Removing them or keeping them for the planned migration is the owner's decision.
- [ ] Validate all bundled code rights, licenses and third-party notices before any distribution. Owner statement, licence choice and package `copyright` files are recorded under PRV-4; the final review before distribution is still open.
- [x] Install hold lifted for the five standard packages on lab nodes (2026-12-15). Publication, the optional QA package and QA campaign admission stay on hold.
- [x] Core preinst checks Debian 13, Proxmox VE 9.3–9.x, free space and PVE file sizes, also for direct dpkg; the installer records a root-only receipt and staged DEBs before changing packages and resumes only a recorded interrupted run. Lab run on PVE 9.3.1 (PR 10, 2026-12-17): supported and unsupported host, full install, resume after an interrupted run, missing receipt and unsafe state folder PASS on one lab node at the merged head; the earlier head also ran on both nodes.
- [x] Repeated install, reinstall, PVE package replacement, interrupted-install recovery, upgrade, reboot and purge on the two lab nodes with the committed entry points (combined PR 6 + PR 7 run, 2026-12-15).

## Safety and native integration
- [x] Stage 96B-A: implement bounded Perl capture and offline unknown-outcome/rollback guards; see docs/VNVME_CAPTURE_BOUNDARY.md.
- [ ] Complete Stage 96B: Bound Virtual NVMe Perl `_run_helper`, `_helper_version`, `_run_logged` before line accumulation; qualify nested process cleanup, explicit deadlines and cancellation. Propagate unknown mutation outcomes; no automatic replay, rollback or recovery release on uncertainty. In the code all three helpers use the bounded capture (60 s, 2 MiB; 5 s for the version) and report an unknown outcome; the qualification on a lab node is what remains.
- [x] Stage 96B-B1: match native worker SIGQUIT cancellation; verify fresh read-only cgroup observation (read-only mount, containment not verified). Complete grouped regression.
- [x] Native task first slice: verify installed PVE 9.3.1 source contracts; bind Virtual NVMe callback UPID to process, owner and VM; refresh ACL and placement, recheck backing access; validate task status owner in UI. See docs/NATIVE_TASK_REVIEW.md.
- [x] Stage 96B-B2: bind Core directed SSH worker to native UPID, process, caller and fresh node/peer ACL; reconcile current and historical worker types in deferred refresh. Offline tests passed.
- [x] Stage 96B-B3: refuse public Virtual NVMe writes at REST, worker submission/dispatch, CLI and UI until durable recovery is qualified. Read-only repair preview remains available.
- [x] Stage 96B-C1: offline-only canonical intent and held outcome validation; bind operation, native task, VM, owner, config/backing/request digests. Refuse ambiguous records; no persistence, replay, rollback or release authority.
- [x] Stage 96B-C2: guard nonempty native Virtual NVMe activation, including boot/pre-start and direct activation helper; bulk failure is an error. Unmanaged/empty activation no-op remains. Offline regression only.
- [x] Stage 96B-C3: offline comparison of exact-schema cluster observation claims; no authority/freshness grant.
- [x] Stage 96B-C4: in-memory create-only publication and readback model; conflicts and missing readback remain held. No native writer.
- [x] Stage 96B-C5A: bounded read-only native lab preflight; report prerequisites without granting authority. Single-node host observation is not a qualified lab.
- [x] Stage 96B-C5B: exact-candidate evidence matrix and bounded byte integrity verification, offline only.
- [x] Stage 96B-C5C: verify two externally pinned, role-separated Ed25519 signatures over candidate/manifest/challenge; offline signature matching only.
- [ ] Stage 96B-C5: actual isolated multi-node lab qualification, signed evidence review, native fencing, publication, crash/quorum tests and delegated cgroup remain unqualified.
- [ ] Finish native task/UPID qualification: cross-worker state changes and a worker killed while it runs. Live non-root and token tests of the Time Sync task (owner, token, result, log, refusal for other users) PASS on the lab, 2026-12-23; see docs/LAB_QUALIFICATION_2026-12-23.md.
- [ ] Qualify actual pmxcfs mount/quorum, cross-node concurrency, backing-device identity, backup durability, recovery state and failure/crash handling. Virtual NVMe transfer and migration remain held.
- [x] Stage 96B-D1: offline SR-IOV indexed PF/VF identity, independent MAC readback, same-count drift refusal, reviewed no-op guard and retained receipt identity checks; see docs/SRIOV_RESTORE_REVIEW.md.
- [x] Stage 96B-D2: fresh persisted scope and independent runtime MAC observation; report count drift, MAC drift, held or unknown evidence without advertising automatic repair. Validate MAC-only reviewed plans in UI; offline regression.
- [x] Stage 96B-D3: enforce cooperating root-local intent admission for bulk restore, reject foreign-node receipts and implicit preflight restore; check marker identity before guarded writes/completion; stop on failed PF and retain uncertain outcome. Offline regression only.
- [x] Stage 96B-D4A: strict boot oneshot observation, offline guest impact model including retained VF identity, no start authority; grouped regression and private DEB checks.
- [x] Stage 96B-D4B (offline slice): union resolved current/effective pending PCI claims; reject conflicting PF/VF identity; review current/pending hook identity against pinned candidate bytes without granting authority.
- [x] Stage 96B-D4C (partial read-only slice): inspect installed native PCI parser/selection and pending contracts; probe direct BDF and conflicting host/mapping rejection. Project all native alternatives and incomplete/foreign-node claims without reservation or authority.
- [x] Stage 96B-D4 and D4C on emulated adapters (2026-12-26, one node): VF changes, count and MAC drift, restore from the page and at boot, a missing adapter, an interrupted restore, VMs with a VF directly and through a mapping at manual start and at boot. PASS after repairs; firmware SIMULATED. Results and limits: docs/SRIOV_RESTORE_REVIEW.md, "Run on emulated adapters".
- [x] RDMA inventory and pages on Soft-RoCE over an emulated adapter (2026-12-26): PASS; see docs/RDMA_INVENTORY.md. Real RDMA hardware, InfiniBand and RDMA between two nodes NOT_RUN.
- [ ] Stage 96B-D4C: verify native PCI mapping/pending/migration resolution, explicit hook ownership and HA/migration evidence on an authorized isolated lab (manual start, start at boot and reboot PASS on emulated adapters); see docs/SRIOV_RESTORE_REVIEW.md.
- [x] Stage 96B-D4D: restore oneshot ordered before `pve-guests` and `pve-ha-lrm` with a 600 s bounded wait; order only. Lab probe on one virtual test node: success, failure and timeout PASS; HA guest start and retained intent after a real failed or timed-out restore PASS; uninterruptible-I/O SIGKILL path NOT_RUN.
- [ ] Stage 96B-D4: qualify systemd boot/guest startup ordering and failure policy, per-PF durable recovery, competing writers and real adapter/reboot behavior. `Before=pve-guests.service` alone is not a failure gate.
- [ ] Validate SR-IOV recovery/restore transaction completion, native hardware ownership, reboot behavior, backup identity and external writers. Do not release unqualified barriers.
- [x] Stage 96B-E1: corroborate native Time Sync task status owner, including split token ID; inconsistent or incomplete owner fields withhold results. Offline regression only.
- [x] Stage 96B-E2 (offline slice): bounded peer network I/O, strict JSON and HTTP framing, bounded membership lookup and repeated selected address/leaf checks; local TLS and socket tests. No live peer rotation/freshness qualification.
- [x] Stage 96B-E3 (offline slice): create-only initial publication, synced readback, retained byte/inode identity checks before terminal transition and after native observation, repeated ACL checks, bounded logical capacity admission. No deletion or replay.
- [ ] Stage 96B-E3: qualify actual filesystem support, boot persistence, external writers, crash/power-loss behavior and retention policy.
- [x] Stage 96B-F1 (offline slice): publish background reservations create-only; bind worker claim/terminal and spawn-error publication to exact bytes, file/directory identity and current worker incarnation; corroborate publication readback. Targeted regression, no live measurement.
- [x] Stage 96B-F2A (offline slice): corroborate synced cancellation marker and retained reservation; repeat snapshot after job status observation. No intent removal or replay.
- [x] Stage 96B-F2B (offline slice): pin worker execution claim for cancellation observations; publish listener reservations create-only; bind claim, child association and readiness to retained snapshots.
- [x] Stage 96B-F2C (offline slice): bind lease supervision to the exact associated snapshot and pinned directory; corroborate reconciliation reports, latch observed cancellation identity, and withhold ambiguous late cancellation outcomes.
- [ ] Stage 96B-F2C: qualify actual process containment, unobserved cancellation races, external writers and crash durability. See docs/PERFORMANCE_RECONCILIATION_REVIEW.md.
- [x] Repeat full grouped regression against F2C: 701 Python tests, 387 subtests, 97 JavaScript tests; six reproducible packages and six disposable refusal probes. Offline only.
- [ ] Qualify Time Sync task reconciliation, peer TLS/authentication, retention admission and host/guest operation ownership; guest configuration writes remain disabled.
- [ ] Qualify Performance listener and process containment, durable cancellation, startup recovery, resource limits and explicit retention. Do not execute a measurement without qualified admission.
- [x] Stage 96B-G1 (offline slice): corroborate membership and selected SAN reference path, WWID, size and reported link after bounded fan-out; cap observations at 32 nodes, four concurrent GETs and a common 45-second acceptance budget. No write authority.
- [x] Repeat grouped regression against G1: 710 Python tests, 395 subtests, 97 JavaScript tests; six reproducible packages and six disposable refusal probes. Offline only.
- [x] Stage 96B-G2 (offline slice): corroborate full selected configured-storage observation and membership with common 45-second acceptance budget; preserve redaction and synchronize installed CLI.
- [x] Repeat grouped regression against G2: 719 Python tests, 401 subtests, 97 JavaScript tests; six reproducible packages and six disposable refusal probes.
- [x] Stage 96B-G3 (offline plus installed-source review): validate required native SAN row fields and projected metrics, redact identities/raw fields, support optional host identity and bound aggregate observation age to 45 seconds. No live nonempty inventory qualification.
- [x] Stage 96B-G4 (offline slice): align native SAN inventory UI minimum row validation, optional status fields and duplicate identity handling; preserve read-only routes and redaction.
- [x] Repeat grouped regression against G3/G4: 726 Python tests, 418 subtests, 99 JavaScript tests; six reproducible packages and six disposable refusal probes.
- [x] Stage 96B-G5 (offline slice): corroborate selected local/SAN records and local children within a shared 45-second budget; compare reported positive capacities, classify redacted per-path/checker/ANA evidence, reject duplicate path labels and inconsistent counts. Preserve every non-authority flag.
- [x] Repeat grouped regression against G5: 736 Python tests, 423 subtests, 99 JavaScript tests. Runtime trees unchanged; package build/refusal evidence carried from G3/G4, not rerun.
- [x] Stage 96B-G6A (offline slice): expose endpoint visibility without inferring absence or ACL clearance; preserve positive/adverse usage, partition, capacity and path evidence from initial and final projections. Five new tests and four subtests.
- [x] Repeat grouped regression against G6A: 741 Python tests, 427 subtests, 99 JavaScript tests. Runtime trees unchanged; package evidence remains historical.
- [ ] Stage 96B-G6: qualify native ACL and partial observations. Installed PVE 9.3.1 source review confirms distinct local/SAN permission checks and VM.Audit-dependent guest ID redaction. No non-root test or actual SAN GET executed. See docs/SAN_OBSERVATION_REVIEW.md.
- [x] iSCSI and NVMe/TCP on the two-node lab with two target VMs, 2026-12-24: connect, access control, data, target restart and reboot, native SAN routes. See the lab run in docs/SAN_OBSERVATION_REVIEW.md.
- [x] SAN with two paths on the two-node lab, 2026-12-26: iSCSI with multipath and NVMe/TCP over two separate networks, loss of one and of both paths, target reboot, unequal NVMe paths, a guest disk on LVM, rights of non-root users and a token (docs/SAN_OBSERVATION_REVIEW.md, "Lab run with two paths"). It found that the overview did not show lost paths and warned about healthy iSCSI and NVMe-oF storages; fixed, repeat on the lab PASS (894088e).
- [x] Storage over NVMe/RDMA, and iSER as an experiment that is off by default: two storage types in pve-toolkit-storage, connected before guests start and again after a loss. Checked on one PVE 9.3.1 virtual machine with software RDMA; iSER crashes the kernel when all paths are lost. Results: docs/RDMA_STORAGE.md.
- [x] Storage over NVMe/RDMA on the two lab nodes with a virtual machine on the volume (losses of 30 s, 10 min and 1 h, one path, storage and node restart, migration, PVE update): PASS with software RDMA; see docs/RDMA_STORAGE.md.
- [ ] Storage over RDMA on real adapters. NOT_RUN.
- [ ] SAN hardware: controllers and failover of a real storage system, unequal iSCSI paths (ALUA), Fibre Channel, real switches and speed. The lab uses virtual machines as targets and proves none of these. NOT_RUN, waits for hardware.
- [x] Storage inventory shows connection states, so a lost connection, a target without volumes and a node that does not answer are visible. Offline tests and the browser run on a lab node with broken connections pass.
- [ ] Validate native SAN device schemas, non-root ACL, device identity, actual active paths, RDMA and advanced transport gaps. Native PVE owns native storage operations; Toolkit provisioning is advisory only.
- [ ] Stage 96B-H1: review held Core integration rollback; validate exact path allowlist, original and candidate byte identities, stable file observations and reject foreign changes. Initial source review only; see docs/INTEGRATION_ROLLBACK_REVIEW.md.
  - [x] Rollback of the installed code (2026-12-26, offline tests): the snapshot digest describes the saved copy; restore accepts only plain files, the patched PVE files and numbered copies without repeats, checks every copy against its digest, stages all files and checks them again before it changes anything, and replaces each file in one step. Lab run on one PVE 9.3.1 node (2026-12-26, 55f4ea6): repeated install keeps the bytes, rollback leaves no temporary file and restores the stock files after a fresh install, a damaged copy is refused and changes nothing, removal gives the stock files: PASS. The rollback does not restart the PVE services; it now prints the command (offline test).
  - [ ] Still open: proof of ownership beyond the markers, a writer that changes a PVE file during a refresh, a crash between the replacements of two files, and a rollback to bytes of an older PVE package.
- [x] Stage 96B-H1A (offline slice): exact four-anchor bounded canonical rollback manifest, pinned digest and supplied backup/candidate byte checks, repeated file identity claims, held classifications only.
- [x] Stage 96B-H1B (offline slice): restricted exact UI insertion review, unique bootstrap reference and ordered marker pair; reject drift without granting ownership or mutation.
- [x] Repeat full grouped regression against H1A/H1B: 757 Python tests across 95 files, 466 subtests, 99 JavaScript tests; runtime trees unchanged, historical package evidence not rerun.
- [x] Stage 96B-H2A (offline slice): verify a detached Release signature using pinned keyring and signing fingerprint, explicit repository/time scope, signed index digest and exact package digest; no independent trust or live authenticity claim.
- [x] Stage 96B-H2B (offline slice): verify same DEB control identity, restricted bounded ar/tar layout and unique regular pinned anchor member; real synthetic dpkg-deb xz/gzip fixtures; no extraction or authority.
- [x] Repeat full grouped regression against H2A/H2B: 768 Python tests across 96 files, 491 subtests, 99 JavaScript tests; runtime trees unchanged.
- [ ] Stage 96B-H2: independently qualify actual upstream key/time trust, InRelease, index acquisition, installed anchor identity and repository/package format compatibility. Historical APT cache and synthetic signatures are not live provenance evidence.
- [x] Stage 96B-H3A (offline slice): bounded summary-only gzip/USTAR codec, exact canonical manifest, pinned archive SHA-256, three fixed structured sections and no extraction or authority.
- [x] Stage 96B-H3B (offline slice): compare pinned generation/name/digest and two supplied private regular-file identity claims; all outcomes held, no historical discovery or cleanup.
- [x] Grouped regression against H3A/H3B: 783 Python tests across 98 files, 541 subtests, 99 JavaScript tests; targeted rerun after style cleanup 17 tests / 57 subtests; runtime trees unchanged.
- [x] Stage 96B-H3C (offline slice): bounded canonical job records, pinned caller/node/generation/job and worker incarnation, create-only reservation evidence, retained claim and sequential held transitions.
- [x] Stage 96B-H3D (offline slice): model create-only cancellation intent with final job corroboration and project held polling state; changed or missing marker evidence remains unknown.
- [x] Grouped regression against H3C/H3D: 800 Python tests across 99 files, 600 subtests, 99 JavaScript tests; affected common group rerun after final cancellation corroboration and style fixes. Runtime trees unchanged.
- [x] Stage 96B-H3E (offline slice): compose pinned completed job and worker, repeated job/cancel snapshots and two named generation/digest-bound archive observations; validate summary codec and retention identity; reject aliasing; no actual collection, persistence or download authority.
- [x] Grouped regression against H3E: 808 Python tests across 100 files, 625 subtests, 99 JavaScript tests; affected common group rerun after style cleanup; runtime trees unchanged.
- [ ] Stage 96B-H3: narrow support archive manifest, allowlisted summaries, aggregate bounds, retention ownership and no automatic historical cleanup. Initial source review completed; see docs/SUPPORT_ARCHIVE_REVIEW.md.
- [ ] Reduce remaining PVE-owned integration hooks; authenticate pristine package inputs, verify explicit ownership and deterministic patch/rollback without changing foreign state.
  - [x] The number of patched PVE files is at the accepted minimum (checked in the code on 2026-12-26): `index.html.tpl`, `Nodes.pm`, `Qemu.pm` and `VZDump/QemuServer.pm`, each with a dpkg trigger. `Storage/Scan.pm` and `APIServer/AnyEvent.pm` are only cleaned of blocks that old releases left. A further cut needs a native PVE hook that can refuse an operation; none exists in PVE 9.3 (docs/NATIVE_API_INTEGRATION.md).
  - [ ] Still open: authenticated pristine package inputs and the rollback review of Stage 96B-H1.
- [ ] Design separately authorized, bounded support archive collection and retention; current visible observation exports are not support bundles.
- [ ] Complete QA disposable-resource admission and qualification workflow without relying on historical reports.
- [ ] Stage 96B-I1: initial QA disposable-resource admission review completed; define exact pinned resource/approval and bounded retained receipt models, separate inventory from authorization, corroborate topology. See docs/QA_DISPOSABLE_ADMISSION_REVIEW.md.

- [x] Stage 96B-I1A (offline slice): bounded canonical disposable-resource scope, pinned lab/campaign/round/candidate, exact typed locators and identity digests, separate pinned approval claim and repeated resource claims; no live ownership or authority.
- [x] Stage 96B-I1B (offline slice): exact pinned receipt and generation, unique per-node jobs, conservative reset/retirement and repeated native census claims; no actual receipt or quorum authentication.
- [x] Grouped regression against I1A/I1B: 824 Python tests across 102 files, 669 subtests, 99 JavaScript tests; affected common group rerun after final reset guard and style fixes. Runtime trees unchanged.
- [ ] Stage 96B-I1C: initial source review of individual QA job evidence, prewrite refusal, exact provenance, worker and partial reset; see docs/QA_DISPOSABLE_ADMISSION_REVIEW.md.

- [x] Stage 96B-I1C (offline slice): reconcile terminal receipt with independently pinned provenance and exact repeated per-node job claims; distinguish prewrite refusal and adverse/unknown worker outcome. No actual job authentication.
- [x] Stage 96B-I1D (offline slice): review first single-node reset transition against exact before/after receipts and repeated pinned workspace/archive claims; no reset or release authority.
- [x] Grouped regression against I1C/I1D: 840 Python tests across 104 files, 699 subtests, 99 JavaScript tests; runtime trees unchanged.
- [ ] Stage 96B-I1D: qualify subsequent reset steps, partial writes, recovery and actual workspace/job ownership on isolated lab; no automatic replay.
- [ ] Stage 96B-I2: initial source review of bounded native probes and runner report freshness/identity; see docs/QA_DISPOSABLE_ADMISSION_REVIEW.md.

- [x] Stage 96B-I2A: bound installed read-only QA JSON readiness probe with exact command allowlist, byte/row/time budgets, strict JSON and generic errors; synthetic direct children only.
- [x] Stage 96B-I2B (offline slice): bind pinned runner invocation/report and repeated exit/output claims to I1C terminal evidence; no actual runner authentication or execution.
- [x] Grouped regression against I2A/I2B: 856 Python tests across 106 files, 727 subtests, 99 JavaScript tests; six reproducible DEBs and six disposable refusal probes, only QA package changed.
- [x] Stage 96B-I2C (offline tested runtime slice): bound exact six-package dpkg-query capture and strict row parsing; withhold disposable VM eligibility, reject malformed VM rows and pending package configuration.
- [x] Stage 96B-I2D (offline tested runtime slice): validate visible native node status and repeat visible census within shared checklist budget; no proof of full membership, quorum or ACL.
- [x] Grouped regression against I2C/I2D: 868 Python tests across 107 files, 759 subtests, 99 JavaScript tests; six reproducible DEBs and six disposable refusal probes, only QA package changed.
- [ ] Stage 96B-I2E: separate read-only qa_support native acquisition from held support archive mutations; qualify runner output/report identity, bounded progress files and containment. Initial source review only.

- [x] Stage 96B-I2E (offline tested runtime slice): exact four GET routes and parameter shapes, bounded strict JSON capture, strict visible node census; remove generic QA support/admission command dispatch, explicitly hold native mutation bridge and legacy archive collection before I/O.
- [x] Stage 96B-I2F (runtime refusal slice): refuse unbound runner result/progress and direct legacy worker/runner invocations before I/O; preserve retained state. This is not replacement runner qualification.
- [x] Grouped regression against I2E/I2F: 881 Python tests across 108 files, 796 subtests, 99 JavaScript tests; six reproducible DEBs and six disposable refusal probes, only QA package changed.
- [ ] Stage 96B-I2G: bound retained QA job file acquisition and enumeration, reject unstable or malformed entries, distinguish unavailable state from absence, review historical cleanup ownership. Initial source review completed. No automatic cleanup authorization.
- [x] Stage 96B-I2G (offline tested runtime slice): bounded private retained record acquisition and complete scan, strict critical fields, metadata/entry/namespace corroboration, fail closed on malformed/unavailable state; no lifecycle authority.
- [x] Stage 96B-I2H (runtime refusal slice): refuse legacy persistence, cancellation, stale repair, terminal publication and reset before I/O; retain historical records, maintenance observation only.
- [x] Grouped regression against I2G/I2H: 889 Python tests across 109 files, 810 subtests, 99 JavaScript tests; six reproducible DEBs and six disposable refusal probes, only QA package changed.
- [ ] Stage 96B-I2I: coherent aggregate status and removal guard; initial source review completed. Keep lifecycle HOLD; no live workspace access or purge authorization.
- [x] Stage 96B-I2I (offline tested runtime slice): project local active/archive/latest from one complete retained scan, disclose multiple active claims; refuse local and cluster removal before I/O. No cluster atomicity or lifecycle authority.
- [x] Stage 96B-I2J (runtime refusal slice): refuse direct legacy launch, reservation, registration, shared admission start/reset, archive admission, process signalling, writable locks and unqualified publication/log rotation. No replacement runner or cleanup authorization.
- [x] Grouped regression against I2I/I2J: 895 Python tests across 110 files, 828 subtests, 99 JavaScript tests; six reproducible DEBs, 287 payload files, six disposable refusal probes, only QA package changed.
- [ ] Stage 96B-I2K: shared receipt and compatibility acquisition; initial source review completed. Qualify stable receipt/schema and pmxcfs semantics, archive request identity, bounded package/manager/manifest/payload observations and coherent automation capability projection.
- [x] Stage 96B-I2K (offline runtime slice): bounded stable shared receipt projection, archive request/job claim corroboration, bounded package/manager/manifest/payload observation and single local status for automation. No pmxcfs authenticity or atomicity.
- [x] Grouped regression against I2K: 904 Python tests across 111 files, 841 subtests, 99 JavaScript tests; six reproducible DEBs, 288 payload files, six disposable refusal probes, only QA package changed.
- [ ] Stage 96B-I2L: standalone QA recovery helper boundary; initial review completed. Refuse unqualified direct reservation publication and native Perl wrapper, then audit other independently callable maintenance tools.
- [x] Stage 96B-I2L (runtime refusal slice): standalone Python and Perl reservation recovery refuse before native locks, process inventory and state I/O; preserve help and legacy argument shape. No replacement recovery qualification.
- [x] Stage 96B-I2M (runtime refusal slice): standalone GitLab upload helper and CLI refuse before artifact, credential or network access; no publication authority.
- [x] Grouped regression against I2L/I2M: 910 Python tests across 112 files, 848 subtests, 99 JavaScript tests; six reproducible DEBs, 288 payload files, six disposable refusal probes, only QA package changed.
- [ ] Stage 96B-I2N: qualification dispatcher and native authority boundary; initial source review completed. Audit direct internal-action command dispatch, unbounded capture, baseline history writes, standalone authority and publication manifest paths; keep admission held.
- [x] Stage 96B-I2N (runtime refusal slice): hold direct dispatcher, automatic baseline selection, direct runner and finalization, standalone native authority and publication wrapper; return explicitly held manifest without artifact acquisition. No replacement native ACL or runner.
- [x] Grouped regression against I2N: 917 Python tests across 113 files, 858 subtests, 99 JavaScript tests; six reproducible DEBs, 288 payload files, six disposable refusal probes, only QA package changed.
- [ ] Stage 96B-I2O: standalone evidence/workspace mutation and archive acquisition; initial source review completed. Review fragment import/export, campaign prepare/seal, bundle and promotion; scope PVE9 only, bounded acquisition, exact identity and no partial publication. See docs/QA_DISPOSABLE_ADMISSION_REVIEW.md.
- [ ] Stage 96B-I2E/I2F follow-up: qualify native response provenance, full membership/quorum, actual runner capture/progress/invocation binding and containment on isolated lab; keep mutation bridge and worker execution held.

## Qualification and delivery
- [ ] Fresh source, unpacked DEB, archive and sensitive-data audits; verify reproducibility and exact package contracts.
  - [x] Interim run on d2f3cae (2026-12-26), not the release candidate: the release form of the privacy audit over all refs with gitleaks 8.30.1 and all seven built packages PASS (59 warnings, all `identity-legacy` for commits before the baseline); seven packages reproducible; payload audit without collisions. Repeat on the exact candidate.
- [x] Lab acceptance on two PVE 9.3.1 nodes, 2026-12-23: permissions of all 101 Toolkit routes for non-root users and tokens, Time Sync tasks, service failure and recovery, node reboot, a real `qemu-server` update, browser and themes. See docs/LAB_QUALIFICATION_2026-12-23.md.
- [ ] Remaining acceptance: hardware (SR-IOV adapter, SAN, UPS), quorum and power loss, Virtual NVMe durable recovery, the native storage matrix in docs/NATIVE_ACL_QUALIFICATION.md and the REVIEW items of the lab run. Offline regression does not substitute for these.
- [x] Prepare a new local repository with a single root commit and audit its source export. No remote publication authorized.
- [ ] Separate review of historical library, prior repository and server files; no deletion or migration by this source checkpoint.
- [ ] Exact candidate digest and explicit release approval after all safety, rights and lifecycle gates pass.

Current checkpoint and test scope: `RESUME.md`. Current state and admission boundaries: `docs/FRESH_STATE_REVIEW.md`.

## Stage 96B-I2O / I2P checkpoint
- [x] Stage 96B-I2O (offline tested runtime slice): inspect independently digest-pinned PVE9/0.1.0 fragment bytes with bounded single gzip stream, exact regular USTAR headers, unique manifest and strict JSON payload digests; refuse legacy path read/import/export, standalone campaign, evidence bundle and promotion operations before workspace I/O. No extraction or lifecycle authority.
- [x] Grouped regression against I2O: 926 Python tests across 114 files, 915 subtests, 99 JavaScript tests; six reproducible DEBs, 288 payload files, six disposable refusal probes, only QA package changed.
- [ ] Stage 96B-I2P: remaining independent workspace configuration and fault campaign entry points. Initial source review completed; separate pure planning from bounded observations and state mutation, remove retired platform scope from replacement workflow. See docs/QA_DISPOSABLE_ADMISSION_REVIEW.md. No native execution.

## Stage 96B-I2P / I2Q checkpoint
- [x] Stage 96B-I2P (offline tested runtime slice): preserve pure PVE9 72-case inventory with explicit held admission; refuse legacy workspace configuration, unbounded direct fault dispatch, baseline persistence, session reconciliation and module campaign operations before state or host I/O. No live qualification or replacement execution.
- [x] Grouped regression against I2P: 932 Python tests across 115 files, 945 subtests, 99 JavaScript tests; six reproducible DEBs, 288 payload files, six disposable refusal probes, only QA package changed.
- [ ] Stage 96B-I2Q: standalone preflight/lifecycle evidence boundary. Initial source review completed. Replace arbitrary native command acquisition with the existing bounded read-only patterns, constrain output publication and qualify lifecycle identity and evidence completeness before considering authority. No live execution or historical rewrite. See docs/QA_DISPOSABLE_ADMISSION_REVIEW.md.

## Stage 96B-I2Q / I2R checkpoint
- [x] Stage 96B-I2Q (offline tested runtime refusal and claim review): hold standalone preflight acquisition and report writes, lifecycle state acquisition/publication, historical capture/retry/repair and direct batch session status; restrict platform to PVE9 and review complete ordered digest-pinned phase claims without I/O. No replacement native preflight collector, lifecycle authority or authenticated observation contents.
- [x] Grouped regression against I2Q: 939 Python tests across 116 files, 983 subtests, 99 JavaScript tests; six reproducible DEBs, 288 payload files, six disposable refusal probes, only QA package changed.
- [ ] Stage 96B-I2R: independent SR-IOV, Time Sync and Virtual NVMe qualification acquisition and baseline evidence. Initial source review completed. Bound acquisition, exact identity and independent provenance; reuse existing runtime contracts and preserve historical state. No native execution. See docs/QA_DISPOSABLE_ADMISSION_REVIEW.md.

## Stage 96B-I2R / I2S checkpoint
- [x] Stage 96B-I2R (offline tested runtime refusal and byte review): hold standalone SR-IOV, Time Sync and Virtual NVMe native and historical acquisition and output; preserve CLI help. Reuse I1A scope and reconcile supplied complete ordered module phase claim digests with bounded exact observation bytes for one typed resource; no native semantics, authority, or replacement collector.
- [x] Grouped regression against I2R: 946 Python tests across 117 files, 1025 subtests, 99 JavaScript tests; six reproducible DEBs, 288 payload files, six disposable refusal probes, only QA package changed. Incomplete common-group run excluded, split groups passed.
- [ ] Stage 96B-I2S: aggregate acceptance and frozen field summary. Initial source review completed; review unbounded manifest and matrix reads, self-digest sealed pair acceptance, directory enumeration, unverified positive summary flags and obsolete platform scope. Reuse existing evidence contracts; no native execution or historical rewrite. See docs/QA_DISPOSABLE_ADMISSION_REVIEW.md.

## Stage 96B-I2S / I2T checkpoint
- [x] Stage 96B-I2S (offline tested aggregate refusal and byte review): return explicit held PVE9 aggregate and field summaries without historical workspace reads or output publication; keep bounded stable manifest package claims diagnostic-only. Reconcile all 72 ordered fault case records against separately supplied candidate/campaign pins, record digests and bounded observation bytes; no native semantics, resource ownership or acceptance authority.
- [x] Grouped regression against I2S: 954 Python tests across 118 disjoint files, 1051 subtests, 99 JavaScript tests; six reproducible DEBs, 288 payload files, zero collisions, six disposable refusal probes, only QA package changed.
- [ ] Stage 96B-I2T: signed browser/prepared evidence acquisition and candidate identity. Initial source review completed. Require exact evidence kind and authenticated policy/key pins, bounded stable report/artifact acquisition with parent and leaf identity and exact byte hashes, strict time and scope validation, no independent permission to execute or publish. Reuse existing bounded acquisition patterns and preserve existing evidence. No live acquisition or mutation. See docs/QA_DISPOSABLE_ADMISSION_REVIEW.md.

## Stage 96B-I2T / I2U checkpoint
- [x] Stage 96B-I2T (offline signed evidence acquisition): exact kind and scope, structured supplied policy, finite validity time, bounded no-follow report/artifact reads, repeated byte and identity observations, signature and PNG header checks over captured bytes. No independently authenticated policy, native authority or publication permission.
- [x] Grouped regression against I2T: 964 Python tests across 119 files, 1081 subtests, 99 JavaScript tests; six reproducible DEBs, 288 payload files, zero collisions, six disposable refusal probes, only QA package changed.
- [ ] Stage 96B-I2U: direct automation controller, backend and diagnostic context boundary. Initial review completed. Hold direct state mutation and native/HTTP dispatch independently of CLI; separate signed byte agreement from authority in context/UI and bound catalog acquisition. No native execution. See docs/QA_DISPOSABLE_ADMISSION_REVIEW.md.

## Stage 96B-I2U / I2V checkpoint
- [x] Stage 96B-I2U (offline tested runtime refusal and diagnostic projection): refuse all standalone automation controller, state storage, local and HTTP transport calls before effects. Separate supplied-policy signature and byte match from native authority, use bounded local catalog observation with namespace corroboration, preserve held context independently of runtime compatibility verdict. No native ACL or policy trust qualification.
- [x] Stage 96B-I2V (first UI boundary slice): keep execution, cancellation, reset, archive collection and download buttons/effect entry points held; display signature match as distinct from authority and an explicit held status. Isolated ExtJS mock tests only.
- [x] Grouped regression against I2U/I2V: 972 Python tests across 120 disjoint files, 1102 subtests, 101 JavaScript tests; six reproducible DEBs, 288 payload files, zero collisions, six disposable refusal probes, only QA package changed.
- [ ] I2V follow-up: qualify read-only retained-job projection and archive status observation; distinguish historical status claims from actual PASS in grid labels and details, bound status restoration and stale response handling. No native browser or release acceptance. See docs/QA_DISPOSABLE_ADMISSION_REVIEW.md.

## Stage 96B-I2V follow-up / I2W checkpoint
- [x] I2V retained-status projection (offline UI slice): project bounded visible nodes and typed historical job claims, no automatic campaign selection, follow-up polling, archive metadata acquisition or raw instructions/counters. Generation-bound manual refresh, 45-second cooperative collection budget and 60-second display expiry; unknown or conflicting observations never grant authority.
- [x] I2W diagnostic context preview (offline UI slice): check held API envelope and unique bounded catalog references, reject contradictory signature claims, invalidate old context on input and status refresh, ignore stale callbacks, pass the correct API timeout. No policy authority or native browser qualification.
- [x] Grouped regression: 972 Python tests in 120 files, 1102 subtests, 107 JavaScript tests (8 focused, 6 new); six reproducible DEBs, 288 payload files, zero collisions, six disposable refusal probes; package hashes match across three reports, only QA changed.
- [ ] I2X prerequisite preview: initial source review completed. Bound visible node and prerequisite row counts, validate exact response schema and observation time, avoid rendering raw compatibility/action strings or late positive claims. Separate display expiry from native freshness and admission. No native browser or hardware qualification. See docs/QA_DISPOSABLE_ADMISSION_REVIEW.md.

## Stage 96B-I2X / I2Y checkpoint
- [x] I2X prerequisite preview (offline UI slice): share bounded visible node validation, require known category/requirement/scope and base checklist coverage, corroborate reported state and runtime-ready claims, validate UTC timestamp syntax, project only diagnostic fields. Limit 32 nodes and 32 rows per node, request timeout 55 seconds, cooperative collection and display budgets 60 seconds each. Invalid or late observations cannot populate the view; no raw server instructions or errors rendered. Native freshness and membership remain unverified.
- [x] I2Y SR-IOV readiness projection (offline runtime slice): validate up to 256 unique PF BDFs, exact integer VF counts, required preflight lists and reboot flag, reject conflicting ready/missing claims. No implicit disposable PF/VF eligibility; positive preflight is an unverified observation. Errors are redacted and old expected/minimum count fields replaced with observed counts. No native probes executed.
- [x] Grouped regression: 975 Python tests / 1117 subtests across 120 disjoint files, 111 JavaScript tests (12 focused, 4 new); six reproducible DEBs, 288 payload files, zero collisions, six disposable refusal probes. All three package reports agree; only QA changed.
- [ ] I2Z compatibility acquisition / shared node census: initial source review complete. The prerequisite CLI performs compatibility before the local 45-second budget, reads the manifest separately, and exposes raw compatibility metadata; the shared JS cluster cache filters rows and coerces unknown status to offline. Assess a bounded shared observation and redacted diagnostic envelope without disrupting other consumers. No I2Z runtime changes yet.

## Stage 96B-I2Z checkpoint / I3A initial gate
- [x] I2Z compatibility acquisition: one 45-second cooperative deadline covering manifest, package/payload acquisition and checklist; corroborate exact manifest and runner bytes/identity and two six-package censuses, reuse the matching package view, withhold incomplete or late aggregate observations, project fixed held diagnostics. No native provenance or execution grant.
- [x] I2Z shared node census: distinguish unknown from offline; refuse invalid/duplicate/conflicting node rows, invalidate stale/failed observations, deliver coherent state/row pairs. Core limits 256 nodes and 16,384 resource rows; QA remains limited to 32 nodes. Generated UI asset synchronized. Mock-only browser checks.
- [x] Grouped regression: 985 Python tests / 1117 subtests in 121 disjoint files; 117 JavaScript tests (22 focused, 6 new), 49 focused Python tests (10 new). Six reproducible DEBs, 288 payload files, zero collisions and six disposable refusal probes. Three package reports agree; only Core and QA changed.
- [ ] I3A replacement QA runner qualification: started with read-only cgroup v2 environment observation. Local development container mount is read-only; exit 2, no verified delegation or containment. Follow the isolated-lab sequence in docs/QA_DISPOSABLE_ADMISSION_REVIEW.md; exact candidate, owner-approved disposable lab and native delegation needed before a fixed synthetic runner, then individually admitted native observations. No production execution, installation, removal, or publication.

## Stage 96B-I3A/B local synthetic slice / I3C initial composition
- [x] I3A local synthetic capture slice: fixed non-forking Python fixtures, independent 4 MiB stdout/stderr bounds, streaming SHA-256, normal/nonzero exit, exact dual limit, both overflow paths, timeout before EOF and after EOF, deterministic synthetic cancellation and direct-child reap. No arbitrary command input, no QA package changes, no native execution authority.
- [x] I3B local direct-child identity slice: bounded `/proc` acquisition, parent PID and worker/runner start ticks, boot ID, two matching pre-release observations and stdin barrier. Refuse changed identity before release. This is not a cgroup containment or executable provenance test.
- [x] I3C initial composition slice: compare real fixed-fixture stream digests with the existing I2B output contract and review a synthetic terminal claim with `live_pass=false`; it remains adverse/held. No real retained job, durable invocation, report publication or replay.
- [x] Full grouped regression: 995 Python tests, 1134 subtests across 122 files; 117 JavaScript tests. Eight actual fixed-fixture CLI cases passed on repeat. No runtime tree changes; I2Z package evidence is historical, not rerun.
- [ ] I3A/I3B native gate remains HOLD: read-only cgroup v2 again observed (exit 2). Separately authorized writable delegated lab, exact candidate, native containment for escaped descendants/inherited pipes, resource limits, and verified cleanup are required. Do not substitute process-group or direct-child reap for containment.
- [ ] I3C native invocation evidence: authenticate executable and worker/runner incarnation, bind actual job/candidate/provenance and retained generation, enforce create-only publication and durable cancellation/readback. The local fixture comparison does not qualify these operations. Keep installed QA runner held.

## Stage 96B-I3C local continuation / native admission recheck
- [x] I3C local claim composition: exact bounded independently pinned publication record bound to retained receipt, generation, job, invocation, claimed executable and report; compare second observation, classify conflicting/existing/unknown create and unresolved cancellation. Preserve adverse runner claim; all authority remains false. Development-only, no actual durable publication.
- [x] Repair and reproduce synthetic overflow race: fixed children flush and wait after exceeding the bound so the parent can stop/reap them; both overflow streams retain no partial digest. Ten repeated overflow cases and all eight fixed CLI fixtures pass.
- [ ] I3C native admission recheck: read-only cgroup v2, delegation and containment remain unverified. Native executable authentication, create-only durable publication, cancellation/readback, descendant containment and cleanup remain unqualified. Exact owner-approved disposable lab and candidate required; installation and publication HOLD.
- [x] Grouped regression: 1006 Python tests / 1164 subtests across 123 files, 117 JavaScript tests; eleven new tests and thirty new subtests. First tool deadline and overflow failures reconciled via disjoint complete results. Structural audit PASS; no runtime changes or new DEB evidence. See docs/STAGE96BI3C_EVIDENCE.json.

## Stage 96B-I3C local persistence / cancellation readback
- [x] Fixed synthetic report publication in a fresh private local directory: exclusive staging, file sync, no-replace link, directory sync and bounded identity/readback. Existing names, conflicts, links, FIFO, stale stage, sync failures and lost-link response are held; no target overwrite or automatic retry. This does not qualify power-loss durability or native job publication.
- [x] Pure cancellation readback: independently pinned canonical observations bound to exact invocation and publication, matching request ID and acknowledgement claim, explicit unknown/changed/conflict outcomes. Preserve publication conflict and adverse runner claim. No real cancellation, signal, replay or release authority.
- [x] Grouped regression: 1026 Python tests / 1174 subtests in 125 files, 117 JavaScript tests. 20 new tests / 10 subtests. Corrected initial local harness import path and reran all ten groups. No runtime or package changes.
- [ ] Native admission recheck: read-only cgroup v2. Prepare exact candidate and separately approved disposable PVE 9.3/Debian 13 environment; verify writable delegated scope, limits, namespace, initial emptiness, and independent containment/cleanup before any native runner qualification. No lab allocated or native workload executed.

## Stage 96B-I3 native synthetic lab plan preparation
- [x] Restored I3C Persistence checkpoint, verified both archive and bundle digests, Git fsck and all 595 archived tracked file bytes.
- [x] Development-only fixed lab plan claim review: independent lab, campaign, candidate, scope, fixture, runner and preflight pins; exact PVE9.3/Debian13 scope, ordered 11-case matrix, proposed fixed caps, one attempt and stop on uncertainty. A matching plan remains held. See `docs/QA_NATIVE_LAB_PLAN_DRAFT.md`.
- [x] Grouped regression: 1035 Python tests / 1209 subtests in 126 files; 117 JavaScript tests. Nine new tests / 35 subtests. Structural source audit PASS. No runtime or package changes.
- [ ] Native gate: initial readiness review confirms read-only cgroup, no selected isolated lab, no authenticated runner/fixture, no delegated-scope preflight and no approved exact execution plan. Prepare fixed native fixture and hard deadline design for detached descendant, inherited pipe and resource cap cases, then separately approve exact lab, executable and scope. No native workload, allocation or cleanup allowed by this checkpoint.

## Stage 96B-I3 native fixture / watchdog draft
- [x] Restore the native-plan checkpoint: 599 archived tracked file bytes match Git; base archive and bundle digests and Git integrity checked.
- [x] Review-only fixed source candidates for detached descendant, inherited pipe holder and bounded fork-cap observation; exact digest inventory and compile-only review. No native fixture execution.
- [x] Local monotonic budget and direct-child watchdog exercise: bounded local fixed non-forking cases; late success and uncertain cleanup held. Hard external watchdog and real native containment remain unqualified.
- [x] Regression: 1044 Python tests / 1230 subtests in 127 files, 117 JavaScript tests. Nine new tests / 21 subtests. No runtime or package changes.
- [ ] Next native preflight claim contract: initial review started; independent lab/campaign/scope identity, controller values, initial emptiness, boot identity and fixture/runner receipt pins required. Read-only cgroup observation exit 2; no lab selected or approved. Native execution and publication HOLD. See `docs/QA_NATIVE_FIXTURE_WATCHDOG_DRAFT.md`.

## Stage 96B-I3 native preflight claim contract
- [x] Verify previous archive, bundle, Git integrity and 604 tracked file bytes.
- [x] Review pinned canonical preflight and plan composition, two ordered matching boot/scope/owner/namespace and empty leaf claims, exact controller caps and bounded observation interval. Matching claims grant no authority.
- [x] Grouped regression: 1055 Python tests / 1270 subtests across 128 files; 117 JavaScript tests. Initial existing Perl capture error and interrupted group reconciled by isolated passing reruns; Perl root cause unconfirmed.
- [ ] Native acquisition and reconciliation review started: existing root observer cannot authenticate delegated leaf or collect controller limits. Require independent exact scope and descriptor-relative bounded observation. cgroup read-only; native execution, installation and publication HOLD. See `docs/QA_NATIVE_PREFLIGHT_CONTRACT.md`.

## Stage 96B-I3 synthetic cgroup acquisition / reconciliation
- [x] Restore preflight checkpoint and match all 608 archived tracked file bytes, archive and bundle hashes, Git integrity.
- [x] Development-only descriptor-relative synthetic cgroup acquisition: exact local scope pin, bounded 256-entry inventory and 4096-byte reads, no-follow, reject aliases and descendants, compare named/opened metadata and two samples. Fixed expected control bytes; kill presence only, never use it. All authority remains false. See `docs/QA_CGROUP_FIXTURE_ACQUISITION.md`.
- [x] Grouped regression: 1066 Python tests / 1289 subtests across 129 files; 117 JavaScript tests. Eleven new tests / nineteen subtests. Initial import path corrected; interrupted group 8 and diagnostic timeout excluded, standalone group 8 passed. No runtime or package changes.
- [ ] Native acquisition identity/provenance review started: synthetic regular-file size and text semantics are not native cgroup semantics. Exact approved lab, authenticated mount and namespace, boot and owner, executable provenance, independently corroborated controller state and hard deadline remain required. Native execution, installation and publication HOLD.

## Stage 96B-I3 native identity / provenance local slice
- [x] Restore acquisition checkpoint; archive/bundle digests, Git fsck and all 612 tracked archived file bytes agree.
- [x] Self-only local observation: bounded proc reads, descriptor-bound interpreter hash, boot/process and mount/cgroup namespace digests, fdinfo mount ID, matching cgroup2 mountinfo and read-only flag, two matching snapshots against caller pins. No authentication or native authority; read-only local smoke check held.
- [x] Focused regression: 109 Python tests / 230 subtests in 11 files, 10 new tests; JavaScript 117 tests. Structural source audit PASS; no runtime or package changes. Full Python regression not repeated in this slice. See `docs/STAGE96BI3_NATIVE_IDENTITY_EVIDENCE.json`.
- [ ] Independent provenance composition: initial review started. Bind actual runner source/dependency closure and approved lab/campaign to separately authenticated boot/namespace/scope and independent trust policy. Interpreter bytes and visible root claims cannot substitute for these. Native containment, hard watchdog, execution, installation and publication HOLD.

## Stage 96B-I3 independent provenance composition (local)
- [x] Restore identity checkpoint, verify archive/bundle hashes, Git fsck and all 616 tracked file bytes.
- [x] Development-only signed supplied provenance composition: exact plan/preflight and independent external pins, canonical bounded runner/interpreter/dependency inventory, byte and digest checks, two distinct role-separated Ed25519 signatures. Matching claims grant no authority, trust, dependency closure or replay qualification. See `docs/QA_NATIVE_PROVENANCE_COMPOSITION.md`.
- [x] Focused regression: 121 Python tests / 250 subtests in 12 files (12 new tests / 20 new subtests), 117 JavaScript tests; full Python regression NOT_RUN. No runtime or DEB changes. See `docs/STAGE96BI3_NATIVE_PROVENANCE_EVIDENCE.json`.
- [ ] Challenge lifecycle and actual dependency closure: initial review started. Existing local publication and supplied invocation claims cannot provide a durable challenge authority. Require independently trusted keys/policy, exact actual loaded dependency census, challenge consumption/readback with uncertainty held, separately approved writable delegated lab and native containment. No execution, installation or publication admitted.

## Stage 96B-I3 challenge lifecycle (local)
- [x] Restore provenance checkpoint; archive/bundle SHA-256, Git fsck and all 620 tracked archived file bytes agree.
- [x] Development-only canonical pinned issuance and private descriptor-relative consume-once record: exclusive reservation, fsync, bounded readback, conflict/replay/expiry refusal, no automatic retry after uncertainty. Compose actual signed supplied provenance before reserving; all native permissions remain false. See `docs/QA_CHALLENGE_LEDGER_LOCAL.md`.
- [x] Focused regression: 147 Python tests / 314 subtests across 14 files, including 14 new challenge tests; JavaScript 117 tests. Full Python regression NOT_RUN. No runtime or DEB changes.
- [ ] Actual runtime dependency closure: initial read-only local import observation started (no fixture dispatch). Static inventory and self interpreter hash do not prove loaded module/native object or child provenance. Require exact identities and bounded corroboration, independent trust and qualified durable challenge authority; local store can be rolled back or replaced externally. Native cgroup read-only, separately approved delegated lab and containment required; execution, installation and publication HOLD.

## Stage 96B-I3 local runtime dependency observation
- [x] Restore challenge ledger checkpoint; archive/bundle SHA-256, Git fsck and all 624 tracked archived file bytes agree.
- [x] Development-only self-observer: bounded module-origin and mapped device/inode census, opened regular file hashes, metadata and repeated observation checks, unknown/changed/excessive observations held. Isolated local `-I -S -B` import-only smoke matched 79 file locators against a self-generated pin; site-enabled smoke refused unknown origin. Neither qualifies loaded bytes, closure or trust. See `docs/QA_RUNTIME_DEPENDENCIES_LOCAL.md`.
- [x] Focused regression: 149 Python tests / 307 subtests across 14 files (12 new tests), 117 JavaScript tests; focused selection differs from prior checkpoint. Full Python regression NOT_RUN. Structural audit PASS; no runtime or package changes. See `docs/STAGE96BI3_RUNTIME_DEPENDENCIES_EVIDENCE.json`.
- [ ] Child runtime identity and ready barrier: review started. Existing direct-child gate compares PID and start ticks but not child executable or mapped dependencies, nor a ready observation after interpreter startup. Require bounded parent/child corroboration with exact incarnation and fail-closed release; no native fixture dispatch. Independent trust, actual closure and qualified durable challenge store remain unverified. Native cgroup read-only; separately approved delegated lab, containment, installation and publication HOLD.

## Stage 96B-I3 local child runtime identity / ready barrier
- [x] Restore runtime dependency checkpoint; archive/bundle SHA-256, Git fsck and all 628 tracked archived file bytes match.
- [x] Separate development-only fixed non-forking child readiness exercise: one ready byte, two bounded live child identity/scope/executable/mapped-file observations, gate byte, completion byte, exit/EOF and direct-child cleanup; no arbitrary input or native dispatch. Local actual observation matched six mapped files. All native authority false. See `docs/QA_CHILD_READY_LOCAL.md`.
- [x] Focused regression: 160 Python tests / 302 subtests across 15 files, ten new tests; 117 JavaScript tests. Full Python regression NOT_RUN. No runtime or package changes.
- [ ] Ready/provenance composition review started: supplied signed inventory and challenge consumption are not bound to actual child sample. Require independent interpreter and dependency pins, canonical locator mapping and exact boot/campaign/incarnation/challenge binding; distinguish local claims from native attestation. Cooperative budget, real dependency closure, durable authority, separately approved delegated lab and containment remain unqualified. Installation and publication HOLD.

## Stage 96B-I3 local ready / provenance composition
- [x] Restore Child Ready checkpoint; both SHA-256 pins, Git fsck and all 632 archived tracked file bytes match.
- [x] Development-only ready composition: two matching bounded child observations, exact boot/incarnation/local scope and mapped-file digest binding, separately pinned role-signed ready record, one-to-one locator mapping to signed interpreter/dependency bytes, exact plan and issuance/challenge pins. Local consume-once reservation in existing challenge namespace binds ready record; old-format, replay, changed incarnation and uncertain sync held. Actual local sample projection tested separately without gate release; no real independent attestation or native dispatch. See `docs/QA_READY_PROVENANCE_LOCAL.md`.
- [x] Focused regression: 172 Python tests / 318 subtests across 16 files (12 new tests); 117 JavaScript tests. Full Python regression NOT_RUN. No runtime or package changes.
- [ ] Composed local gate sequencing / reconciliation: initial source review started; current gate is separate from provenance and ledger. Require fresh sample/deadline checks, explicit distinction between reservation, gate delivery and acknowledgement, and fail-closed no replay after uncertain release. Actual independent trust, dependency closure, rollback-resistant challenge authority, writable delegated lab and native containment remain unqualified. Installation and publication HOLD.

## Stage 96B-I3 local composed gate sequencing
- [x] Restore Ready Provenance checkpoint; archive/bundle SHA-256, Git fsck and all 636 tracked archived file bytes agree.
- [x] Development-only private fixed-child sequence: signed ready reservation, fresh sample, exact receipt readback, issuance expiry and cooperative deadline recheck, one gate write, separate terminal acknowledgement/exit/EOF, direct-child reap. Matching local result remains held. Replay, drift, expiry, uncertain reserve/write/ack and cleanup are adverse. Actual fixed child completed with self-generated ephemeral test signatures and local ledger; no independent trust or native execution. See `docs/QA_GATE_SEQUENCE_LOCAL.md`.
- [x] Focused regression: 184 Python tests / 327 subtests across 17 files (13 new tests); 117 JavaScript tests. Focused selection differs from earlier report. Full Python regression NOT_RUN. No runtime or package changes.
- [ ] Durable phase record / crash reconciliation: source review started. Current reservation cannot distinguish a crash before gate delivery from delivery before acknowledgement; phase diagnostics live in memory only. Require create-only, bound phase evidence and conservative readback; missing or uncertain evidence must not grant replay or completion. Qualified rollback-resistant storage, native dependency closure, independently authenticated runner, hard watchdog, approved writable delegated lab and containment remain unverified. Installation and publication HOLD.

## Stage 96B-I3 local gate phase journal / crash reconciliation
- [x] Restore Gate Sequence checkpoint; archive/bundle SHA-256, Git fsck and all 640 tracked archived file bytes agree.
- [x] Mandatory local create-only intent/write-returned/terminal-match chain bound to the exact challenge reservation and predecessor digests. Exclusive writes, fsync, identity/byte readback and read-only conservative prefix reconciliation; no retry after uncertainty. Fixed local child, abrupt subprocess exit after intent and injected write/ack/sync faults exercised. All authority remains false. See `docs/QA_GATE_PHASE_LOCAL.md`.
- [x] Focused regression: 192 Python tests / 311 subtests in 18 files (13 new tests), 117 JavaScript tests. Selection differs from previous report; full Python regression NOT_RUN. No runtime or package changes.
- [ ] Durable cleanup evidence / lifetime reconciliation review started: `_sequence` reaps the direct child in finally but records this only in memory; terminal phase is written before cleanup. Require independently corroborated post-exit evidence, preserve uncertainty and withhold replay/release. Local phase claims are rollbackable and unauthenticated; actual native dependency closure, hard watchdog, approved writable delegated lab, native containment and rights review remain required. Installation and publication HOLD.

## Stage 96B-I3 durable cleanup evidence / bounded terminal EOF (local)
- [x] Restore gate-phase checkpoint; archive/bundle SHA-256, Git fsck and all 644 archived tracked files match.
- [x] Create-only local cleanup claim bound to reservation and exact phase prefix, narrow direct-child outcome, independent cleanup record status, no replay or normal subsequent phase append. Conflicts and uncertain results held. Actual local fixed child and abrupt subprocess exit after cleanup claim tested; no descendant absence proof.
- [x] Start next lifetime slice: replace blocking terminal EOF reads in ready and composed gate with selector/nonblocking read under remaining cooperative deadline. Real pipe tests cover held writer, EOF, extra output and expiry; no native descendants executed.
- [x] Focused regression: 222 Python tests / 363 subtests across 20 files, 15 new tests; JavaScript 117 tests. Full Python regression NOT_RUN; selection differs. Structural audit only. No runtime package changes.
- [ ] Next native post-exit scope observation and lifetime qualification: initial requirements review; direct-child reap/EOF cannot establish empty cgroup. Need independently pinned lab/boot/scope, actual cgroup event/membership corroboration, external watchdog, containment and separately authorized writable delegation. Local cgroup read-only. No rollback/power-loss qualification, native execution, installation or publication. See `docs/QA_GATE_CLEANUP_LOCAL.md`.

## Stage 96B-I3 synthetic post-exit scope composition (local)
- [x] Restore gate cleanup checkpoint; archive/bundle SHA-256, Git fsck and 647 tracked archived file bytes agree.
- [x] Compose narrow durable cleanup claim with a caller-pinned reservation/scope binding and two bounded descriptor-relative observations of the original synthetic empty leaf; recheck journal and named/held scope. All native and resource-release flags remain false. See `docs/QA_POSTEXIT_SCOPE_LOCAL.md`.
- [x] Focused regression: 225 Python tests / 335 subtests in 20 files (12 new tests); 117 JavaScript tests. Expanded 42-file QA run interrupted by tool timeout; no complete result, not counted. Full Python regression NOT_RUN. Structural audit only; no runtime package changes.
- [ ] Native admission recheck started: existing read-only observer returned exit 2, required controls visible but no delegation or containment. Identify separately approved disposable PVE 9.3 / Debian 13 lab, pinned runner/candidate and scope, independent provenance, external watchdog, actual dependency closure and containment before native fixtures. No further synthetic claims can substitute for this gate. Installation and publication HOLD.

## Stage 96B-I3 regression refresh / native lab admission
- [x] Restore post-exit checkpoint `ba06157fa198d18aab0e9fe44eb74f5e24601e9a`: archive and bundle hashes, Git fsck, 651 tracked file bytes.
- [x] Complete the previously interrupted expanded QA suite: 410 tests / 772 subtests, 42 files, six disjoint groups. Full grouped local regression: 1201 Python tests / 1397 subtests across all 140 `test_*.py` files (1189 root tests and 12 package Time Sync tests); 117 JavaScript tests. Initial import failures and timeouts excluded; installer separately passed. No runtime/package rebuild changes. See `docs/STAGE96BI3_LAB_ADMISSION_EVIDENCE.json`.
- [x] Recheck read-only local cgroup (exit 2). Read-only Gateway host inventory: PVE 9.3.1, no name-matched lab, VMID 117 observed unused (not reserved), local-lvm available 1095390890 KiB, Debian 13/PVE 9.3 ISO candidates not authenticated. See `docs/QA_NATIVE_LAB_HOST_OBSERVATION.json`.
- [ ] Native lab creation V1 drafted for one stopped, isolated VM 117; plan SHA-256 `974edd3e64392930d2946f5706d95a6920b77461a77fa4abd56a27131567d8ff`; pending exact Owner Approval and fresh preconditions. No startup, ISO attachment, network, installation or workload permitted. VM ID and available capacity can change. Separate subsequent admission needed. No native qualification, execution, installation or publication.

## Stage 96B-I3 — isolated VM 117 creation V1
- [x] Exact Owner Approval consumed once; fresh preflight, one approved qm create, independent readback PASS. VM 117 pve-toolkit-qa stopped, 2 vCPU, 4096 MiB, 32 GiB local-lvm, protection1, no NIC, no ISO, no pending changes. Unrelated config/volume inventory and storage config unchanged during creation. Result receipt SHA-256 `f9e5f4c533a3417b30dbcf249f1a2e69754be9cc2dd4db5b71ea483319535f85`. See `docs/QA_NATIVE_LAB_CREATION_RESULT_V1.json` and `docs/STAGE96BI3_VM117_CREATION_EVIDENCE.json`.
- [x] Read-only media observation: local PVE 9.3 and Debian 13 ISO bytes hashed; independent authenticity NOT verified. PVE ISO selected as draft offline baseline; no boot or attachment.
- [ ] Separate media attachment V1 pending exact Owner Approval, SHA-256 `07952b6587a1a028cf109b1956cd010826c91f14b32e1662609f46c7a0b7016d`, scope `ONE_PVETK_VM117_PVE_ISO_ATTACHMENT_ONLY`. Preserve stopped state and scsi0 boot. No boot, installation, network, native measurement or publication. Need independent ISO authenticity review before execution; offline installer feasibility without NIC not proven.

## Stage 96B-I3 — VM117 media attachment V1 / reconciliation
- [x] Restore VM creation checkpoint: archive/bundle hashes, Git fsck, 658 tracked archived file bytes matched.
- [x] Exact media attachment approval consumed once. Gateway qm set attached ISO but automatically appended ide2 to boot order despite explicit scsi0. Postcondition FAIL (exit 1); no automatic retry or rollback.
- [x] Independent read-only reconciliation: VM stopped, no pending changes, ISO unchanged, other config and volumes unchanged; only ide2 and boot order differ. Receipt `docs/QA_NATIVE_LAB_MEDIA_RECONCILIATION_V1.json` SHA-256 `8dc0b15f72a9a9c19710350b79cecb64d066e2aa4f379548c89297ead95dc6ed`. No successful attachment receipt claimed.
- [ ] Separate boot-only reconciliation plan V1 SHA-256 `1ed39b225d7dc38027bc5a58c7e42c52195142cc145fbf8ab108e3b36e099de5` scope `ONE_PVETK_VM117_BOOT_ORDER_RECONCILIATION_ONLY`; exact approval required. No startup or ISO execution. ISO authenticity, offline installation feasibility, native qualification and publication HOLD.

## Stage 96B-I3 — VM117 boot reconciliation V1
- [x] Restore media reconciliation checkpoint: archive/bundle SHA-256, Git fsck and 661 archived tracked bytes match.
- [x] Exact Owner Approval consumed once. Gateway job `job_01M952N2AR00CSDHY57HPVQ0CF` exit 0; only boot order changed to scsi0, ISO retained, VM stopped, no NIC or pending changes. All observed unrelated configs, volumes, storage config and ISO unchanged. Independent readback `job_01M952PH1M00634WDT57M8QP2F` exit 0. Receipt SHA-256 `90e422842f6056f267d4453d311758429449aa5fe21d1011b07f64fba3307edc`; config SHA-256 `6469d5e7cbd5f9962b4078989a3a814b896b89ee67f9c9b2a719ab730170e0f4`. See `docs/QA_NATIVE_LAB_BOOT_RECONCILIATION_RESULT_V1.json`.
- [x] Start next media authenticity stage: local ISO SHA-256 matches official Proxmox catalog on 2026-12-06. Read-only Gateway inventory confirms no local detached signature or signed checksum list; release key candidate and gpgv present. This is not an OpenPGP signature verification. See `docs/QA_NATIVE_LAB_MEDIA_AUTHENTICITY_OBSERVATION_V1.json`.
- [ ] Obtain official detached signature, independently pin release key and verify exact ISO; review installer offline feasibility without NIC. Draft separate boot/install plan only after prerequisites. No VM start, OS install, native measurement or publication authorized. Documentation only; no new regression.

## Stage 96B-I3 — VM117 media signature verification / offline installer review
- [x] Restore boot reconciliation checkpoint: archive/bundle hashes, Git fsck, 664 tracked archived bytes agree.
- [x] Official ISO SHA-256 and two OpenPGP signatures verified on the host in private temporary directory. Both pinned manufacturer fingerprints VALIDSIG; Trixie bytes match the existing local key. Initial single-key verification exit 2 (missing Bookworm key); final dual-key exit 0. Local DNS unavailable; bounded HTTPS fetch via Gateway; no system keyring or VM changes; temporary directories absent. See `docs/QA_NATIVE_LAB_ISO_SIGNATURE_RESULT_V1.json` (SHA-256 `e5abd7b2fe3e047e314f0460af19742ad44c96e65c428243eed221a444271f58`).
- [x] Offline installer review: upstream NIC requirement, actual installed PVE bridge-less network generates user-mode NAT; reject that and production bridge. Host QEMU help confirms hubport and virtio-net-pci, PVE args option. Draft one internal hubport NIC with no host backend. No actual installer or live isolation test. See `docs/QA_NATIVE_LAB_OFFLINE_INSTALLER_REVIEW_V1.json`.
- [ ] Separate isolated NIC configuration V1 (SHA-256 `a26b734298e31be6e0fb331fb5bd42f980d7f1a00c97f7dd0bbb856774689b22`, scope `ONE_PVETK_VM117_INTERNAL_NIC_CONFIGURATION_ONLY`): exact Owner Approval required. Only stopped VM args and generated argv verification; no startup, installation, external network, native execution or publication. If unexpected state, stop and reconcile. Runtime code unchanged; no new regression.

## Stage 96B-I3 — VM117 isolated NIC configuration V1
- [x] Restore ISO signature checkpoint: SHA-256 manifest, Git fsck, 667 archived tracked bytes match.
- [x] Exact owner approval consumed once: Gateway job `job_01M9DPPQ2400CYNNVKJ7RFSQ0D` exit 0. Only pinned args added; exactly one internal hubport and one virtio NIC, remaining QEMU argv unchanged, no host network backend configured. VM stopped; ISO, volume inventory, unrelated configs and storage config unchanged. Independent readback `job_01M9DPR7QA001X1XGW4925C893` exit 0. See `docs/QA_NATIVE_LAB_ISOLATED_NIC_RESULT_V1.json` (SHA-256 `3035bbdcdbb1f23150e33f35e74601f02eaffe87c5adda0b869db0ee1df05349`). No live isolation proof.
- [x] Begin installer boot probe review: actual host qm start/stop timeout options, read-only monitor method and UNIX QMP/VNC/serial sockets in generated argv confirmed. VM remains stopped. See `docs/QA_NATIVE_LAB_INSTALLER_PROBE_REVIEW_V1.json`.
- [ ] One bounded installer boot probe plan SHA-256 `b1927fbf14fae4c71849b0731d3af3defddbb1c4294f3349cb91fef5db5e396e`, scope `ONE_PVETK_VM117_ISOLATED_INSTALLER_BOOT_PROBE_ONLY`: separate approval for boot order change, one start, read-only observations and one identity-checked stop. No guest input, OS installation, external networking, native fixtures or publication. Guest disk writes and incomplete cleanup on host failure possible. Live isolation, installer readiness, native containment, hard watchdog and independent provenance HOLD. Runtime unchanged; new regression NOT_RUN.


## Stage 96B-I3 — VM117 installer boot probe V1
- [x] Restore isolated NIC checkpoint: complete manifest, Git fsck and 671 archived tracked bytes match.
- [x] Exact approval consumed once; Gateway `job_01M9DQJ3CA001MZ9AYW38GTXQS` exit 0. Only boot order changed to ide2, one start and identity-checked stop. QMP status and actual HMP topology observed; live/generated argv match; two process FD/socket observations show no INET/packet/TUN/TAP. No external network backend observed, not full isolation proof.
- [x] Hash-checked 1024x768 PNG reviewed: Proxmox VE 9.3 release 1 boot menu, Graphical selected, Terminal UI and Serial Console options present. No guest input and no installer runtime or installation. Independent readback `job_01M9DQMFFT004Y1FVX9F8YV3ZE` exit 0: stopped VM, no target runtime paths or pending settings, ISO/volumes/unrelated configs unchanged. Remote receipt SHA-256 `2e55993e2acbfd1e33563b84af02ffd5e4ef86728726b2833cd6f5a7bdc21ee3`; local summary `docs/QA_NATIVE_LAB_INSTALLER_BOOT_PROBE_OBSERVATION_V1.json` SHA-256 `10244740f75f77f011ce9cb80d7bf8b7dc08a9dc3d8e03cbaaba7b8190227511`; original receipt retained on host with embedded screenshot, not copied locally. No disk-content unchanged claim.
- [ ] Next terminal installer entry plan V1 SHA-256 `8c75b35075abba5572eca44529915a7549a99d0403bdaef334a3ef53027acd93`, scope `ONE_PVETK_VM117_TERMINAL_INSTALLER_ENTRY_ONLY`: separate approval for one start, strictly verified menu selection only, first installer screen/hardware observation and one identity-checked stop. No EULA acceptance, disk selection, install, networking or native workload. If visual confirmation unavailable, no Enter. Actual offline installation, independent hard watchdog, complete isolation, native containment, provenance, rights audit and publication HOLD. Runtime unchanged; no new regression.

## Stage 96B-I3 — VM117 terminal installer entry V1
- [x] Restore installer boot probe checkpoint: full SHA-256 manifest, Git fsck and 674 tracked archived bytes match.
- [x] Exact Owner Approval consumed once: Gateway `job_01M9DR23GB0047A7Q3AT9MVEFK` exit 0. Current default frame exactly matched prior visually reviewed Graphical frame; one Down, independent visual review of selected Terminal UI, one bound permit, fresh identical frame and one Enter. No other guest input. Two descriptor observations no INET/packet/TUN/TAP; live argv exact.
- [x] Three hash-checked post-entry frames reviewed: loading TUI installer and initrd, black transition, kernel/initial setup, ISO found, switch root, additional hardware drivers. Missing shpchp module message followed by continued boot. No interactive screen/EULA observed; no EULA acceptance or installation requested. One identity-checked stop and independent readback `job_01M9DR4S8X00MWJS99BXWN4BTJ` exit 0; unchanged config, generated argv, observed inventory and ISO; no target paths or pending settings. Temporary directory absent. Remote receipt SHA-256 `ed1e52e28fef232f47d81ca860ae106d1fc405a72ffeb6a8305087e704de5a43`; local observation SHA-256 `2ccbcc10102d2f172db7921560ffeeb874d460bcb3715161bbbc27183878c57e`; local summary, not original receipt bytes. See `docs/QA_NATIVE_LAB_TERMINAL_INSTALLER_ENTRY_OBSERVATION_V1.json`.
- [ ] Next terminal readiness probe V1 SHA-256 `69a4db9ffcd5d09560ad63a206494b042f225c9a457ff4a6ec0cbdd1bde6006e` scope `ONE_PVETK_VM117_TERMINAL_READINESS_PROBE_ONLY`: separate approval for one cycle, exact verified Down/Enter only, longer read-only observation up to 120 seconds after entry within 180 seconds observation budget; no EULA acceptance, further navigation, disk or network configuration or installation. Stop and reconcile at deadline/uncertainty. No complete network isolation or disk-content integrity proof; hard watchdog, actual offline feasibility, native qualification, provenance, rights audit and publication HOLD. Runtime source unchanged; new regression NOT_RUN.


## Stage 96B-I3 — VM117 terminal readiness V1 failure reconciliation
- [x] Restore terminal entry checkpoint: full SHA-256 manifest, Git fsck and 677 archived tracked bytes match.
- [x] V1 exact approval consumed once; Gateway `job_01M9DREFY200V892X60RA791EY` exit 2. Startup, process identity, internal hub observation and default frame match passed. Module-level `key` loop target shadowed the key function, causing TypeError before QMP Down; no Enter or post-entry observation. No retry.
- [x] Identity-checked stop and independent readback `job_01M9DRGMB200SGTHQ059CE9VN9` exit 0. VM stopped; config, argv, observed volumes, other configs, ISO and storage config unchanged, pending/runtime paths/temp absent. V1 receipt `987253e62d09358a97696ca94970fdb8d0c2990f2c81f5eb3399bb457d16fba0` retained on host. Local reconciliation `75c70ee1cbd3f6540b6903ca232b384e1d83fea760d04a33183e806a9a7e6c65` is a summary, not original bytes.
- [x] Correct the actual runner template: separate reference loop name and send_menu_key function, pre-attempt callable check, separate key requested/returned flags, V1 receipt pins and unique V2 attempt. Exact 19239-byte template `7463fe7d7b97aa485d78af4764fc009084a0bf5d58d76a3fd4a58d5bc52fce91` archived as `docs/QA_NATIVE_LAB_TERMINAL_READINESS_RUNNER_V2.py.txt`. Gateway read-only validation `job_01M9DRMBA400JAH275XJEZCEQB` exit 0; compile and global direct binding checks and eight extracted-menu mock scenarios PASS. Independent local execution of archived mock harness also 8/8 PASS. Whole runner and actual QMP V2 path NOT_RUN. No guest retry or product runtime changes.
- [ ] Terminal Readiness Probe V2 SHA-256 `a9065a23b3a93163307597a49fe245fcc0ec7b89fc8a4ae42e58ae0e1f9b2b49` scope `ONE_PVETK_VM117_TERMINAL_READINESS_PROBE_V2_ONLY`: separate exact approval; recheck runner bytes and offline test, then one start and exact pinned frame Down/Enter, up to 120 seconds post-entry observation, one identity-checked stop. No installation, EULA, disk/network changes or native workload. Complete isolation, disk integrity, hard watchdog, offline feasibility, native containment/dependency closure, provenance, rights review and publication HOLD.


## Stage 96B-I3 — VM117 terminal readiness V2 / nested CPU review
- [x] Restore V1 reconciliation checkpoint: full manifest, Git fsck and 682 tracked archived file bytes agree. Re-run archived 8/8 mocked menu tests and AST binding check. Exact approved plan and runner verified at dispatch.
- [x] V2 approval consumed once; Gateway `job_01M9DS1QCF00EAV5YSK7FD45V9` exit 0. One start, exact current frame matches, one returned Down and Enter. Four visually reviewed frames: installer and initrd, ISO, ens3/DHCP timeout and IPv6 discovery, interactive EULA behind hardware KVM warning at 60.09s. Early stop marker accepted; post-entry observation ended at 84.1s. No further guest input, no EULA acceptance or install. Initial/final FD observations show no INET/packet/TUN/TAP; not full isolation proof.
- [x] Independent readback `job_01M9DS6QVB00XE4TJNEN96SCEF` exit 0: six frame hashes verified; stopped VM; exact unchanged config, argv, observed volumes, other configs, storage and ISO; runtime paths and temp absent. Remote receipt `d57bab59a24a7861b9a58e37037417a06cce4c43f404c86b6986a8f28d0b571c` retained on host. Local summary `docs/QA_NATIVE_LAB_TERMINAL_READINESS_OBSERVATION_V2.json` SHA-256 `e6d0c0ca322a54edf5f47fe30c7996df7d5dd590633978746779273bb0b3dd86`; no original receipt local copy. Interactive screen observed, unobstructed readiness and offline installation remain HOLD.
- [x] Start next nested CPU review: read-only host reports Intel VT-x, VMX, kvm_intel nested=Y and /dev/kvm character device; generated guest CPU kvm64. Draft CPU host for disposable VM117 only. Host capability does not prove guest KVM. Review SHA-256 `ef37bca3c793ae7698c0d408c03e5f0ea751a6522562c268a47f663156ceb264`.
- [ ] Nested CPU configuration plan V1 SHA-256 `e38780fe9076b9a1002463aac5710a28b18f3b1b7661d8a9226243466a02cd33`, scope `ONE_PVETK_VM117_HOST_CPU_CONFIGURATION_ONLY`: exact separate approval for stopped VM CPU property only, generated argv verification and readback; no host settings, boot, EULA, installation, network or native workload. No retry/rollback. Hard watchdog, actual guest KVM, complete isolation, installation feasibility, native containment, provenance, rights review and publication HOLD. Runtime unchanged; product regression NOT_RUN.


## Stage 96B-I3 — VM117 nested CPU configuration V1
- [x] Restore readiness V2 checkpoint: full manifest, Git fsck, 686 tracked archived bytes agree.
- [x] Exact approval consumed once; Gateway `job_01M9DSGJED0068F83KYG30YD90` exit 0. Only explicit CPU host property and generated CPU argument changed; VM stopped, no host KVM setting changes, ISO, observed volume inventory, other VM/CT configs and storage config unchanged. Independent readback `job_01M9DSJMEE0013EFZWHVC22TC2` exit 0. Result reconstructed from observed JSON with exact remote SHA-256 `211968b94af4c60a92c82f01b19e2246639f0e05c98307267f6536f9d7c7f56a`. See `docs/QA_NATIVE_LAB_NESTED_CPU_RESULT_V1.json`. No guest boot or nested workload.
- [x] Draft next host CPU installer readiness probe: adapt previously executed V2 runner to exact new configuration and CPU receipt, preserve menu-only input and observation/stop bounds. Local compile/global binding and 8 mocked menu paths PASS. Actual runner execution NOT_RUN.
- [ ] Separate exact Owner Approval: nested readiness plan V1 `e9f9382156f7051408bf68f54a47dcba5cb6f547c3197cdc9a0776bae88dae12`, scope `ONE_PVETK_VM117_HOST_CPU_INSTALLER_READINESS_PROBE_ONLY`, runner `1dc98ba37cd30eb4107e0f09f5faef78e56ac8079abc1ed156e63fa5579bf9f5`. One boot, exact frame Down/Enter, up to 120 seconds post-entry observation, early stop and identity-checked cleanup. No EULA acceptance, additional guest input, installation, network, host settings or native workload. Absence of warning would not prove guest KVM. Offline install, hard watchdog, complete isolation, disk integrity, native containment/provenance/dependency closure, rights review and publication HOLD. Product runtime unchanged; new regression NOT_RUN.


## Stage 96B-I3 — VM117 host CPU installer readiness V1
- [x] Restore nested CPU checkpoint: full manifest, Git fsck, 691 archived tracked files byte-match; re-run exact archived compile/AST and eight mocked menu cases. Verify exact approved plan, runner and parent observation/signature bytes at dispatch.
- [x] One exact approval consumed; Gateway `job_01M9DSXN0E00T8Z3S64VPRPXYY` exit 0. One start, pinned default/selected/fresh frames, one returned Down and Enter; five post-entry frames reviewed. EULA visible without previous KVM warning at 60.07 and 90.06s. kvm_intel in driver loading list, other module warnings and isolated NIC transmit timeouts observed; no assertion of successful guest KVM. Early-stop review accepted at 91.26s; no further guest input or EULA acceptance.
- [x] Independent readback `job_01M9DT2HER00NAVKAPEJFG2HR0` exit 0: seven frame hashes verified; VM stopped, exact unchanged config, argv, observed volumes, other configs, ISO and storage; no pending or target runtime paths/temp. Remote receipt `b55a81b8a27733c1d732da87b06d4f5dfa04161d42eab305f1774d4c0dc0e75f` retained on host. Local observation `ebfde03fc0530003ad37eac36433793eec19a69b196bcdcaa96e66cd2e55b6ab` in `docs/QA_NATIVE_LAB_NESTED_READINESS_OBSERVATION_V1.json` is a summary, not original bytes. No full isolation or disk-content integrity proof.
- [x] Begin offline installation admission review: read-only tool inventory and ISO listing; isoinfo present, auto-install assistant absent; signed ISO has embedded payload and auto-installer-capable marker. Exact ISO EULA SHA-256 `29d22bca021a8ab0f18b360137a69775026769a027c7ec8cd3b1d447b5cded5b` (4468 bytes). Draft `docs/QA_NATIVE_LAB_OFFLINE_INSTALLATION_ADMISSION_REVIEW_V1.json` SHA-256 `e9f74a5e346369b6d0b73ad0a146a455df4869cc51e6c421dd262f9a5afef838`. Do not install host packages or modify ISO.
- [ ] Prepare one consolidated bounded offline installation plan and exact validated runner: explicit owner EULA acceptance and disposable disk write authority, verified target/installer pages, secure credential mechanism, boot reconciliation and cleanup. Draft only, no execution authority. Guest KVM, offline install, hard watchdog, complete isolation, writable cgroup, native containment/dependency closure, independent provenance, rights review and publication HOLD. Product runtime unchanged; new full regression NOT_RUN.

## Stage 96B-I3 — VM117 offline installation preparation V1 (held)
- [x] Restored full prior manifest, Git fsck, all 694 tracked archived bytes matched.
- [x] Fresh read-only Gateway jobs `job_01M9DTFTNG00GDC0SKK30CZSM7`, `job_01M9DTH7SN006RH8259VY7BM67`, `job_01M9DTM4NF003VTPF252JAAW3K` exit 0. VM stopped, original config and readiness receipt, signed ISO/EULA hashes, exactly one target volume and writable raw QEMU disk; ISO read-only at each layer, exact isolated NIC/CPU argv. Local review of transcribed full generated argv matches prior independent pin and returns held. No disk contents checked.
- [x] Drafted bounded consolidated installation workflow and credential ingress primitive; Gateway API supports generated scoped secret and stdin_from. Plain synthetic stdin smoke `job_01M9DTTSN400S0JB78G6BV9VYN` exit 0, no value logged by command; protected stdin_from and QMP delivery NOT_RUN. No real secret created. Exact remote EULA hash verified; mismatched local manual transcription discarded.
- [x] New tests 13; related regression 82 Python / 123 subtests in 8 files, 117 JS, no failures/errors/skips. Structural audit local PASS, full Python NOT_RUN. See `docs/QA_OFFLINE_INSTALLATION_PREPARATION_V1.md` and `docs/STAGE96BI3_VM117_OFFLINE_PREPARATION_EVIDENCE.json`.
- [ ] Finish reviewed page-action dispatcher, real secret transport and final disk-write gate, bounded install/reboot/stop reconciliation; verify exact runner and obtain explicit EULA/disk erasure owner approval before installation. Do not execute draft. No new VM start or mutations. Guest KVM, native containment, full isolation, hard watchdog, independent provenance, rights and publication HOLD.

## Stage 96B-I3 — VM117 EULA / disk-page observation preparation V1
- [x] Restored previous manifest, Git fsck, 701 archived tracked files byte-match. Read-only Gateway `job_01M9DV6KBE0037ZQQVZBFTV8XG` exit 0: stopped VM, exact config, receipt and EULA, sole target and no active PVE tasks. Exact EULA extraction `job_01M9DV9F2A00ZC6WVP4H07CY86` exit 0; failed manual local transfer discarded.
- [x] Prepared one bounded EULA/page-observation runner from executed nested readiness template, two exact reviewed EULA frame pins, fresh comparison before and after exclusive fsynced intent, one fixed Enter, no further guest input. Local compile and AST checks; 8 menu and 9 EULA synthetic scenarios PASS; related regression 88 Python / 68 subtests in 8 files, 117 JS, zero failures/errors/skips. Local structural audit PASS. Full Python NOT_RUN. No live execution or secret creation.
- [ ] Owner explicit acceptance of exact EULA SHA-256 `29d22bca021a8ab0f18b360137a69775026769a027c7ec8cd3b1d447b5cded5b` and plan `f2aa214e17f31eb46e1affd6aea2619571d0b19952aca43ad6b1154c022f03d5`, scope `ONE_PVETK_VM117_EULA_DISK_PAGE_OBSERVATION_ONLY`. One boot, menu Down/Enter, one reviewed EULA Enter, three observation frames, stop/reconcile. No disk selection/installation/credentials or network input. Exact runner `4841d52f22ececbd392b2be0347d10afe6c3e9e0a4965461ffe8cc379c0f2358`. Real guest pages and protected credential transport still unqualified; full installation runner not ready. No native execution, hard watchdog, independent provenance, rights or publication qualification.

## Stage 96B-I3 — VM117 EULA / disk-page observation V1 execution
- [x] Restored complete prior manifest, Git fsck, all 706 tracked archive bytes; exact 17 synthetic menu/EULA tests passed before dispatch.
- [x] Owner explicit EULA and exact plan approval consumed once, Gateway `job_01M9DVYPZZ00C71G16B4AAD0DM` exit 0. Menu Down/Enter, exact EULA frame at 55.75 s, exclusive fsynced intent, one EULA Enter and three captured page frames; stop returned. No other input. Guest /dev/sda QEMU HARDDISK 32.00 GiB visible; stale EULA text corrupts display, not a safe next input reference. No filesystem confirmation or installation.
- [x] Independent readback `job_01M9DW3M46004H477EHTWBG9Y2` exit 0: ten frame records / six unique, exact attempt/intent/result, stopped VM, unchanged observed config/argv/volume inventory/ISO/storage/other configs, no pending/target paths/temp. Original remote result SHA-256 `58c31e8b6dc330d005a8782aa0270afcf64942e79b2c83299ec09d5d1430216e`; local summary in `docs/QA_NATIVE_LAB_EULA_DISK_PAGE_OBSERVATION_V1.json`. No original receipt local copy or disk-content integrity claim.
- [x] Begin alternative unattended feasibility: upstream assistant review, read-only cached APT metadata `job_01M9DW59BG00DWMN8GD6HQG8D4` exit 0. Assistant candidate 9.2.14 and xorriso 1.5.6-1.2+b1 absent on host; not installed. Version compatibility, repository signature/freshness and isolated builder not yet qualified. See `docs/QA_UNATTENDED_INSTALL_FEASIBILITY_V1.md` and `docs/QA_NATIVE_LAB_UNATTENDED_INSTALL_REVIEW_V1.json`.
- [ ] Qualify isolated authenticated builder and non-deployable synthetic answer; then protected credential lifecycle, separately approved derived ISO and exact disk erasure/installation plan. Do not attach or boot unattended media on observation approval. No production package changes or auto-retry. Full installation, guest KVM, writable cgroup, independent hard watchdog, isolation, native containment/provenance, rights review and publication HOLD. Product runtime unchanged; new full regression NOT_RUN.

## Stage 96B-I3 — VM117 builder input provenance / substrate review
- [x] Restore checkpoint: source archive and bundle hashes, Git fsck, 710/710 tracked archive bytes; previous exported manifest lacks `source-audit.json`, so complete old sidecar verification is not claimed. Fresh structural audit locally.
- [x] Signed repository acquisition `job_01M9DWE4YA00VQRM669JQHEH0R` exit 0: exact Trixie key, freshness, Release/index/DEB hashes and package identity; candidate assistant 9.2.14. No package install or execution. Original full ISO remains on Proxmox; no duplicate ISO transfer.
- [x] Transfer verified input bundle (1597440 bytes) `job_01M9DZ8C74001NT9TF83XQHJ7Y` succeeded; local retrieval blocked. Temporary host files removed; transfer artifact separately retained for its normal lifetime. Portable importer and nine signed synthetic cases PASS; related regression 45 Python/98 subtests and 117 JS. Full regression NOT_RUN. See `docs/QA_ISOLATED_BUILDER_INPUT_V1.md`.
- [x] Host substrate observation: no xorriso/unsquashfs/bwrap; rootless namespace smoke exit 0 but host sysfs interface names visible. Cloud builder launch blocked by insufficient cover. VM117 stopped and config unchanged.
- [ ] Qualify minimal filesystem and resource containment in a separately reviewed builder using existing ISO read-only; resolve authenticated assistant/xorriso dependency closure and verify real tool/schema compatibility with inert answer. If containment unavailable, use an authorized separate lab or reviewed graphical/serial installation. No actual package execution on host, derived ISO, credentials or installation authorization. Native containment, independent hard watchdog, rights review and publication HOLD.

## Stage 96B-I3 — VM117 private builder root / static ELF observation
- [x] Complete previous manifest, Git fsck, 715/715 archived tracked bytes.
- [x] Actual inert rootless private filesystem smoke `job_01M9DZR10D00C9YPQWJMSDEN7R` exit 0: only read-only ISO and scratch in chroot, host paths absent, loopback only, capabilities dropped, NoNewPrivs, bounded scratch/rlimits, cleanup and stopped VM config pin. Not full containment.
- [x] Executable root substrate: two remount failures exit 32, both cleaned; read-only bind alternative `job_01M9DZWG9E0014CGS2KHAHHAWQ` exit 0, existing fixed stat with copied loader/libraries reports exact ISO size. No downloaded program executed. See `docs/QA_PRIVATE_BUILDER_ROOT_V1.md`.
- [x] Static ELF review of hash-pinned assistant DEB `job_01M9DZXHM300MNJ7R1PN3A3VXC` exit 0; recursive installed-library observation `job_01M9DZYN3600CW310YA1Z2DZXA` exit 0, seven library names and hashes, no RPATH/RUNPATH, no vendor execution. Cached xorriso metadata not authenticated. Related regression 41 Python/88 subtests in 5 files and 117 JS PASS; full Python NOT_RUN. Product runtime unchanged.
- [ ] Authenticate actual Debian xorriso and library closure, review resource-limited executable builder and exact inert CLI/schema probe; obtain separate approval before downloaded binary execution. No ISO output, credential, or installation authority. Dynamic dependencies, aggregate limits, independent hard watchdog, native containment, rights and publication HOLD.

## Stage 96B-I3 — VM117 authenticated builder dependency observation
- [x] Restored complete previous 10-file manifest, Git fsck, 718/718 archived tracked bytes.
- [x] Debian signed index review `job_01M9E08JVF000QBRF9ESZK0PWE` and authenticated acquisition `job_01M9E0AEHD001ZM50S4ZZ46TA7`, exit 0: three signed indexes, exact size/hash and identity for 16 selected DEBs (7673908 bytes), including xorriso 1.5.6-1.2+b1 and six pinned installed assistant library versions. No APT refresh/install; temporary input cleaned. Stable date/freshness window is an explicit observation policy, not rollback resistance or proof of current repository latestness.
- [x] Static ELF from exact pinned package bytes `job_01M9E0C3YG00KE475KG8Q1KMVE` exit 0: 17 unique ELF objects, 8 assistant/12 xorriso inclusive of executables, all observed DT_NEEDED resolved, seven assistant library bytes match host, no downloaded execution. Local held manifest, validator and 13 new tests; related regression 63 Python/105 subtests in 7 files, 117 JS PASS. Full Python NOT_RUN. See `docs/QA_AUTHENTICATED_BUILDER_DEPENDENCIES_V1.md`.
- [x] Begin resource containment review: `job_01M9E0JKR100STDGV1KS78D414` exit 0, cgroup v2 controllers and systemd transient options observed, no active PVE tasks, VM stopped/config pin unchanged.
- [ ] Aggregate resource/deadline smoke dispatch blocked by platform safety controls before Gateway job ID, NOT_RUN; no retry or circumvention. Qualify acceptable separate execution environment and resource enforcement before vendor CLI/schema probe. Package-level and dynamic-load closure incomplete (including provider/helper review), independent hard watchdog, complete containment, derived ISO, secrets, installation, native qualification, rights and publication HOLD. No product runtime changes.

## Stage 96B-I3 — VM117 required package graph / held profile review
- [x] Restored complete previous 10-file manifest, Git fsck and 723/723 archived tracked bytes at `39944843172f29de8dd057a20a2f7fab7451fe64`.
- [x] Authenticated remaining gcc-14-base and openssl-provider-legacy DEBs; provider ELF static dependencies resolved. Gateway `job_01M9E0Y7FN00YV2V0HZ2ZS21YE` exit 0; temporary files removed, stopped VM117/config unchanged. No vendor execution or install.
- [x] Recorded exact selected package relationship fields via `job_01M9E0ZYQ7006ZQYCME7CZ3QAC` exit 0. Debian cached index bytes match prior signed pins; Proxmox cache fields not independently signature-verified in this job. Held validator resolves observed Depends/Pre-Depends and version constraints across 19 packages; optional Recommends and dynamic loading not qualified. See `docs/QA_NATIVE_LAB_BUILDER_PACKAGE_GRAPH_V1.json`.
- [x] Independent local provisional profile review against pinned prior host observation; no executable answer, credentials or upstream schema validation. New tests 21; related regression 61 Python/67 subtests and 117 JS PASS. Full Python NOT_RUN. See `docs/QA_BUILDER_PACKAGE_GRAPH_AND_PROFILE_V1.md`.
- [ ] Continue permitted offline loader/provider/helper and separate execution-environment review. Prior aggregate resource/deadline dispatch remains BLOCKED_BEFORE_JOB_ID_NOT_RUN; no retry or circumvention. Actual limits, watchdog, full containment, vendor CLI/schema/ISO compatibility, protected credentials, derived ISO and installation HOLD. No product runtime changes or publication.

## Stage 96B-I3 — VM117 dynamic helper review / held graphical alternative
- [x] Restored previous 10-file manifest, Git fsck, 730/730 tracked archive bytes at `6795eb33b9741a9a97d73c0e0dc872841e482a8f`.
- [x] Exact assistant ELF string and ISO marker observation `job_01M9E1B2FC0096R6J2FV5XXRMV`, static dynamic-symbol/owner review `job_01M9E1DTPP007JKC0AWBDJV813`, both exit 0. Original ISO auto-installer-capable present, selected answer/mode files absent. Assistant helper/entropy/crypt imports, libcrypto dynamic loading imports and unqualified openssl/udev owner packages recorded. No execution, no host config contents or secrets; both cleaned, VM stopped and config unchanged. Static helper review only, no actual loaded closure claim.
- [x] Held helper validator, 11 new tests; related 67 Python / 75 subtests and 117 JS PASS. Full Python NOT_RUN. See `docs/QA_BUILDER_HELPER_AND_GRAPHICAL_READINESS_V1.md`.
- [x] Begin independent original-ISO Graphical UI observation path because TUI rendering is unclear and builder runtime remains held. Exact runner draft, AST/compile and 8 synthetic gate cases PASS; plan SHA-256 `e8a946be3ef18430bee3530a700bc8a8de6d7d1d785fc77b870e8f8b0668d9e6`, scope `ONE_PVETK_VM117_GRAPHICAL_READINESS_PROBE_ONLY`, runner SHA-256 `318018a89ceb3969a4dc030c9091ca4391cda9ee98db05feddb1a1ff27b3b50d`. No live execution. New explicit approval required. Exactly one default-menu Enter, bounded observation, identity-checked stop, no EULA, installation or additional input.
- [ ] Await exact owner approval for graphical readiness only. Builder aggregate resource/deadline dispatch remains BLOCKED_BEFORE_JOB_ID_NOT_RUN; no retry or circumvention. Actual dynamic/provider/helper behavior, assistant CLI/schema, independent watchdog, complete containment, ISO creation, protected credentials, disk erasure/installation, native qualification, independent provenance, rights and publication HOLD. No runtime product changes.

## Stage 96B-I3 — VM117 graphical readiness observed / held interaction review
- [x] Restored previous 14-file manifest, Git fsck and 738/738 archive bytes at `d423c9fe03cc02d6c62d1bbfe2b61a4a01ae0237`; pinned graphical runner compilation, AST and 8 synthetic menu tests PASS.
- [x] Owner-approved Graphical Readiness Probe V1 `job_01M9E1XHYF00W8YKE36S7PB8TD` exit 0; one attempt consumed, one Graphical menu Enter, clear EULA at 60.11 s, no KVM warning visible. Early stop `job_01M9E216DQ0020SZV7X4VQSG0B` exit 0; observation 80.92 s. No EULA, mouse, disk, credential or install input.
- [x] Independent readback `job_01M9E22QC200NQ3P258725C5BV` exit 0: 5 frame hashes, exact attempt/result, stopped VM, unchanged config/argv/ISO/inventory/other configs/storage; no pending changes, target runtime paths or own temporary files. USB tablet present in generated argv, active absolute mouse not qualified. See `docs/QA_NATIVE_LAB_GRAPHICAL_READINESS_OBSERVATION_V1.json`.
- [x] Start graphical EULA interaction review; held reference/geometry/authority validator and 12 new tests PASS. Related 44 Python tests in 5 files PASS. Full Python and new JS NOT_RUN. See `docs/QA_GRAPHICAL_EULA_INTERACTION_REVIEW_V1.md` and `docs/QA_NATIVE_LAB_GRAPHICAL_EULA_INTERACTION_REVIEW_V1.json`.
- [ ] Prepare integrated graphical EULA page runner and exact new owner-approved plan. Require live absolute pointer capability, exact current EULA frame, independently reviewed hover frame and fresh recheck, exclusive durable intent, one click, no further input, bounded observation and identity-checked stop. The draft is not executable; no click or install permitted. Graphical disk page not yet observed. Prior aggregate builder test remains BLOCKED_BEFORE_JOB_ID_NOT_RUN, no retry or circumvention; complete isolation, watchdog, guest KVM, installation, native qualification, rights and publication HOLD.

## Stage 96B-I3 — VM117 graphical EULA / disk page preparation
- [x] Restored 11-entry manifest, Git fsck, 744/744 archive bytes at `b5fdd2d19c260781bb5ee24983bd4348c1c36508`.
- [x] Read-only Gateway `job_01M9E2HSY800128H1GC1J93APX` exit 0, stopped VM, exact config, previous attempt/result and EULA pins, one target volume and no active tasks.
- [x] Integrated fixed graphical runner, 34 synthetic cases PASS (8 menu, 18 pointer gates, 8 event wrapper/replay), related Python 44 PASS after corrected test import path. No live runner, full Python or new JS regression. See `docs/QA_GRAPHICAL_EULA_DISK_PAGE_PREPARATION_V1.md`.
- [ ] Exact new owner approval including EULA acceptance required for plan `495674173ef96224901650bc3658f83092e474ed498197a56a2c52fea829b36a`, scope `ONE_PVETK_VM117_GRAPHICAL_EULA_DISK_PAGE_OBSERVATION_ONLY`, runner `129f3ba13e534e09b7cc5c6d908b06492356b3dbfec645cff8e4ba7ff793a228`. One menu Enter, one hover, independently reviewed fresh hover frame, exclusive intent, one click and three observed frames, then identity-checked stop. No additional input or installation. Pointer routing and event delivery unqualified; fail closed. Prior blocked builder test not retried; complete containment, watchdog, protected credentials, installation, native qualification, rights and publication HOLD.

## Stage 96B-I3 — full local regression refresh / held graphical admission
- [x] Restored 12-entry manifest, Git fsck and 749/749 tracked archive bytes at `55f85b99dea2ee601c034a7bfff8ed1d34cda6e1`.
- [x] Re-ran all 34 pinned graphical runner synthetic cases; exact existing plan and runner bytes unchanged. Full grouped local Python regression: 1280 tests / 1484 subtests across all 148 `test_*.py` files, 20 disjoint groups. Four initial 12-second group deadlines expired; all four passed with 28-second deadlines. Retain original timeout logs and successful logs separately; count each test group only once. All 117 JavaScript tests passed. No runtime changes. See `docs/STAGE96BI3_VM117_GRAPHICAL_EULA_REGRESSION_REFRESH_EVIDENCE.json`.
- [x] Fresh read-only Gateway `job_01M9E348EK004W9M0R8TZTV8C6` exit 0: VM117 stopped, exact config SHA-256 unchanged, no active tasks, attempt/result and own temporary directory absent. No new start or guest input.
- [ ] Next remains exact owner approval including EULA acceptance for immutable plan `495674173ef96224901650bc3658f83092e474ed498197a56a2c52fea829b36a`, scope `ONE_PVETK_VM117_GRAPHICAL_EULA_DISK_PAGE_OBSERVATION_ONLY`. No click, credentials, disk selection, installation or publication authority without separate scope. Earlier blocked builder test not retried. Actual pointer, full containment, hard watchdog, protected credentials, guest KVM, native qualification and rights HOLD.

## Stage 96B-I3 — VM117 graphical EULA click delivery reconciliation
- [x] Restored 10-entry manifest, Git fsck, 750/750 archive bytes at `fc9cf165750db83e45ccc889ee8bbd946af0aa08`; exact plan and runner and 34 synthetic cases PASS.
- [x] Owner-approved Graphical EULA V1 attempt consumed, `job_01M9E3VK4K00TNRHG8080HNY3Q` exit 2. Exact EULA at 45.73 s, current absolute QEMU HID Tablet index 3, visible pointer over I agree; independent marker `job_01M9E3ZCPG00SPES9FS3BTSEM9` exit 0, durable intent and QMP click batch returned. All three subsequent frames identical to hover: disk page FAIL, guest EULA acceptance NOT VERIFIED. No replay, no install or credential input.
- [x] Independent readback `job_01M9E41GMT00X8ZNGZ65GWZE4S` exit 0: ten frame records, five unique, attempt/result/intent digests, stopped VM, unchanged observed config/argv/ISO/volume inventory/other configs/storage; no target paths or temporary files. Original receipt retained remotely. See `docs/QA_NATIVE_LAB_GRAPHICAL_EULA_CLICK_DELIVERY_OBSERVATION_V1.json`.
- [x] Begin separate offline click-delivery review. One-batch down/up state coalescence is a hypothesis, not qualified root cause; exact QEMU 11.1.3 source unavailable in this review. Provisional separate bounded press/release and longer observation require new tested runner and exact owner approval. See `docs/QA_GRAPHICAL_EULA_CLICK_DELIVERY_REVIEW_V1.md`.
- [ ] Prepare new held runner and synthetic event sequencing/uncertain-delivery tests. Consumed approval cannot be reused. No new live execution, credential, disk selection or installation. Prior blocked builder test not retried. Full containment, watchdog, guest KVM, native qualification, rights and publication HOLD.

## Stage 96B-I3 — VM117 graphical EULA split-click preparation V2
- [x] Restored seven-entry manifest, Git fsck and 752/752 archive bytes at `a2f9d13e47ae6ddc934b8b80850fdcf3ebe3fc98`.
- [x] Separate DOWN/UP runner, 150 ms nominal hold, bounded release request gate, no uncertain press release or event replay, separate receipt flags and 2/8/20 s page observations. 52 synthetic cases PASS; related regression 42 Python / 92 subtests PASS.
- [x] Read-only Gateway `job_01M9E4CQDW00Q7XEVV9P4868MN` exit 0; VM stopped, exact V1 attempt/result/intent, EULA and config pins, single volume, no tasks and no V1 temp.
- [ ] New exact owner approval including EULA acceptance for `c7c642b69a2b1cf6191d68ee14d176eaa532c354d76b928e932ed04ada347394`, scope `ONE_PVETK_VM117_GRAPHICAL_EULA_SPLIT_CLICK_OBSERVATION_ONLY`. Runner `d1a9c51f2f867158e493d7973a853dfa47cc247d1b475b5109ff8dc9c9fda18a`. See `docs/QA_GRAPHICAL_EULA_SPLIT_CLICK_PREPARATION_V2.md`. V1 approval consumed; V2 not run. No other guest input or disk installation. Independent hard watchdog, complete containment, guest KVM, native qualification, rights and publication HOLD.

## Stage 96B-I3 — VM117 graphical EULA split-click execution and disk Options review
- [x] Restored 12 manifest entries and 757 tracked archive files at `ec98598f29a979ef82dc488c09ddffc0e2e79e01`; Git fsck and all 52 pinned synthetic cases PASS.
- [x] Owner-approved V2 consumed once, `job_01M9E4S35E004TRDZXGSKX364F` exit 0. Exact EULA at 45.77 s; independent hover `job_01M9E4WM9100PG0YWQ0BF9HTEK` exit 0. Separate DOWN/UP acknowledged; 153.591 ms from DOWN ack to UP request. Clean graphical disk page on three identical frames at 2.084/8.087/20.091 s. `/dev/sda`, QEMU HARDDISK, 32.00 GiB. No Options, Next, credentials or installation. V1 root cause not proven.
- [x] Independent readback `job_01M9E4Z7QP0093ZT1R7K3T93DE` exit 0: ten frame records (six unique), exact attempt/result/intent, stopped VM, unchanged observed config/argv/ISO/volume inventory/other configs/storage, no pending, target paths or own temp. Original receipt stays on host. See `docs/QA_NATIVE_LAB_GRAPHICAL_SPLIT_CLICK_OBSERVATION_V2.json`.
- [x] Start next independent offline Options review: reviewed button geometry and held validator (12 new cases; related 24 tests, 21 subtests PASS after corrected PYTHONPATH). No actual Options click or filesystem observation. See `docs/QA_GRAPHICAL_DISK_OPTIONS_REVIEW_V1.md`.
- [ ] Prepare exact integrated Options-only runner and new EULA/Options admission plan; separate reviewed hover, split events, intent and observation gates. Do not reuse consumed V2 approval. No Next, disk or filesystem change, credentials or installation. Full containment/watchdog, native qualification, rights and publication HOLD; blocked builder check not retried.

## Stage 96B-I3 — graphical disk Options observation preparation
- [x] Restored 11 manifest entries, 763/763 archive bytes and Git fsck at `1765e96bf02c15d1ed72f25544bce5720df1958a`.
- [x] Prepared distinct Options-only second hover, independent visual marker, durable intent, split DOWN/UP and fixed 2/8/20 s observation, gated by three exact reviewed disk frames and acknowledged EULA click. No Next or filesystem change. 93 synthetic cases (52 inherited, 41 Options), related 37 Python / 52 subtests PASS.
- [x] Read-only Gateway `job_01M9E5DSRV003F8JM2Y7DHMSA3` exit 0: stopped VM, exact V2 receipts/config/EULA, one volume, no active tasks or V2 temp. Local compressed transport round-trip verified; new Gateway payload transport NOT RUN.
- [ ] New exact owner approval including EULA for plan `2d71f6b4f6fa441e89a463573b950ebe25e42fd154155aa0b26c20e4a18c3714`, scope `ONE_PVETK_VM117_GRAPHICAL_DISK_OPTIONS_OBSERVATION_ONLY`; runner `ccb6818a7b7df0483211b4eeaec21cb068963776541830fa812e9165e0b4a6db`. See `docs/QA_GRAPHICAL_DISK_OPTIONS_PREPARATION_V1.md`. No live execution yet, no actual filesystem or layout qualification. No further input beyond EULA/Options split clicks. Full containment/watchdog, protected credentials, install, native qualification, rights and publication HOLD.

## Stage 96B-I3 — held Options transport validation
- [x] Restored 13 manifest entries and 768 tracked files at `46a2d97ab5a3d1205ce6f7daa2bfa525cb0c3150`; Git fsck and all 93 pinned runner cases PASS.
- [x] Strict data-only transport validator: bounded single gzip member, canonical Base64, unique JSON fields, held plan and eleven exact input digests. Actual local payload PASS; 15 new tests, related 39 tests / 32 subtests PASS. Initial import error corrected; own pytest cache removed before final structural audit.
- [x] Gateway inert synthetic transport of identical 35,973-byte wire length via stdin PASS (`job_01M9E5S5H100FKA5JRHBMAM3VP`, exit 0); VM stopped, config unchanged, Options attempt unused. Actual runner-bearing payload transfer remains NOT RUN.
- [ ] Existing exact Options approval including EULA required; plan and runner unchanged. See `docs/QA_OPTIONS_TRANSPORT_VALIDATION_V1.md`. No live execution or filesystem change. Full containment/watchdog, native qualification, rights and publication HOLD.

## Stage 96B-I3 — graphical Options execution and regional-page reference
- [x] Restored checkpoint `6d6687f9c7501bc5cf4ed2b0d914cca010cbe388`: 18 manifest entries, 772 archive files, Git fsck and all 93 pinned runner cases PASS.
- [x] Actual compressed payload transport PASS (35,973 wire bytes, 98,575 decoded bytes, eleven exact input digests). Exact Options approval consumed once; `job_01M9E62MZM00V92SBTSTZ5QNNW` exit 0. Both independent pointer markers and split clicks PASS. Three identical Options frames, clear ext4/32.0 GB, four optional layout fields blank; final allocation not verified. No field edits, OK, Cancel, Next, credentials or install.
- [x] Independent `job_01M9E6BNR0006H7EEN8T9WM0CE` exit 0; 14 frame records (8 unique), both durable intent bindings, stopped VM, unchanged observed config/argv/ISO/volume inventory/other configs/storage, no pending/runtime/temp paths. Original receipt stays on host, metadata summary `docs/QA_NATIVE_LAB_GRAPHICAL_DISK_OPTIONS_OBSERVATION_V1.json`.
- [x] Started regional-page held reference: use existing ext4 default and verified disk page in a fresh future run, no repeated Options click required. New data-only validator and 13 tests, related 52 tests/51 subtests PASS after corrected import path. See `docs/QA_GRAPHICAL_OPTIONS_EXECUTION_AND_REGIONAL_REVIEW_V1.md`.
- [ ] Prepare a new exact regional-page runner and plan with independent review of Next and separate fresh owner EULA/Next approval; no credential input, edits or installation. Options approval consumed; no regional-page attempt. Final layout, protected credentials, install, guest KVM, full containment/watchdog, native qualification, rights and publication HOLD.

## Stage 96B-I3 — graphical regional page observation preparation
- [x] Restored 12 manifest entries, 778 archive files and Git fsck at `795cb8cf0dd5237f94130cfe4beaf6292ae6622c`.
- [x] Read-only Gateway `job_01M9E6WXE0009RNQA0AWK03XB3` exit 0; exact stopped VM/config, all four Options receipts, EULA, one target volume and no active tasks/old temp.
- [x] Regional runner and separate Next gate/intent from exact disk reference without reopening Options; 104 synthetic cases, related 60 tests/65 subtests PASS. Local 13-input transport verified (39729 wire / 113548 decoded bytes), actual new transfer NOT RUN. See `docs/QA_GRAPHICAL_REGIONAL_PAGE_PREPARATION_V1.md`.
- [ ] Exact new owner approval including EULA required: plan `23b586afd8baeb695779a1776ee87e6bfd0bb5b0e670e60a9f8e66bfa6ba3d35`, scope `ONE_PVETK_VM117_GRAPHICAL_REGIONAL_PAGE_OBSERVATION_ONLY`, runner `c55967cf9f89c0233e061265589dac00317ad1f1e6601b630fc24c8acda752a7`. No live attempt, regional edits, additional Next, credentials, disk changes or install. Changed pixels require separate semantic review. Full containment/watchdog, protected credentials, guest KVM, native qualification, rights and publication HOLD; blocked builder check not retried.

## Stage 96B-I3 — graphical regional execution and held profile review
- [x] Restored 13 manifest entries, 783 tracked archive files, Git fsck and 104 pinned synthetic cases at `8edd0fd2f75ce7d1569880133e22f9bd3990f8f6`.
- [x] Actual exact 13-input transport PASS. Regional approval consumed once; `job_01M9E76SQ900DDDRCZ5QRMSD0Y` exit 0. EULA and Next independent hover and split click PASS. Three identical regional frames at 2.087/8.086/20.095 s: Location and Time Zone selection, Country empty and focused, Europe/Vienna, U.S. English. No edits, Options reopening, further Next, credentials or install.
- [x] Independent `job_01M9E7EE5Z00ABC7P1EA524KPH` exit 0; 14 PNG records (8 unique), both intent bindings, same stopped VM and unchanged observed config/argv/ISO/volume inventory/storage/other configs, no pending/runtime/process/temp paths. Original receipt remains on host. Metadata: `docs/QA_NATIVE_LAB_GRAPHICAL_REGIONAL_PAGE_OBSERVATION_V1.json`.
- [x] Started next offline profile review: proposed Ukraine / Europe/Kyiv / U.S. English, data-only validator, 12 new tests, related 62 tests / 84 subtests PASS. See `docs/QA_GRAPHICAL_REGIONAL_EXECUTION_AND_PROFILE_REVIEW_V1.md`.
- [ ] Prepare new bounded regional input observation runner and exact plan; country autocomplete and timezone choice not yet verified. New approval including EULA required, no credentials or installation. Final layout, protected credentials, full containment/watchdog, guest KVM, native qualification, rights and publication HOLD. No runtime product changes; full regression not rerun.

## Stage 96B-I3 — country prefix observation preparation
- [x] Restored `26d9ce2129d0a28b313a6296371d65ffe3164255`: 11 manifest entries, 789 archive files, Git fsck and 104 parent synthetic cases PASS.
- [x] Read-only Gateway `job_01M9E7R9WF00G6TYPPJCCEM7N1` exit 0: all four regional receipts, stopped VM, exact config, one target volume, no active tasks or old temp.
- [x] Prepared country prefix runner: exact regional frame, independent review for each of `u`, `k`, `r`, exclusive country intent, no replay or explicit country selection. 135 synthetic cases; related 64 tests/75 subtests PASS. Local exact 15-input transport verified, 47297 wire / 140537 plain bytes, bounded 160 KiB inflation. See `docs/QA_GRAPHICAL_COUNTRY_PREFIX_PREPARATION_V1.md`.
- [ ] New exact owner approval including EULA required: plan `95677d10eec4ff7aa12da6398456fee0c404e1e3abf2aa46498c7e3e8cb00179`, scope `ONE_PVETK_VM117_GRAPHICAL_COUNTRY_PREFIX_OBSERVATION_ONLY`. No live attempt or new payload transfer. After visual/readback qualification, prepare separate country selection / timezone choice; do not assume autocomplete or country-dependent defaults. No additional Next, credentials or installation. Full containment/watchdog, guest KVM, native qualification, rights and publication HOLD.

## Stage 96B-I3 — country prefix V1 execution / caret reconciliation
- [x] Restored 15 manifest entries, 794 archive files, Git fsck and 135 pinned synthetic cases at `192ade2d92f90e0a2c86d73f1a1b723a5b153f93`.
- [x] Actual transport 15/15 exact inputs PASS. Approved V1 consumed; `job_01M9E8A23C00K4TRYZNTG74E05` exit 2, `no stable changed regional page`. EULA and disk Next PASS; Country keys attempted/returned 0/0; no country intent. No retry.
- [x] Independent readback `job_01M9E8KAVN00WSS8H0W8X1Z8GH` exit 0, 14 frame records / 9 unique, exact four receipts, stopped VM and observed postconditions PASS. Pixel decoding `job_01M9E8MRYW00M7JHRA927X2504` exit 0, exactly 17 differing caret pixels. All other pixels identical.
- [x] Held exact two-phase empty Country frame validator and mutation tests; 60 related tests PASS. Evidence in `docs/QA_NATIVE_LAB_GRAPHICAL_COUNTRY_CARET_OBSERVATION_V1.json`; next held review in `docs/QA_NATIVE_LAB_GRAPHICAL_COUNTRY_CARET_REVIEW_V1.json`. No live authority or arbitrary masking.
- [ ] Integrate exact known empty-field phase allowance and bounded independently reviewed prefix-specific fresh frames in a new runner; test and pin V2, require fresh owner scope/EULA. Autocomplete/selection/timezone not observed; credentials, installation, full containment/watchdog, guest KVM, native admission, rights and publication HOLD.

## Stage 96B-I3 — country prefix V2 preparation
- [x] Restored checkpoint `d93d4ff204c647ce96e7ebd19f6216da590ecbef`, 9 manifest entries / 799 archive files, Git fsck and 135 prior synthetic checks PASS. Read-only Gateway `job_01M9E98T2200KSQ7VPG9C8JCQC` exit 0: exact four V1 receipts, stopped VM and no Country intent.
- [x] Integrated two exact empty caret phases, independently reviewed fresh later prefix frames, strict raw hash matching, no masking/replay, consumed-parent verification. 159 synthetic and 72 related unittest cases PASS. Local 17-input exact bounded payload PASS. See `docs/QA_GRAPHICAL_COUNTRY_CARET_PREPARATION_V2.md`.
- [ ] New exact owner approval including EULA required: `e4525f8104ee41b2a92882a7ab7f98ebd7350c2dcd792a8435453415030d2995`, scope `ONE_PVETK_VM117_GRAPHICAL_COUNTRY_PREFIX_CARET_OBSERVATION_ONLY`. No V2 live transport or execution yet. After live observation and readback, plan separate explicit country selection and timezone choice. Credentials, install, watchdog, full containment, guest KVM, native qualification, rights and publication HOLD.

## Stage 96B-I3 — Country caret V2 execution and initial focus reconciliation
- [x] Restored `0c1afd2e799137c3e495b80917fade4a67f0cbfa`: 14 manifest entries, 804 archive files, Git fsck, 159 runner checks PASS.
- [x] Exact V2 transport 17/17 PASS. Approved V2 consumed, `job_01M9E9M0YX00M7RY4996NJ2P7G` exit 2. EULA, disk and regional Next PASS. Both known empty caret phases accepted (OFF/ON/ON). Country-before0 reviewed, marker `job_01M9E9VQ4J00S7NWBFW8E8EFJ8` timed out; `no country focus review`, 0 keys attempted/returned, no Country intent. No retry.
- [x] Independent readback `job_01M9E9XRTA006BK4H30FQ6SSYT` exit 0; 15 frame records / 9 unique, four exact receipts, stopped VM and observed postconditions PASS.
- [x] Held initial-focus reference review, proposed exact known-empty check before and after durable intent for first `u`, subsequent independent visual review retained. 64 related tests PASS. All authority flags false. See `docs/QA_GRAPHICAL_COUNTRY_FOCUS_TIMEOUT_REVIEW_V2.md`.
- [ ] Prepare V3 runner and exact new owner plan for first-key reference gate and bounded later review transport. No input authority granted by the held review. Country autocomplete, selection, timezone, credentials, installation, full containment/watchdog, guest KVM, native admission, rights and publication HOLD.

## Stage 96B-I3 — Country initial-focus V3 preparation
- [x] Restored `93af2cc48e3ed2f6de4e3618787e18d6ddb62576`: 809 byte-matched tracked files and Git fsck PASS. Eight available previous manifest entries match; two missing auxiliary logs noted. Re-ran V2 159 synthetic checks and structural audit separately.
- [x] Read-only Gateway receipt and stopped-host checks `job_01M9F0MA4200NCJ8MDJQHT2ERR` and raw V2 focus-reference/schema check `job_01M9F0RHVF00JEZ9PE92VXZ3Q4` exit 0. V2 consumed, no Country intent.
- [x] V3 runner uses exact known empty caret references for first u before and after exclusive intent, retains later independent semantic reviews, exact fresh comparison and no replay. 186 synthetic checks, 79 related tests and changed runner function length PASS. 19-component strict local transport validation PASS. See `docs/QA_GRAPHICAL_COUNTRY_INITIAL_FOCUS_PREPARATION_V3.md`.
- [ ] Obtain new exact owner approval and EULA consent for plan `31ca74f98075b11f31020cc0cda20be047891ff1d1139d8e4001c3e192ab66d1`, scope `ONE_PVETK_VM117_GRAPHICAL_COUNTRY_PREFIX_INITIAL_FOCUS_OBSERVATION_ONLY`. Live V3 transport and observation NOT RUN. Subsequent country selection, timezone, credentials, network, install, full containment/watchdog, guest KVM, native admission and publication HOLD.

## Stage 96B-I3 — Country V3 pre-dispatch reconciliation and V4 preparation
- [x] Restore V3 checkpoint: 15/15 manifest, 813/813 archive byte match, Git fsck, 186 synthetic tests PASS.
- [x] Owner approved V3, but final pre-dispatch source review reproduced a deterministic cleanup allowlist omission for the two new initial-focus PNGs. V3 NOT RUN; approval unused and superseded. Read-only Gateway `job_01M9F15TM0005S0B75213DWKNB` exit 0, absent V3 artifacts, stopped VM and no active tasks.
- [x] V4 fixes exact cleanup inventory, validates names and file types before deletion, checks V3 absence twice before start; no new guest actions or relaxed input gates. 203 synthetic and 111 related Python tests PASS. Strict 19-component payload validation PASS. See `docs/QA_GRAPHICAL_COUNTRY_CLEANUP_PREFLIGHT_V4.md`.
- [ ] New exact owner approval and EULA consent for V4 `8e57cb776179f6a1102d3ce44daf311c41484b5c99634c632402a21a81331254`. Live V4 transport and observation NOT RUN. Do not dispatch V3. Country selection, timezone, credentials, network, install, full containment/watchdog, guest KVM, cgroup, native admission and publication HOLD.

## Stage 96B-I3 — diagnostic report product-source adoption review
- [x] Country prefix V4 consumed and observed ukr; country selection not performed. See historical result aa797f3f2b7737e2c8d26baa2c8030574f36e18bf562ee93f98a1e3e4b55d9eb. Country Selection V1 plan 63e9aa70010ea4db013e8e43f19b7c1996fa76f63031eafc816be01ff6c39f25 owner-approved, platform execution blocked before attempt; approval unused.
- [x] Restore 817 tracked source files from exact V4 archive/bundle, Git fsck; restore diagnostic readback prototype, 19/19 manifest and 111 tests PASS.
- [x] Adopt read-only diagnostic report contract into actual local source tree, document independent receipt ownership/pin boundary. 32 adjacent tests, 10 new tests and 3 interoperability scenarios PASS. See docs/QA_DIAGNOSTIC_REPORT_ADOPTION.md.
- [ ] Operational producer/consumer wiring and independent durable receipt retention not qualified. Review existing product evidence consumers before considering any runtime change. No live dispatch, product runtime qualification, installation or publication. Platform block persists.

## Stage 96B-I3 — diagnostic evidence consumer review
- [x] Restore local diagnostic adoption checkpoint `97e1609`; 19/19 prototype manifest entries and 111 tests PASS.
- [x] Inspect tracked QA and support evidence consumer references; new diagnostic contract has no operational consumer identified.
- [x] Add bounded two-observation data-only diagnostic consumer with external context/receipt pins and held persistence, cleanup and completeness states. 73 contract tests (12 new), four synthetic interoperability scenarios PASS. See `docs/QA_DIAGNOSTIC_CONSUMER_REVIEW.md`.
- [x] Read-only Gateway `job_01M9F6ZEMD00QE4AY5JG7YTSF1` exit 0: seven manifests, exact V1 plan/runner, VM117 stopped, six V1 receipts absent and no active tasks.
- [ ] Operational acquisition and independently durable receipt retention not implemented or qualified. No live V1 dispatch; platform block unchanged. Native qualification, installer, runtime integration and publication HOLD. Avoid additional synthetic-only layers unless a concrete defect requires them.

## Stage 96B-I3 — diagnostic local artifact acquisition review
- [x] Restore `6baf16552a7cebda8cb1e925bf5f149f5d08ca40`, clean tree and Git fsck; parent patch and prototype archive digests match; prototype manifest 19/19 and 111 tests PASS.
- [x] Implement explicit local read-only receipt/report CLI with bounded regular file reads, two metadata/content observations, supplied independent pins and held-only result. 79 product contract tests (14 new), five prototype interoperability cases PASS. See `docs/QA_DIAGNOSTIC_LOCAL_READBACK.md`.
- [x] Read-only Gateway `job_01M9F77NFX00CC8TEGADVVH6FW` exit 0: seven manifests, exact V1 plan/runner, stopped VM117, six absent V1 receipts and no active tasks.
- [ ] Actual operational producer and independently retained context/receipt pins not available in tracked product. Establish provenance and retention prerequisites before runtime integration. No live dispatch, native qualification, full product regression or publication. Platform block remains.

## Stage 96B-I3 — operational evidence producer and retention boundary review
- [x] Confirm checkpoint `215f332420496e6b785f83c49f251f6b8bd7f848`, patch and prototype archive SHA256, Git fsck, 19/19 prototype manifest entries and 111 prototype tests.
- [x] Expanded selected offline regression: 205 product tests across 21 modules, all PASS. Not full product regression.
- [x] Inspect existing product evidence producers and retention: QA writers explicitly held, core self-digest evidence format distinct, no operational diagnostic producer or independent pin store established. See `docs/QA_DIAGNOSTIC_OPERATIONAL_ADOPTION_REVIEW.md`.
- [x] Read-only Gateway `job_01M9F7HWNV00VDHJN7DX5BGZBA` exit 0, seven manifests, exact plan/runner, stopped VM117, six absent V1 receipts, no active tasks.
- [ ] Operational producer, independent pin retention, runtime integration, native selection/timezone qualification and publication remain HOLD. No further speculative synthetic layers. No repeated blocked dispatch.

## Stage 96B-I3 — extended offline product regression
- [x] Confirmed clean checkpoint `47cca82`, Git fsck, engineering rules and resume.
- [x] Ran 446 QA tests (43 Python modules), 574 other product tests (71 Python modules), and 117 Node tests (13 JS files): 1,137 PASS, no skips or failures reported.
- [x] Recorded explicit coverage, digests and remaining 42 Python modules in `docs/QA_EXTENDED_OFFLINE_REGRESSION_REVIEW.md`.
- [x] Read-only Gateway `job_01M9F84Z6600PBJSBH4K28W3XM` exit 0: seven manifests, exact V1 plan/runner, stopped VM117, six absent receipts, no active tasks.
- [ ] Qualify remaining local fixture modules; full product regression not yet complete. Operational producer, independent pin retention, runtime integration, native qualification and publication HOLD. No repeated blocked dispatch.

## Stage 96B-I3 — complete local regression, 2026-12-13

- [x] Restored fec144153d0590c571f1d64b5a04deda24fb05a6 from the verified bundle. All 817 files matched the tar archive. Applied five review patches in sequence.
- [x] Ran 1,371 Python tests across all 156 modules, including 351 tests from the 42 deferred modules. All 117 JavaScript tests passed. No skips.
- [x] Verified six reproducible private builds, 288 files and zero path collisions. No packages installed or retained.
- [ ] Operational producer, independently retained pins, native qualification, licensing and publication remain open. Do not repeat blocked dispatch.

## Stage 97 — native PVE API integration (P0)

- [x] Toolkit API below `/nodes/{node}/toolkit` as native `PVE::RESTHandler` classes with documented privileges and `proxyto => 'node'`. One `Nodes.pm` registration replaces the `Scan.pm` and `AnyEvent.pm` hooks; old blocks are removed on install.
- [x] SR-IOV and Time Sync services moved from HTTPS ports 9876/9877 to root-only Unix sockets behind the native API. Own ticket/CSRF checks, peer proxies and their dependencies removed.
- [x] UI calls go through one helper, `PVEToolkit.toolkitRequest`. Generated bundles are rebuilt by `tools/build_ui_assets.py` with a `--check` test.
- [x] Kept by decision: `Qemu.pm` pre-start hook and nine operation guards (known upgrade risk).
- [x] Offline: 1,381 Python tests (37 failures, all from the missing `/proc/self/net/tcp6` in the build container) and 122 JavaScript tests pass. Six private packages rebuild, 286 files, no collisions.
- [x] PVE update survival: patches are idempotent (repeat install gives identical bytes, removal gives stock bytes), dpkg triggers cover all three patched files and the triggered refresh reloads the PVE API through `pve-api-updates`. Covered by `tests/test_integration_idempotence.py`.
- [x] Qualified on the two-node PVE 9.3.1 lab (2026-12-15): Nodes.pm anchor, `pvedaemon` and `pveproxy` reload, `0600 root` sockets in `0700` folders and cluster forwarding both ways. See the lab results in docs/NATIVE_API_INTEGRATION.md.
- [x] Browser rendering on a lab node (2026-12-23): all views open in the light and dark theme after a real login. Storage inventory did not open and is fixed. Publication stays on hold.

## Overview: problems first, 2026-12-24

- [x] First tab "Requires attention": node, object, problem, what to do and a jump to the native page. An offline node is one line. A local storage that is not available on an online node is now reported.
- [x] Automatic refresh every 30 seconds while the page is visible; the selected line stays selected.
- [x] Offline tests and a local browser check (ExtJS 6.2 with a stand-in for the PVE pages, English and Russian).
- [x] Browser check on a PVE 9.3.1 lab node after a real login (2026-12-24, commit 5188d8b, ExtJS 7.0): list, jumps, refresh with a selected line, hidden tab, slow and missing answers, limited users, both themes PASS. No measurable load from the refresh. Names cut off at 1280 px were found and fixed.
- [ ] A node that really goes offline while the page is open. NOT_RUN; PASS with a changed answer in the browser.
- [x] Problems inside the modules in the list: UPS, SR-IOV drift and failed restore, chrony and the time sources. Short reports only, one module of a node at a time. Offline tests.
- [x] Lab run of the module problems on two PVE 9.3.1 nodes (2026-12-24): chrony and the time sources, a simulated UPS, stopped services, rights and repeated installation at a8b352e; times, rights and load again at 8f97898; layout in both languages and themes at 8c9df43. PASS. The defects found were fixed. SR-IOV drift and the short wait for the UPS collector: SIMULATED.
- [x] SR-IOV drift of an emulated adapter in the list (2026-12-26). PASS.
- [ ] SR-IOV drift with a real adapter in the list. NOT_RUN.

## Russian translation and cut-off text, 2026-12-24

- [x] SR-IOV, Virtual NVMe, Time Sync, Storage inventory and Diagnostics are translated, together with the server messages they show. Names of devices, fields and commands stay in English on purpose.
- [x] `tests/test_ui_translation.py` fails when a page text or a listed server message has no Russian translation, or when a listed Core, SR-IOV, Time Sync or Virtual NVMe message no longer exists in the server code.
- [x] Columns, toolbars and notes that cut their text at 1280 px are fixed, also in the 670 px that PVE leaves for a page. Local browser check of 24 views, 670 to 1600 px wide, with sample data (ExtJS 6.2, Russian).
- [x] Tooltips in Diagnostics, the overview and the detail windows show their text as plain text. Before, HTML inside a log line could run in the browser.
- [x] Browser check on two PVE 9.3.1 lab nodes (2026-12-24, commit ec3e8fb, ExtJS 7.0): all pages in Russian at 1280 and 1600 px and in the dark theme, and in English at 1280 px. No JavaScript or HTTP errors, no English texts apart from names and raw log lines; HTML in a log line stays text in the tooltip. A few narrow SR-IOV columns and "VM" in Russian window titles were fixed after this run and checked in a local browser only.
- [x] SR-IOV tables and dialogs with an emulated adapter, in English and Russian (2026-12-26). PASS after repairs.
- [ ] Dialogs of Virtual NVMe that are switched off, SR-IOV with a real adapter and the UPS pages with a physical UPS. NOT_RUN.
- [x] Virtual NVMe migration asked for version 2.4 of the module on the target node, but the package has version 0.1.0. Nodes now compare a protocol number (`pve-toolkit-vnvme --protocol`), chosen by the owner on 2026-12-26.
- [x] The migration dialog, which is switched off, no longer names version 2.4.
- [x] Virtual NVMe writes a durable record before a change, checks the VM after a failure and releases the record only after this check. Writes stay switched off. Offline tests and a run on three nodes in containers with real PVE packages; see docs/VNVME_DURABLE_RECOVERY.md.
- [ ] Virtual NVMe recovery on lab nodes: block storage, real power loss, move and migration. NOT_RUN.
- [x] Translated: the firmware check line with two versions, the systemd state and result of chrony in the VM details, and the names of SR-IOV operations in the job list. Offline tests; the pages were not opened in a browser.

## Privacy and release readiness (PRV), 2026-12-15

Based on the external privacy audit of `d746763`. These steps do not touch the VM qualification environment.

- [x] PRV-1: commit metadata rule in ENGINEERING_RULES.md, `CLAUDE.md` pointer, commit-msg hook `tools/git-hooks/commit-msg` and approved identities in `tools/privacy_policy.json`.
- [x] PRV-2: `tools/privacy_audit.py` with tests (`tests/test_privacy_audit.py`), pinned gitleaks 8.30.1 and `.gitleaks.toml`. Checks commit metadata, all files of HEAD, all file versions in the selected history (including later removed ones and link targets) and pull request text in CI; private file names are reported as neutral ids. Full history of all refs: PASS with gitleaks 0 findings; 59 commits before the baseline `d746763` use legacy identities (warning only; blocked on newer commits). See docs/PRIVACY_AUDIT.md.
- [x] PRV-3: owner approved removing session links (2026-12-15). They existed only on the PR 1 branch; its commit messages were rewritten (new head `009cd86`, trees unchanged) and the policy exceptions removed. Old commits may stay reachable on GitHub by SHA until GitHub removes them.
- [x] PRV-4: owner statement (2026-12-23): all code in this repository belongs to the owner and was written by AI tools under the owner's direction. Licence chosen by the owner (2026-12-23): AGPL-3.0-or-later, matching Proxmox VE. The choice covers the licence only; it does not approve publication. Source scan of the same day: no bundled third-party library, no licence text, no foreign copyright header and no binary file other than the Debian changelogs; Python, Loguru, Rich, Questionary, cryptography, Perl, Ext JS, Proxmox VE and NUT are used from system packages only. Done: `LICENSE` in the repository, the same text in the Core package (`/usr/share/doc/pve-toolkit-core/AGPL-3`) and a `copyright` file in all seven packages; the UPS file credits the public NUT device data library for the adapted numeric examples; `tests/test_package_copyright.py` keeps them in step. Still open elsewhere in this file: the review of the historical library and prior repository, and the final rights validation before any distribution.
- [x] PRV-5: example IPs in the Time Sync UI (`192.0.2.10`) and the unattended profile test (`198.51.100.117/24`) moved to documentation ranges. The bundle generator is not in the tree, so the generated `pve-toolkit-pve-timesync.js` received the same one-line change.
- [x] PRV-6: package scan (`scan --build-debs`) passes for all seven packages now that each has a `copyright` file (2026-12-23, without gitleaks; CI runs gitleaks on the source).
- [x] PRV-7 (part): CI workflow `.github/workflows/privacy-audit.yml` runs on GitHub for pull requests and pushes; green on the `stage96bb3` head `a9b6128` (2026-12-23). PRV-4 and PRV-6 are done; a release receipt still needs the release check with gitleaks and built packages on the exact candidate.
- [x] PRV-8: recipients get the source from the public repository. The field `Homepage` of a built package names the full commit (AGPL-3.0 section 6), also when two commits have the same time. The overview and the VM tabs SR-IOV and Virtual NVMe have a button "Source code" (section 13), so users without `Sys.Audit` see it on the tab Virtual NVMe; the tab SR-IOV is not shown to them. See docs/SOURCE_AND_RIGHTS.md. Offline tests and lab nodes, 2026-12-27.
- [x] Review of the historical library and prior repository: the owner confirmed on 2026-12-27 that the code is the owner's own. A comparison of all code versions in the Git history with Proxmox VE, NUT and mstflint found no copied file or function (docs/SOURCE_AND_RIGHTS.md). The earlier repository itself was not available.
- [x] The owner decided on 2026-12-27 that version 0.1.0 will be published with the five standard packages and the optional UPS package. The QA package is internal. `PUBLICATION_HOLD` is removed. Steps: docs/RELEASING.md; contents and limits: docs/releases/0.1.0.md. QA admission stays on HOLD.
- [x] Version 0.1.0 is published: tag `v0.1.0` on `b998c54`, built twice with equal checksums, release audit passed, update checked on two lab nodes and removal with first installation on one (2026-12-27). Not checked there: SR-IOV with an adapter and the UPS pages with a device.

## Optional UPS monitoring for PVE 9.3

The [UPS Manager audit](docs/ups/AUDIT_2026-12-27.md) documents the
reproductions and acceptance checks. Follow [issue #64](https://github.com/iSentinel/pve-toolkit/issues/64)
for progress. These are proposed stages, with hardware qualification tracked
separately from code review.

- [ ] UPS-09 — Correct the nine audit findings.
- [ ] UPS-10 — Share one status contract.
- [ ] UPS-11 — Redesign the read-only overview.
- [ ] UPS-12 — Recover missing journal intervals.
- [ ] UPS-13 — Map power dependencies.
- [ ] UPS-14 — Track battery health and power history.
- [ ] UPS-15 — Diagnose notification delivery.
- [ ] UPS-16 — Measure and improve polling cost.
- [ ] UPS-17 — Build a read-only shutdown simulator.
- [ ] UPS-18 — Record physical acceptance separately.

### Existing UPS work and acceptance

- [x] Add a private, read-only add-on for an existing local NUT server.
  Keep all standard installer profiles unchanged and lifecycle guards active.
  See [the UPS guide](docs/ups/README.md).
- [x] Record a bounded history per device, export offline reports and
  distinguish stale data, driver disconnects and communication recovery.
  Exercise the inactive timer templates in an isolated Debian guest.
- [x] Register UPS at /toolkit/ups through the Core Nodes.pm integration.
- [x] Read history through a protected, fixed GET route using the selected
  node's Sys.Audit permission. Test synthetic users, restricted tokens,
  optional package absence and native PVE method registration.
- [x] Use the existing Core integration and dpkg trigger. Test repeated
  application, upstream replacement and byte-exact removal on copies.
- [x] Check the Ext JS view using a local browser and simulated API calls.
- [x] Show the count of unavailable UPS histories alongside the working
  device selector. Clear the count on recovery or access denial.
- [x] Compare the selected node's UPS script with the file served by the
  web node. Test missing files, different builds with the same version
  and retry after failure in a local browser.
- [x] Keep history visible after a recent failed poll, clear current values
  and test driver recovery, report expiry and access denial.
- [x] Summarize observed battery periods, sample count, elapsed intervals
  and lowest charge in the node window and offline exports. Test isolated
  samples, calibration, missing polls and the 120-sample API boundary.
- [x] Install hold lifted for lab nodes (PR 11, 2026-12-23). Lab runs on
  two PVE 9.3 nodes without a physical UPS: install, reinstall, upgrade,
  PVE package replacement, removal and purge PASS; real users and API
  tokens get 200, 403, 404 and 401 as expected, also through the other
  node. A cluster where only some nodes have the package is not
  supported; see [the integration review](docs/ups/INTEGRATION.md).
- [x] Check the script comparison between nodes in a real browser (lab,
  2026-12-26, e705e6b, English and Russian, through both web nodes). The
  pages compare the UPS page script of the selected node with the one of
  the web node. Same script: PASS. No raw error and no cut-off text: PASS.
- [x] Found in that run: with a different script on the other node the
  page was blocked with "Cannot load the matching UPS interface" and named
  no node; with no script on the other node its menu entry disappeared
  without an explanation. Now the message names the node and the web
  node and asks to check the connection first, because the browser cannot
  tell a script of another build from a broken connection. A node without
  the package keeps its entry when the web node
  has the package; the page says what to install. Offline browser tests.
  The Datacenter entry still needs the package on the web node.
- [x] Lab repeat of both messages (2026-12-26, build 7f29b7b, two PVE
  9.3.1 nodes, real browser, English and Russian; run by the status
  contract work). Different script on the other node: the message names
  both nodes, PASS. Package removed on the other node: its menu entry
  stays through the web page of the node that has the package and says
  what to install, PASS. Through the web page of the node without the
  package there is no entry for that node or for Datacenter, as designed.
- [x] Report power changes through the notification system of PVE:
  battery operation, low battery, battery replacement, missing readings
  and the end of each. Own templates and service, no patched PVE file.
  Offline tests with stand-ins for the PVE modules.
- [x] Lab run of the notifications on two PVE 9.3.1 nodes with simulated
  UPS devices (2026-12-24, commit 069f860): queueing from the restricted
  service, delivery from both nodes, filters, two runs at once, removal
  with and without a waiting message, stopped PVE worker PASS.
- [x] Read the UPS every 10 seconds while it runs on battery, and keep a
  log of power cuts for a year with a tab of its own. Histories keep
  their format and about one reading a minute.
- [x] Lab run of the frequent readings and the log of power cuts on two PVE
  9.3.1 nodes with simulated UPS devices (2026-12-24, commit 35e2132; the
  interval, notifications and thinning in full at c64a906): restart of a
  node, missing readings, clock set back, removal during a reading,
  upgrade, permissions on both nodes and the tab after a real sign-in PASS.
  A physical UPS is NOT_RUN.
- [x] Check whether NUT can shut the node down in a power cut: upsmon, its
  sign-in and role, battery time against the slowest shutdown, and HA.
  Read-only command, API report and tab. Offline tests and a run with
  upsd, upsmon and dummy-ups of NUT 2.8.1.
- [x] Lab run of the shutdown check on two PVE 9.3.1 nodes with simulated
  UPS devices (2026-12-24, commit e52f822; NUT roles and faults, battery
  and API rights in full at 5f16935 only): 13 of 13 cases PASS after two
  fixes. A real `upsmon -c fsd` took 142 s, the check allowed 235 s.
  Second run at bd85cef with settings faults, silent NUT servers and up to
  16 requests at once: PASS, but with 16 at once 2 of 1600 requests failed
  (docs/ups/INTEGRATION.md). A physical UPS is NOT_RUN.
- [x] Page of the Datacenter with all UPSes of the cluster and the nodes
  they power. Read-only. Offline tests and a local browser check (ExtJS
  6.2, English and Russian).
- [x] Lab run of the Datacenter page on two PVE 9.3.1 nodes with simulated
  UPS devices (2026-12-24, commit 348b66f; API rights, timing, a stopped
  driver and expired readings at c256e67 only): browser in both languages,
  battery and mains, stopped upsmon, missing and older package, a node
  that was really shut down PASS. A physical UPS is NOT_RUN.
- Short power cuts, charts of a month and a year, and notification rules
  are listed once, as UPS-03, UPS-05 and UPS-06 below.
- [ ] Unplug and reconnect a physical UPS: the history must stay and the
  current readings must clear. Verify device ownership. NOT_RUN, waits
  for hardware. Release remains on hold.
- [x] UPS-08 preparation: the planned UPS (APC Smart-UPS 1400INET on a
  USB to serial cable) is read by the NUT driver `apcsmart`. The driver
  was run against a pretend UPS (SIMULATED, 2026-12-26): values, states,
  serial number, enrollment, a silent line and the port check PASS
  without code changes (docs/ups/LAB.md). The real unit and cable are
  NOT_RUN.

## Product development review, 2026-12-26

See [the product and engineering review](docs/reviews/PRODUCT_DEVELOPMENT_2026-12-26.md).
Prioritize native-first operations, exact-candidate functional CI and the
remaining safety gates before adding new management functions.

- [x] DEV-01: functional CI for Python, JS, Perl routes, generated assets
  and reproducible packages, separate from the privacy audit; see
  tests/README.md. On 2232802, 1877 Python and 225 browser tests passed and
  seven packages were reproducible. Two native UPS tests are skipped
  (UPS-02). Offline evidence only, no lab run.
- [x] DEV-02: native PVE update matrix in its own daily GitHub check
  (docs/NATIVE_API_INTEGRATION.md, "Update matrix"). The repository has one
  pve-manager 9.3 version so far; later ones are picked up by the check.
- [x] DEV-05, first part: the Core UI, the UPS pages and the UPS history are
  split into files with one task each. The pages behave as before: the UPS
  browser file is byte for byte the same, in the Core file only the wrapper
  lines of the parts are new. Open: the other large modules.
- [x] DEV-05, second part: performance.py keeps the command line; its 178
  definitions moved without a change into 11 files perf_*.py, one for each
  task (state files, processes, network, RDMA, listeners, jobs and others).
- [x] DEV-05, third part: the Virtual NVMe engine (Python) and its browser
  file are split the same way.
- [x] DEV-05, fourth part: VirtualNVMe.pm keeps the API methods. The subs
  moved without a change to Helper.pm, Access.pm, Worker.pm and Move.pm in
  PVE/VirtualNVMe. Move and migration are not checked on a lab node.
- [x] Lab run of DEV-05 and DEV-06 on two PVE 9.3.1 nodes (2026-12-26,
  7f29b7b): installation twice, all pages in English and Russian, one
  pveperf and one disk usage job, the Virtual NVMe reads, a user without
  Sys.Audit, a node that does not answer and a node without the UPS package.
  PASS, except the SSH trust window. It failed because ssh_trust.py still
  imported `run` from performance.py. The import is corrected and
  `tests/test_module_imports.py` now finds such names. NOT_RUN: the window
  after this repair, the detail window of "Requires attention" (it did not
  open within 15 s) and the answer of a service to a refused caller.
- [x] Performance jobs could not start on any node: the Core package itself
  made the empty folder /var/tmp/pve-toolkit-performance, and this folder
  blocks new jobs. The package now removes it when it is empty, and the
  message for a folder with old records says what to do.
- [x] Lab run of these repairs and of the SR-IOV status format on two
  PVE 9.3.1 nodes (2026-12-27, local commit a682d24, English and Russian). PASS: jobs
  start without a manual step after an upgrade and after a new
  installation, the SSH trust window, the SR-IOV pages with a stopped
  service, without Sys.Audit and with stale data. The detail window of
  "Requires attention" opens for eight kinds of rows; in the run before the
  test script pressed the button while the list was empty. FAIL: the
  refusal of a performance job stayed English in Russian, and the SR-IOV
  backups reported a failed read in a message window and as "No retained
  backups". Both are repaired; the repeat on the same day PASS on a build
  that joins this work with PR 63 (local commit 5b33602): six packages installed twice,
  70 views per language and node without a JavaScript error, one pveperf
  job. NOT_RUN: attention rows for UPS, SAN paths, SR-IOV drift, high memory
  and different versions.
- [ ] A refused performance job is introduced with "Start response
  unavailable; job outcome unknown", although nothing was started.
- [ ] DEV-03: Virtual NVMe capability negotiation is done (PR 32, PR 35);
  mutation stays on HOLD until durable recovery is qualified on lab nodes.
  Lab run on two PVE 9.3.1 nodes (2026-12-26, e705e6b): the read-only
  preflight ran on both nodes and does not allow fault tests (two nodes and
  a quorum device, not three nodes); reads work on a disposable VM; writes
  stay off, 19 of 19 attempts by command line and API refused with nothing
  changed: PASS. The seven fault cases (competing writers, expired lock,
  quorum loss, worker crash, authority drift, corrupt record, descendant
  containment) are NOT_RUN: they need three voting nodes and admitted
  writes.
- [x] DEV-04: RESUME.md describes the state after PR 44 and
  docs/FRESH_STATE_REVIEW.md no longer says that installation is held.
- [x] DEV-06, first part: one status format for the overview, Diagnostics,
  Time Sync, Storage inventory and the UPS pages (docs/PRODUCT_DESIGN.md,
  "Status format"). Offline evidence only, no lab run.
- [x] DEV-06, second part: Performance, Network / RDMA and Virtual NVMe use
  the same format. Lab run: see DEV-05.
- [x] DEV-06, third part: SR-IOV uses the same format. The cluster table
  shows a value that a node did not report as "Unknown", not as "No" or 0.
  Lab run see above. Added after it, with offline tests only: late answers
  are ignored in all views, and the cluster table marks partial answers.
- [x] DEV-07: a busy API worker no longer loses Toolkit requests; it answers
  HTTP 503 instead (docs/NATIVE_API_INTEGRATION.md, "Many requests at
  once"), and the pages repeat the request. Checked with the real PVE web
  server in a container and offline browser tests. Lab run on 2026-12-26 at
  2640a97: nothing lost, but the older build lost nothing in that run
  either. The Virtual NVMe routes have the same limit, and all open views
  share one queue for each node (lab run at 5811805). An answer that is not
  JSON ends the loading (lab run at f0b6df9 PASS); Performance then says
  "Unavailable", the other pages say "Invalid server response".
- [x] Toolkit audit, first part (#76, #77, #78, #79, #80): modules that were
  not asked leave the overview "Partial"; different reports about a shared
  storage give the same warning in any order of the nodes; cluster and
  storage reads end without a usable answer; a forgotten module list is
  never shown; chrony gets its earlier sources back after a failed restart.
  Offline tests only, no lab run.
- [x] Toolkit audit, second part (#81, #82, #83, #84, #86): an unknown boot
  restore or time state is shown as unknown with its reason and leaves the
  overview "Partial"; the disk scan shows the space on the disk next to the
  file length, counts a file with several names once and names what it could
  not read; the overview shows the full Core version of each node. The
  cluster table of #81 was repaired before, and now has a test for
  overlapping reloads. Offline tests only, no lab run.
- [x] DEV-08: kept packages have the commit time in their version. The
  installer shows the change of each package, replaces a rebuilt one by
  itself and goes back only on request (Core INSTALLER.md). Checked with APT
  on small test packages and on both lab nodes (2026-12-26, 2640a97):
  upgrade, unchanged, rebuilt Core, refused and allowed downgrade PASS.
- [x] DEV-09: the check "Page layout" opens all pages in the real PVE web
  interface with made-up data, in two languages, themes and window sizes
  (tools/README.md, "ui_layout_check.js"). The mistakes that it found are
  repaired. Lab run on 2026-12-26 at 2640a97: 76 views in four looks on
  node A and in one look on node B, no text cut off, covered or unreadable,
  no script errors. SR-IOV and RDMA tables with data PASS on an emulated
  adapter (2026-12-26). NOT_RUN: the online firmware window, the Virtual NVMe table with data and its
  Parameters and Detach windows (attach is refused), the Time Sync Configure
  window (the server does not allow it), the details of "Requires attention"
  (nothing to show).
- [x] UPS-01: summary integrity and local shutdown status. Offline
  regression on 5c358f8 passed 59 Python and 57 browser tests.
- [x] UPS-02: all offline UPS suites run in Actions. On 4dfaa41,
  298 Python and 57 browser tests passed. The native permission and
  registration tests run in the job "UPS with PVE modules" with signed PVE
  packages that are only unpacked. Both tests had gone stale while they
  were skipped and are repaired. Recheck each candidate.
- [x] UPS-03: power cuts shorter than the time between two readings, from
  the messages of upsmon in the journal. Offline tests; the messages were
  checked with a simulated UPS on PVE 9.3.1.
- [x] UPS-04: tell whether a node with several UPSes can do without one, and
  when not all nodes answered. Offline tests.
- [x] UPS-05: hourly values for charts of 30 and 365 days. Offline tests and
  a local browser check (ExtJS 6.2).
- [x] UPS-06: notification rules in the web dialog after a real sign-in, on
  two PVE 9.3.1 nodes with a simulated UPS (2026-12-26, commit be18b0c):
  regex, inverted and severity rules, rules for `ups` and `event` made with
  `pvesh`, one message for each change, dry run PASS. The same run checked
  the changes of PR 27: PASS except for an old UPS line in Overview after
  the permission for a node was taken away and given back. Fixed.
- [x] Lab run of UPS-03 to UPS-05 on two PVE 9.3.1 nodes with simulated UPS
  devices (2026-12-26, commit a5f5e7b; that fix, MINSUPPLIES and a rule for
  `event` at d35b22f): short and normal power cuts, calibration, restart of
  a node, two UPSes, charts in both languages and themes (year of values
  SIMULATED), rights, damaged files, upgrade and removal PASS. If upsmon
  stopped during a power cut, the shortest time was too long; fixed, repeat
  on the lab PASS (2026-12-26, f0b6df9). upsmon seen on 127.0.0.1 and [::1]
  as local, and a remote address not: PASS.
- [x] The shortest time of a power cut that only upsmon saw was too long by
  up to `POLLFREQALERT`: 8 s were recorded as at least 10 s (lab,
  2026-12-26). Fixed with offline tests; repeat on the lab PASS
  (2026-12-26, e705e6b, two nodes, six cuts of 5, 8 and 11 s: the shortest
  time was never above the real cut). The value is safe but loose: a 5 s
  cut is recorded as at least 0.001 s.
- [x] A collector that was killed during a reading (SIGKILL, loss of power)
  continues with the next regular reading, which checks the UPS again
  (owner decision, 2026-12-27). Before, `enroll --resume` was needed.
  Offline tests only, no lab run and no real loss of power.
- [x] UPS-07: export counts of nodes and power sources from the Datacenter
  without names, addresses or individual readings. Offline tests cover
  partial access, shared sources, expired readings and access withdrawal.
  See [the cluster summary](docs/ups/README.md#save-a-cluster-summary).
- [x] UPS-07: the Datacenter status line reports changes in a live region.
  A reading refresh keeps the chart controls in place. Keyboard users get
  the time with readings for each point. Offline tests cover changes of
  power, gaps, lost access and the rolling chart window.
- [x] UPS audit, first part (#65, #66, #67, #68, #73): the shutdown check
  compares the port of the NUT server, a load above 100 % is always a
  warning, a battery test gives no advice for a power cut, readings expire
  while a slow node is asked, and messages show seconds. Offline tests
  only, no lab run.
- [x] UPS audit, second part (#70, #71, #72): messages of upsmon that could
  not be read are read again and lost times are named; the page of the
  Datacenter tells the settings apart from what is confirmed now; history,
  log, charts, notifications and pages use the same limits of 180 seconds.
  Offline tests only, no lab run.
- [ ] UPS-07/08: accessible UI and dedicated physical UPS acceptance. Charts
  of 30 and 365 days work with the keyboard in both languages (lab,
  2026-12-26, f0b6df9, year of values SIMULATED). Screen reader and
  physical UPS: NOT_RUN.
