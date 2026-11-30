# Virtual NVMe durable recovery — admission boundary and next contract

## Implemented boundary (96B-B3)

A missing retained marker does not authorize a mutation. All six ordinary REST
mutation methods, shared worker submission and callback dispatch, and CLI
attach/detach/set-params/remap/repair-apply refuse before operation execution.
The CLI also refuses mutation dry-runs because internal paths can create backup
state. The UI disables write controls and retains read-only repair preview.
Capability metadata no longer advertises allocation, deletion or activation.
The existing transfer, migration and recovery-clear holds are unchanged.
This is an admission control, not a persistent journal implementation. Internal
engine functions and native activation hooks remain independently unqualified.

## Required protocol before enabling writes

1. Verify actual pmxcfs mount, quorum, VM placement, original principal and
   exact native worker identity. Do not treat a local directory as cluster state.
2. Acquire a qualified per-VM cross-node exclusion primitive and recheck native
   VM configuration digest, backing identity, ACL and retained state.
3. Publish bounded, versioned intent before any allocation, activation or VM
   configuration change. Bind operation ID, UPID, VM/node, action, config digest
   and backing identity. Prove persistence, atomic admission and visibility
   across nodes, including crash and quorum-loss cases.
4. Run only the admitted mutation with a qualified containment boundary. Treat
   cancellation, loss of quorum, malformed result, timeout, process escape and
   ambiguous writes as unknown. Never replay or automatically compensate.
5. Independently verify the expected native state, backing and task outcome.
   Completion publication must be durable. Release is a separate, explicit
   qualified transition; no automatic removal merely because a task ended.

## Acceptance still required

- Simultaneous admission on two nodes, VM moves, lock loss, node crash before
  and after each publication, truncated/corrupt records, stale worker identity,
  task exit before mutation completion and storage identity changes.
- Delegated disposable cgroup v2: child creates nested session, closes pipes,
  forks descendants; verify cancellation and deadline by cgroup.events and
  prove no remaining processes. Never operate on a production cgroup.
- Validate native VM start/activation hooks and any direct internal helpers;
  public admission is not proof of whole-system exclusion.

Current disposable container reports a read-only cgroup v2 mount; delegation,
containment and release are not qualified. All installation and publication
remain HOLD. No host or VM mutation was performed.

## Offline intent contract and activation guard (96B-C1/C2)

`tools/vnvme_recovery_contract.py` is development-only, not a packaged writer.
It validates a bounded canonical JSON intent with exact keys, action-to-worker
identity, VMID, node, full user/token, PID/start fields, operation ID and three
SHA-256 bindings (configuration, backing and requested operation). Duplicate
keys, noncanonical encoding, invalid task identity and cross-intent outcome
records refuse. A held outcome is a caller-provided claim bound by digest, not
a verified observation; no state allows mutation, replay, rollback or release.
The hash is not a signature, and no transition persistence is implemented.

The Perl activation primitive now refuses every nonempty backing activation
before calling the native storage backend. Empty volume lists remain no-ops.
This closes the direct activation, boot and native pre-start mutation paths in
the private candidate; bulk activation returns error when any VM fails. The
change may block managed VM startup if installed, which is not authorized.
Internal engine paths remain unqualified. No live state was modified.

Next: design and test the read-only cluster authority observation contract,
then qualify real atomic publication and lock/epoch ownership only in an
isolated multi-node lab. Keep all public writes and lifecycle HOLD.

## Stage 96B-C3/C4 — offline observation and publication model

`tools/vnvme_cluster_authority.py` compares two exact-schema synthetic
observations bound to an intent, consecutive observation sequence, claimed
cluster epoch, local and VM placement, worker, principal, ACL, configuration,
backing and request digests, mount/quorum and journal state. It reports claim
consistency only; sequence and epoch fields are not native fencing tokens, and
neither freshness nor authenticity is verified. No native collection occurs.

`tools/vnvme_publication_model.py` simulates create-only publication in a
single process. Existing bytes cannot be replaced, including corrupt records.
Concurrent attempts for one VM produce one modeled create and a held conflict.
Exact, absent, corrupt and conflicting readback all remain held. A fresh model
loses its memory and proves nothing about durability. Neither model is packaged
or usable as a runtime authority. No native writes or release path were added.

## Stage 96B-C5 — isolated lab qualification design (not executed)

Use a separate PVE 9.3 cluster with at least three voting nodes (or a separately
validated quorum device), disposable VM and backing storage, dedicated network,
and owner-approved test-only marker namespace. Do not run fault cases against
production or reuse real workload IDs, storage, locks or recovery markers.
Capture exact package versions and independent node observations before each
case. Treat any missing or inconsistent observation as HOLD.

| Case | Required evidence before PASS |
| --- | --- |
| Two contenders, same VM | One retained intent, independently read on both nodes; losing writer cannot replace bytes. |
| Lock expires, worker delayed | No stale worker can publish or mutate; demonstrate a qualified fencing mechanism. |
| Quorum loss before/during publication | Refusal or retained unknown state; no automatic retry and no mutation. |
| Crash immediately before/after publication | Independent restart and readback; ambiguous absence stays held. |
| ACL/token revoked, VM moved or backing changed | Re-observe under exclusion; refuse stale authority. |
| Corrupt or foreign record | Preserve bytes and block all competing writes. |
| Nested session, closed pipes, cancellation | Disposable delegated cgroup only: verify populated=0 before terminal result; no surviving descendant. |

The native mount/quorum checks passed on the previously observed single-node
PVE host; this does not establish cross-node exclusion. The local development
container reported read-only cgroup v2. Native writer, epoch/fencing mechanism,
crash durability, independent release protocol and actual lab execution remain
unqualified. Preserve all current runtime and lifecycle holds.
