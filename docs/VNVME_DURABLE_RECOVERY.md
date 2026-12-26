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

## Stage 96B-C5A/C5B — read-only preflight and evidence intake

`python3 tools/vnvme_lab_preflight.py` uses fixed, bounded native GET calls
and the native Perl mount/quorum probe. It reports a redacted node census,
PVE 9.3 version compatibility and cgroup mount mode. Exit 2 is intentional,
even with all prerequisites observed: a census is not voting topology, a
writable mount is not delegation, and no observation authorizes fault tests.
A three-node census is a conservative prerequisite, not a general quorum
policy. The separate quorum-device alternative is not implemented here.

A fresh read-only Gateway observation on the existing PVE 9.3.1 host confirmed
one online node, no cluster record, native mounted/quorate flags both true and
cgroup2 mounted read-write. The local development preflight returned exit 2:
no native PVE commands and read-only cgroup. The host was not used as a fault
lab, and no cgroup was created or delegated there.

`tools/vnvme_lab_evidence.py` verifies a fixed matrix of seven cases and 21
logical evidence roles against a caller-supplied exact candidate digest. It
checks SHA-256 of bounded, nonempty bytes and refuses incomplete/foreign
manifests, changed bytes and duplicate evidence envelopes. For independently
captured observations, supply distinct envelopes even if the underlying
retained record is identical. This is an offline byte-integrity check, not
signature validation, independent observation verification, semantic case
review or release authority. No native writer or runtime gate is added.

Next: qualify actual lab isolation and delegated scope on a separate approved
multi-node lab, and independently review signed case evidence and fencing
before enabling any writer. Neither helper is packaged. No fault cases run.

## Stage 96B-C5C — pinned evidence signatures (offline)

`tools/vnvme_lab_attestation.py` verifies Ed25519 signatures from two distinct
externally pinned raw public keys (operator and reviewer). Both sign a
role-separated canonical statement binding the exact candidate digest,
validated manifest digest and externally provided 32-byte challenge (hex).
The existing evidence byte verifier must also pass. Swapped roles, changed
bytes, altered manifests, wrong pins, reused signatures with a different
challenge, malformed signatures and missing cryptographic support refuse.
The verifier requires the development-only `cryptography` dependency
(tested with 46.0.4); no runtime dependency or private key is shipped.

This verifies only cryptographic matching to caller-provisioned pins. Key
provisioning, revocation, challenge freshness and single-use storage, review
independence and semantic truth of observations remain unqualified. No key
material for a real lab was supplied. Tests generate ephemeral synthetic keys.
No mutation, publication, recovery release or live qualification is granted.

## Durable record and release (DEV-03, 2026-12-26)

`PVE::VirtualNVMe::Recovery` implements steps 3 and 5 of the protocol above.
Writes stay switched off: `assert_mutation_admitted` in `Activation.pm` still
refuses every change, also `begin_operation`, `finish_operation` and
`release`. Usage: operations/nvme-diagnostics-recovery.md in the Core package.

- The record is created with `O_EXCL` in pmxcfs and read back before the
  change. It names the operation, the task and the digest of the VM
  configuration.
- The worker passes the operation ID to its child processes in
  `PVE_TOOLKIT_VNVME_OPERATION`. The guards in Perl and Python let only this
  operation continue. The same variable finds child processes that left the
  process group. PVE tasks hide their environment, so they are looked up in
  the task list of PVE. If a process cannot be inspected, the record stays;
  only ended processes and kernel threads are skipped.
- One check reads one record. If the record changes meanwhile, the outcome is
  `blocked`.
- The state of the VM decides about the release, not the end of the task.
- There is no expiry time. A slow worker keeps its record.

Migration compares a protocol number (`pve-toolkit-vnvme --protocol`), not the
package version. The number is raised only when nodes with the old and the new
number cannot work together.

### Check with real PVE packages

Executed on 2026-12-26 in a development container, not on a lab node: three
nodes in Linux namespaces with corosync 3.2.0-pve1, pve-cluster 9.1.18,
qemu-server 9.2.26 and pve-manager 9.3.1 from the signed Proxmox repository.
Only in this copy writes were switched on. One stopped VM with a raw disk on
directory storage was used.

| Case | Result |
| --- | --- |
| Create with attach, change of a parameter | PASS, record removed |
| Three nodes create the same 60 records at once | PASS, each record has one winner |
| Worker killed, its child process still runs | PASS, `blocked`; `consistent` after the child ended |
| Worker and its processes killed before the write | PASS, `unchanged`, released |
| Task stopped with SIGTERM | PASS, record kept, then `unchanged` |
| Another PVE task of the VM is active | PASS, `blocked` |
| Quorum lost during the change | PASS, no change, release refused until quorum is back |
| All processes of the node killed after the write | PASS, record visible on another node; `consistent` after restart |
| Release with a wrong digest, from another node, start of the marked VM | PASS, refused |

### Still open before writes can be switched on

- Real power loss. pmxcfs uses SQLite with `synchronous=NORMAL`, so a node
  without other cluster members can lose its last writes.
- The same cases on lab nodes, with block storage (LVM, SAN) and with a
  running `pvedaemon`; revoked permissions and a changed volume.
- Inspection of all processes of a lab node by `pvedaemon`: a process that
  refuses it keeps the record.
- Move and migration: the result must also be checked for ordinary disks and
  on the target node. Commands are limited to 60 seconds, which is too short
  for copying large disks.
- Buttons for the check and the release in the web page.
- Backup of Virtual NVMe disks.
