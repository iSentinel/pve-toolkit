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
