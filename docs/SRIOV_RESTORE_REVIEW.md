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
