# Child ready / provenance composition (local, held)

Development-only `tools/qa_ready_provenance.py` compares two supplied
child-ready samples using a canonical observation digest covering boot,
process incarnation, local root and namespace identities, executable and
mapped-file metadata, paths and digests. A separately pinned ready record
binds the original signed provenance manifest, exact plan pins, issuance
hash and challenge, plus a one-to-one locator mapping. Two domain-separated
Ed25519 signatures are verified under the same externally supplied role-key
pins as provenance. Each observed mapped file must match a signed file row
by role, bytes and hash; the executable must map to the interpreter row.
The mapping covers observed maps, not every supplied manifest dependency.
Runner source and modules not mapped in memory are not proved by this check.
The local scope digest is not interchangeable with native preflight scope.

A matching record can exercise a local consume-once reservation. The same
challenge filename as the earlier ledger prevents parallel namespaces;
the new receipt binds the ready record digest and exact prior issuance
payload. Old-format records and changed ready records conflict, never
replace. An uncertain sync result stays held. No automatic retry or deletion.
The store can still be replaced or rolled back; no authenticated clock,
independent trust provisioning, full dependency closure, native attestation
or power-loss durability is qualified. Public results contain no raw paths,
process identities or keys. All authority flags remain false.

Tests use synthetic signed claims and ephemeral keys. A separate actual
local fixed child test reads two observations and reaps it without sending
the gate. The actual child observation is not independently signed or
consumed as a live authorization. No native fixture dispatch.

## Next: composed local gate sequencing / reconciliation

Initial source review: `qa_child_ready._gate` currently compares two live
samples and sends G immediately; `qa_ready_provenance` is separate. A later
local fixed-fixture exercise must explicitly stage ready, pin and validate
claims, compare a fresh live sample, reserve challenge once, check deadline
and incarnation again, and distinguish a consumed challenge from a delivered
gate byte and a terminal acknowledgement. Failure or ambiguity after reserve
must never cause reuse or automatic gate replay. The existing direct-child
cleanup and cooperative deadline do not qualify external hard watchdog or
native descendant containment. Do not use the model as a production executor.
