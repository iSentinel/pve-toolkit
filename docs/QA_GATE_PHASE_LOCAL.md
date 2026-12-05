# Local gate phase records and crash reconciliation (96B-I3)

Development-only fixed-child exercise. The existing local sequence now
requires create-only intent, write-returned and terminal-match records.
Each canonical record binds the exact ready/challenge reservation SHA-256
and preceding record SHA-256. The private descriptor-relative store uses
exclusive creation, file and directory fsync and bounded identity/byte
readback. A missing predecessor, alias, conflicting bytes or uncertain
write is adverse. No automatic retry, repair, deletion or replay.

The intent must be recorded before a fresh child/reservation/deadline
check and single gate write. Write-returned is recorded only after a
one-byte write returns; terminal-match is recorded after exact completion
byte, successful exit and EOF. Direct-child reap remains a separate
in-memory observation. Errors stop the sequence and invoke its existing
cleanup. A terminal phase record is a local claim, not authenticated
completion or evidence of resource release.

| Readback | Conservative diagnostic |
| --- | --- |
| No valid reservation, conflict, gap or read error | unknown-held |
| Exact reservation only | reservation-only-held |
| Exact reservation and intent | intent-only-held |
| Exact prefix through write-returned | write-returned-held |
| Exact complete phase chain | terminal-claim-held |

Reconciliation is read-only, checks the exact chain twice, and grants no
execution, replay, completion, durability, cleanup or publication authority.
Missing intent is not proof that a signal was never sent: an external actor
can remove files or roll back the store. A crash between write and phase
record leaves delivery uncertain; never send again. A successful readback
cannot establish that an earlier failed fsync persisted across power loss.
Phase calls and claims are not independently authenticated; caller-provided
claims can be fabricated. Readback, sample and pipe write are not atomic.

Local tests use real ephemeral test signatures, private temporary stores,
a fixed local child, injected write/ack/fsync faults and a subprocess that
exits with os._exit after recording intent. They are not power-loss tests,
native cgroup tests or proof of qualified durable storage. The pre-existing
fixed-child test now also requires exact terminal phase readback.

Next review: durable cleanup evidence and process-lifetime reconciliation.
Terminal acknowledgement does not prove direct-child reap or descendant
containment. Preserve uncertain cleanup, bind independent post-exit
observations and never infer release from a terminal phase record. A native
hard watchdog, independently authenticated dependencies, rollback-resistant
store, approved isolated writable cgroup lab and rights review remain open.
No runtime trees, DEBs, remote systems, installation or publication changed.
