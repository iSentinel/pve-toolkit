# PVE Toolkit — current state and authority contracts

Private source assessment, not a live qualification. Missing, invalid or inaccessible state is unknown, not proof of safety. Do not import, delete, overwrite or adopt foreign records automatically.

| Area | Current contract and remaining qualification |
| --- | --- |
| Core integration | Current explicitly owned markers only; integration, package lifecycle and service refresh remain held. Verify authentic PVE anchors, native extension alternatives, drift and rollback. |
| Storage | Native SAN and plugin observation; no competing session controller or storage mutation. Device identity, non-root ACL, actual path and usage evidence remain unqualified. |
| Diagnostics | Native journal/task delegation within native authority; visible log observation export is separate from collection. Independent archive collection, retention and actual native delivery/attribution remain unqualified. |
| Performance | Explicit observation, bounded capture and scoped job state. Durable intent, retained listener/port barriers, owner identity and cancellation are not release authority. Full descendant containment, cgroup delegation, native network and crash/recovery qualification remain open. |
| Time Sync | Versioned task-result envelopes bind task, node, action, owner and VM identity where relevant; pending and result publication are separate from execution proof. Native task submission and observation must be reconciled; peer TLS/auth, retention and live ACL require qualification. Guest writes refuse. |
| SR-IOV | Job publication, startup observation, cooperative execution intent and bounded recovery/backup observations. Native journal events are separate from recovery evidence. Restore, external writers, identity, crash durability and transaction completion require live qualification; retained barriers must not be cleared on ambiguous evidence. |
| Virtual NVMe | Public REST/CLI writes and UI mutation submission are held even with a clear marker; read-only diagnostics and repair preview remain. Nonempty native backing activation is independently held; unmanaged/empty activation remains a no-op. Internal engine paths and actual hook integration remain unqualified. The development-only intent validator grants no mutation or release authority. Transfer and migration remain held. Fixed native events, no broad VM archive access. Python command capture is bounded, with uncertain mutation results explicitly identified. Perl capture and unknown-outcome rollback guards implemented offline; SIGQUIT handled, fresh worker ACL/UPID and backing checks added. Nested containment, native cancellation integration and durable recovery remain open. |
| QA add-on | Disposable lab resource admission and release readiness remain held; unqualified reports cannot establish acceptance. |

## State inventory

The following are source-observed path families, not verified host contents or deletion targets.

- Core inventory/cache: `/run/pve-toolkit/cache`, `/var/lib/pve-toolkit/module-inventory.json`.
- Core integration backup: `/var/lib/pve-toolkit/integration-backups`.
- Performance: `/var/tmp/pve-toolkit-performance`.
- SR-IOV jobs, recovery and backups: `/var/lib/pve-toolkit-sriov/`.
- Time Sync result publication: `/run/pve-toolkit-timesync-results-v1`.
- Virtual NVMe configuration backup: `/var/lib/pve-toolkit-vnvme/config-backups`.
- Support bundle paths are not automatically read, created or removed by current observation exports.

Recovery evidence and ordinary UI records have different authority. Never bypass an unknown barrier by choosing a fresh directory. Local locks do not establish cluster-wide atomicity. A timeout or missing result does not prove that a mutation failed or rolled back. Do not replay an uncertain operation.

## Qualification policy

Offline tests are evidence for code behavior under fixtures, not real ACL, hardware, durability or installation evidence. Recorded host observations are dated and not fresh scans. Live operations are not authorized by this document. See ROADMAP.md for outstanding gates and component-specific documents for contracts.
