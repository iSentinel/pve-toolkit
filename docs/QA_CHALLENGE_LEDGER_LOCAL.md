# Local challenge ledger exercise — native admission HOLD

`tools/qa_challenge_ledger.py` reviews a canonical, separately pinned supplied
issuance record, bound to the challenge, plan digest, policy digest and boot
identifier. The caller supplies the observation time, in monotonic nanoseconds;
validity is half-open, with a provisional maximum window of 300 seconds. The
receipt binds the issuance and exact manifest digest. The challenge alone names
the reservation so a changed manifest, plan or issuance cannot create another
record for that challenge in the same store.

A private directory descriptor (current effective owner, mode 0700) is required.
The leaf is created with O_EXCL and O_NOFOLLOW, written, file-synced and
parent-directory-synced, then compared with a bounded descriptor-relative
readback. Existing, incomplete, conflicting or uncertain reservations are never
removed, replaced or retried by the module. An in-flight concurrent reader can
observe an incomplete reservation and must remain held. Matching readback after
an fsync error does not prove durability. A local composition calls the actual
signed provenance review before reserving and derives the receipt pins from the
canonical signed bytes, not a supplied success status. Invalid signatures do
not reserve the challenge. Every outcome has execution/replay/release flags false.

This is a development-only disposable directory exercise, not a native ledger,
trusted issuance service, monotonic clock authority or production admission
mechanism. Separate directories or deletion/rollback by an external actor can
bypass local uniqueness; caller-provided timestamps, boot and pins are not
independent measurements. The caller must provide stable arguments and an
already selected directory. No crash/power-loss durability, cross-host locking,
retention or hard deadline is proven; no permission to perform native actions
is returned. The 300-second bound is a design choice, not a measured native cap.

## Next: actual runtime dependency closure (initial observation)

The signed inventory compares supplied bytes; the local interpreter identity
hashes only `/proc/self/exe`. The synthetic runner imports Python modules and
launches a child Python interpreter. Static import lists cannot establish the
actual runtime closure; `.pyc`, extension modules, mapped shared objects, late
imports, interpreter startup and child identity require separate corroboration.
A read-only local import observation was performed using `runpy.run_path` with
an alternate non-main name, without calling the runner or releasing fixtures.
Both isolated Python startup with site initialization and with `-S` were sampled
using bounded `/proc/self/maps` reads and counts of file-backed module entries.
These are diagnostic counts, not file provenance or closure; the next stage
requires exact identities, bounded acquisition, detection of drift/unknown
objects, and independent verification of the actual child as well as the runner.
Native execution, cleanup, installation and publication remain HOLD.
