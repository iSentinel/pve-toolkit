# Native provenance composition — supplied claims, HOLD

`tools/qa_native_provenance.py` combines the existing held native plan and
preflight review with a canonical signed inventory. External arguments pin the
plan, manifest, policy digest, challenge, interpreter digest, lab/campaign,
candidate, scope, runner, fixture, preflight, boot/namespace/scope/owner and
both distinct Ed25519 public keys. The inventory must contain exactly one
runner and interpreter matching their separate pins. All supplied files,
including dependencies, must match their claimed sizes and digests, with no
missing/extra paths, duplicates, prefix collisions or noncanonical ordering.
The provisional limits are 128 files and 128 MiB total supplied bytes; the
canonical record retains the existing 64 KiB bound. No file paths are opened.
Role- and schema-separated signatures cover the exact manifest digest.
The existing optional cryptography verifier fails closed if unavailable.

This is development-only evidence comparison. Distinct key pins do not prove
independent people, independent acquisition or trusted key provisioning. A
policy digest is an opaque pin, not a validated policy. A matching inventory
cannot prove completeness of Python imports, dynamic libraries, the actual
executed image, an authentic kernel, or delegated cgroup scope. Challenge
freshness, consumption and reuse are NOT verified; repeated signed input may
produce the same held diagnostic. No native execution, cleanup or release
permission is returned. Tests use ephemeral keys and supplied synthetic bytes.

## Next: challenge lifecycle and actual dependency closure (initial review)

The existing fixed synthetic report publication uses an exclusive local file
and readback but has no challenge ledger. The invocation publication contract
reviews supplied claims and cannot consume a challenge. Neither should be
reused as a native challenge authority without a separately qualified store,
atomic consume-before-release, scope and candidate binding, monotonic/wall-clock
policy, durable readback, and fail-closed handling of uncertain results.
Native dependency acquisition must independently identify the actual executable,
source/import and dynamic dependency bytes and their loaded identities; a
caller-supplied manifest alone is insufficient. No real challenge is issued or
consumed and no lab is selected or modified. Native admission remains HOLD.
