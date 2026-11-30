# SR-IOV restore review — next independent workstream

Static review only, no hardware commands. The recovery barrier and package
lifecycle HOLD are not relaxed by this review.

- `runtime_recovery.pending()` treats a retained `VERIFIED` phase as no
  pending recovery. Review exact schema, journal read limits, identity binding
  and whether a verified marker can become stale before another restore.
- `persisted_restore.execute_restore()` checks the native fence and PF
  interface/VF count after applying, then calls `recovery.finish(..., True)`.
  It does not explicitly compare independently observed VF MAC identities at
  that boundary.
- `runtime.apply_runtime()` returns an unchanged result on equal VF counts
  unless forced MAC recovery was requested. `_assign_macs()` invokes iproute2
  but does not itself independently read back each VF MAC. Equal counts alone
  therefore do not demonstrate the full desired MAC state.

Next: trace API, boot and root-local admission; add deterministic read-only
postcondition observations and negative tests for same-count MAC drift,
missing VF observations, identity changes and interrupted completion. Do not
clear a retained barrier based solely on command success. Hardware readback,
external writer exclusion and reboot recovery must be qualified separately.

## Stage 96B-D1 — offline postconditions and receipt admission

- Observe complete indexed `virtfn` links, reciprocal `physfn` identity and
  per-index MAC values from a fresh `ip -j -d link show dev` response. Compare
  topology before and after reading the link; malformed or incomplete evidence
  is not success. Same-count drift fails automatic restore without MAC writes.
- Reviewed restore captures MAC drift in the confirmation plan, treats it as
  a mutation for ownership checks and rechecks the readback and authority
  before journal completion. A reviewed no-op cannot turn into a write.
- Validate retained record identity even in VERIFIED phase. Refuse to finish
  a receipt that no longer matches the current record. Changed desired state
  with a retained receipt now requires explicit manual review. This is a
  conservative compatibility restriction, not a qualified release protocol.
- All verification is offline with temporary sysfs fixtures and mocked
  iproute2. This is not an atomic hardware snapshot, a cross-writer CAS,
  bounded-output capture, a qualified crash-safe journal or evidence of
  hardware MAC behavior. External writers and fsync uncertainty remain open.

Next D2: `restore_status.runtime_drift()` still reports count-only agreement;
inspect the API/UI observation path and avoid presenting that as MAC assurance.
Review the retained receipt lifecycle, reboot and external-writer exclusion.
