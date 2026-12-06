# PVE Toolkit 0.1.0 — development roadmap

Target: Proxmox VE 9.3, Debian 13. Five standard packages and one optional QA package.
Private development only. Installation, removal, publication and QA campaign admission are HOLD.

## Current source and architecture
- [x] Product-specific package metadata, version, names, UI and private proxy routes.
- [x] Native-first observation workspace, storage inventory and diagnostic delegation.
- [x] Independent package ownership boundaries; no automatic adoption or removal of foreign configuration.
- [x] Current-state documentation and independent QA source scope.
- [ ] Audit remaining internal generic names and dormant/unreachable lifecycle and QA code; retain explicit refusal until qualified.
- [ ] Validate all bundled code rights, licenses and third-party notices before any distribution.

## Safety and native integration
- [x] Stage 96B-A: implement bounded Perl capture and offline unknown-outcome/rollback guards; see docs/VNVME_CAPTURE_BOUNDARY.md.
- [ ] Complete Stage 96B: Bound Virtual NVMe Perl `_run_helper`, `_helper_version`, `_run_logged` before line accumulation; qualify nested process cleanup, explicit deadlines and cancellation. Propagate unknown mutation outcomes; no automatic replay, rollback or recovery release on uncertainty.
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
- [ ] Finish native task/UPID qualification: native task log/observation delivery, live non-root/token tests and cross-worker state changes. Offline gates are not live qualified.
- [ ] Qualify actual pmxcfs mount/quorum, cross-node concurrency, backing-device identity, backup durability, recovery state and failure/crash handling. Virtual NVMe transfer and migration remain held.
- [x] Stage 96B-D1: offline SR-IOV indexed PF/VF identity, independent MAC readback, same-count drift refusal, reviewed no-op guard and retained receipt identity checks; see docs/SRIOV_RESTORE_REVIEW.md.
- [x] Stage 96B-D2: fresh persisted scope and independent runtime MAC observation; report count drift, MAC drift, held or unknown evidence without advertising automatic repair. Validate MAC-only reviewed plans in UI; offline regression.
- [x] Stage 96B-D3: enforce cooperating root-local intent admission for bulk restore, reject foreign-node receipts and implicit preflight restore; check marker identity before guarded writes/completion; stop on failed PF and retain uncertain outcome. Offline regression only.
- [x] Stage 96B-D4A: strict boot oneshot observation, offline guest impact model including retained VF identity, no start authority; grouped regression and private DEB checks.
- [x] Stage 96B-D4B (offline slice): union resolved current/effective pending PCI claims; reject conflicting PF/VF identity; review current/pending hook identity against pinned candidate bytes without granting authority.
- [x] Stage 96B-D4C (partial read-only slice): inspect installed native PCI parser/selection and pending contracts; probe direct BDF and conflicting host/mapping rejection. Project all native alternatives and incomplete/foreign-node claims without reservation or authority.
- [ ] Stage 96B-D4C: verify native PCI mapping/pending/migration resolution, explicit hook ownership and manual/startall/HA/migration/reboot evidence on an authorized isolated lab; see docs/SRIOV_RESTORE_REVIEW.md.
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
- [ ] Validate native SAN device schemas, non-root ACL, device identity, actual active paths, RDMA and advanced transport gaps. Native PVE owns native storage operations; Toolkit provisioning is advisory only.
- [ ] Stage 96B-H1: review held Core integration rollback; validate exact path allowlist, original and candidate byte identities, stable file observations and reject foreign changes. Initial source review only; see docs/INTEGRATION_ROLLBACK_REVIEW.md.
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
- [ ] Native PVE 9.3 isolated-lab ACL, task, hardware, browser/theme, crash/recovery, install/update/remove and compatibility acceptance. Offline regression does not substitute for these.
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
