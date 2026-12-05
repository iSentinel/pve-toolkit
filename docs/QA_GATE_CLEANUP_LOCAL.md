# Local gate cleanup claims and bounded terminal EOF

The development-only gate sequence records cleanup once, after attempting
its fixed direct-child reap, and only when this invocation received an
exact successful reservation readback. The private create-only cleanup
slot uses the existing descriptor-relative reservation writer (file and
directory fsync, exact regular-file readback). The payload binds the
reservation digest, exact phase-prefix length and last phase digest, and
one strictly boolean direct-child reap claim. Both outcomes remain held.

Reconciliation validates the complete ordered prefix and the cleanup
record twice. Missing cleanup is not evidence of cleanup or non-delivery.
Conflicting bytes, aliases, unexpected type, or a later phase inconsistent
with cleanup are unknown/held. A recorded cleanup prevents further normal
phase appends. Existing cleanup cannot be replaced or retried after a lost
response. A replayed reservation never receives a new cleanup record.
Cleanup record write uncertainty is separately exposed in the in-memory
result; it does not erase the original delivery/acknowledgement state.

The next local lifetime slice found a blocking EOF read after direct-child
exit. The ready and composed gate paths now share a selector-based,
nonblocking terminal EOF read with the remaining monotonic budget. Extra
bytes and an open writer are adverse; tests use real pipe descriptors but
no native descendant fixture. This does not establish a hard external
watchdog or containment. The direct-child reap has its own two-second
wait and storage calls remain cooperative/unbounded at the OS level.

Limitations: exact records are local unauthenticated claims; neither
successful readback nor abrupt subprocess exit qualifies power-loss
persistence, rollback protection, actual descendant absence, scope
release or independent post-exit evidence. Phase and cleanup operations
are not an atomic transaction against external concurrent store changes.
The fixed local child is non-forking. All execution, replay, cleanup,
publication and resource-release authority remains false.

Next independent stage: native post-exit scope observation and lifetime
qualification in a separately approved disposable PVE 9.3 / Debian 13
lab. Require exact scope/boot identity, independently corroborated empty
cgroup, controller event observations, bounded external watchdog and
qualified cleanup of detached descendants and inherited pipes. Do not
use this read-only local container or other projects' VMs to simulate
native acceptance. Installation and publication HOLD.
