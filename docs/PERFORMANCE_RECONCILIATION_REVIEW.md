# Performance retained worker review — initial F1

Read-only source review at E3. `run_job_worker()` calls `claim_worker()`,
executes outside the state lock and then calls `write_state()` under a
new lock without comparing the current reservation to the claimed
worker. A changed or replaced state could therefore be overwritten by
an old worker. `_read_state_bytes()` checks type/ownership at open and
bounds length, but does not corroborate descriptor metadata and named
identity after reading. The cancellation marker is checked by pathname
and has separate durability handling. Review claim/terminal identity,
namespace replacement, cancellation races and retained observations
before further runtime changes. No measurement, process signal, live
qualification, retention release or production modification performed.

## F1 / F2A — cooperating-writer offline changes

Background jobs publish initial reservations using create-only hard links.
The worker records the exact returned snapshot of the synced publication,
checks its own PID/incarnation before terminal publication, and compares the
original claim before replacement within the locked directory. The returned
snapshot contains directory/file device and inode, metadata and bounded bytes.
A spawn failure is similarly bound to the initial reservation. Reads verify
open and named file identities. Cancellation checks marker identity after sync
and rechecks the reservation; polling rechecks the observation snapshot.

Tests inject changed contents, same-byte replacement, namespace substitution,
create-only conflicts, spawn failure, worker identity change, and cancellation
and polling races. They use local fixtures and mocked execution. This does not
prove exclusion of arbitrary external writers, atomic compare-and-swap, power
loss durability or runtime containment. No new measurement is admitted.

## F2B — initial source review (open)

`_capture_command()` checks a cancellation pathname while a command executes,
so a replaced namespace or removed marker is not continuously bound to the
original claim. The check also follows the leader-exited test; late cancellation
must not be represented as confirmed cancellation of completed work.
`claim_listener_reservation()` and `associate_listener_child()` still use the
unconditional write default under a cooperative lock, and
`observe_tcp_listener()` checks child identity and socket ownership but does not
corroborate a retained record snapshot after observation. Keep listener and
network benchmark admission held; investigate separately without live spawn.


## F2B — retained execution and listener identity

Listener reservation is create-only, and claim and association publish
against their observed byte and metadata identities. The owned scope carries
the synced claim across child creation; failed association still cleans up
only the locally created child. Readiness is withheld if the retained record
changes or cannot be re-read. The background worker pins its claim directory
and compares the claim around cancellation observations; loss of this
identity is an uncertain execution outcome. The pipe-drain branch distinguishes
an observed exited leader from an observed running leader on cancellation.

Six new tests cover reservation and claim replacement, readback replacement,
create-only collision, namespace loss and classification of uncertainty. The
old sync-order assertion was adjusted to check link rather than rename. Full
grouped offline regression and private package checks passed. The cgroup mount
remains read-only. No actual benchmark, live deployment or release is admitted.

## F2C — initial review (open)

`supervise_owned_listener()` reads the reserved state before claim;
`_wait_listener_lease()` subsequently observes that original lease and the
leader, not the exact synced associated record. A replacement after association
can therefore leave the private fixture supervisor running until its old lease
expires. Capture the association's publication snapshot and verify it during
lease polling; ensure the locally owned child is cleaned on observation loss.
`observe_listener_reconciliation()` should also corroborate its retained record
at the end of process/port observations. The direct association API's optional
expected claim does not itself establish historical provenance. Test marker
disappearance and the late-cancellation branches directly. External writer
exclusion, CAS, crash durability and descendant containment remain open.

## F2C — exact association and cancellation observation (offline)

The association helper returns the snapshot of its synced publication. The
private supervisor pins the directory and corroborates the record and worker
before and after every leader observation. A changed or missing association
ends supervision; only the locally owned child group is cleaned. Reconciliation
rechecks its snapshot after process and port observations and raises on loss.
Cancellation is classified before drained-stream completion; an observed
exited leader plus cancellation is uncertain. A claimed worker latches the
first observed marker identity and rechecks it before terminal publication.
A disappeared/replaced observed marker or late marker before publishing a
complete result withholds definite completion. The marker is never removed.
Seven new tests include actual non-networking local children, same-byte record
replacement, deletion, marker disappearance, consistent cancellation, and
late cancellation with drained/undrained streams. Full grouped regression and
private package checks passed. Public listener/measurement admission is unchanged.

A marker created and removed before any observation cannot be detected; a
queued cancellation is still a separate claim-time observation. No atomic
CAS, crash/power-loss persistence, arbitrary writer exclusion or descendant
containment is proven. No live workloads were touched.
