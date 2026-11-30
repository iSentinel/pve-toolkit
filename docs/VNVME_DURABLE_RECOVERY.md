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
