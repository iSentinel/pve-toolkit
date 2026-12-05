# Local composed gate sequence (96B-I3)

Development-only private sequence for an already-ready fixed, non-forking
child in a disposable local test. There is no CLI, package or native dispatch
integration. All authority flags remain false. The caller prepares exact signed
ready and provenance claims; tests use ephemeral keys generated in one process,
not independent trust. The real child test uses the fixed `qa_child_ready.CHILD`
source and a self-observed mapped-file inventory.

The sequence takes a second live sample, consumes the exact challenge record
once through the signed ready contract, takes a fresh sample, rereads the exact
reservation, and checks issuance and cooperative deadline before one gate write.
Only a newly created, read-back reservation can reach the gate. Existing,
conflicting or unknown reservations cannot. The sequence never repeats a write.
A successful write is not terminal acknowledgement; require the exact completion
byte, zero exit, EOF and remaining budget. Always attempt direct-child reap.
No raw identities, paths or exception strings are returned.

| Fault | Local result |
| --- | --- |
| Invalid signature / expired issuance | No gate |
| Child drift / changed receipt / expiry after reservation | Reserved, no gate |
| Reservation sync failure | Unknown reservation, no gate |
| Short write / write exception | Delivery uncertain, no replay |
| Missing or late acknowledgement | Acknowledgement uncertain, no replay |
| Cleanup failure | Cleanup uncertain; preserve prior phase observations |
| Exact completed fixed-child protocol | Local match, held |

The reservation is durable only to the extent of the existing local file sync
and readback contract. There is no durable delivery-intent/acknowledgement
journal; if the parent dies after reservation, the record alone cannot distinguish
no write from a delivered write. Next: separately review create-only phase
records, crash reconciliation and preservation of uncertainty. Never infer
completion or replay from an absent record. The store is rollbackable; this is
not a qualified durable authority. Readback and process sampling are not atomic
with a pipe write. Cooperative deadlines and direct-child reaping cannot
substitute for a hard outer watchdog and native cgroup containment. Loaded
bytes, full dependency closure and external trust remain unverified.

No native workloads, package rebuild, installation, removal or publication.

Subsequent local slice: the phase journal described as missing above is now
mandatory in the development-only sequence. See `docs/QA_GATE_PHASE_LOCAL.md`
for the new claims and limits; the earlier result remains historical.
