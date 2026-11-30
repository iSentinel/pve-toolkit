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
- [x] Initial source review of native task identity; see docs/NATIVE_TASK_REVIEW.md.
- [ ] Verify native task/UPID identity, exact owner, node and VM authorization at submission, execution and observation; qualify API worker attribution and journal delivery.
- [ ] Qualify actual pmxcfs mount/quorum, cross-node concurrency, backing-device identity, backup durability, recovery state and failure/crash handling. Virtual NVMe transfer and migration remain held.
- [ ] Validate SR-IOV recovery/restore transaction completion, native hardware ownership, reboot behavior, backup identity and external writers. Do not release unqualified barriers.
- [ ] Qualify Time Sync task reconciliation, peer TLS/authentication, retention admission and host/guest operation ownership; guest configuration writes remain disabled.
- [ ] Qualify Performance listener and process containment, durable cancellation, startup recovery, resource limits and explicit retention. Do not execute a measurement without qualified admission.
- [ ] Validate native SAN device schemas, non-root ACL, device identity, actual active paths, RDMA and advanced transport gaps. Native PVE owns native storage operations; Toolkit provisioning is advisory only.
- [ ] Reduce remaining PVE-owned integration hooks; authenticate pristine package inputs, verify explicit ownership and deterministic patch/rollback without changing foreign state.
- [ ] Design separately authorized, bounded support archive collection and retention; current visible observation exports are not support bundles.
- [ ] Complete QA disposable-resource admission and qualification workflow without relying on historical reports.

## Qualification and delivery
- [ ] Fresh source, unpacked DEB, archive and sensitive-data audits; verify reproducibility and exact package contracts.
- [ ] Native PVE 9.3 isolated-lab ACL, task, hardware, browser/theme, crash/recovery, install/update/remove and compatibility acceptance. Offline regression does not substitute for these.
- [x] Prepare a new local repository with a single root commit and audit its source export. No remote publication authorized.
- [ ] Separate review of historical library, prior repository and server files; no deletion or migration by this source checkpoint.
- [ ] Exact candidate digest and explicit release approval after all safety, rights and lifecycle gates pass.

Current checkpoint and test scope: `RESUME.md`. Current state and admission boundaries: `docs/FRESH_STATE_REVIEW.md`.
