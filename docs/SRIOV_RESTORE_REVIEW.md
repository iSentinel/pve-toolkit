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

## Stage 96B-D2 — status and reviewed UI contract

- Restore status uses freshly loaded persisted configs rather than trusting
  cached adapter counts. For each config, read indexed topology and MACs,
  compare the current desired config and retained receipt again, and classify
  count drift, MAC drift, retained recovery or unknown evidence. A missing or
  invalid observation cannot report agreement. Scope changes between scans
  and external writers remain unqualified; this is not an atomic snapshot.
- Status is advisory, no automatic runtime safe fix is advertised. The UI
  independently validates indexed MAC values and consistent `mac_drift` and
  `changed` flags. MAC-only reviewed plans are accepted, with running/locked
  owners still blocked; confirmation warns that MACs can be reapplied at equal
  counts. Generated Core JS contains the exact changed source fragment.
- Offline tests only. No adapter, service, VM or production changes. Existing
  command capture and failure logging are unchanged; total status latency and
  hardware-specific iproute2 schema remain to be qualified.

## Stage 96B-D3 — initial static review

The boot oneshot invokes `pve-toolkit-sriovctl restore` before pve-guests.
`_restore_cli()` holds the cooperating writer lock, checks root-local admission
and creates an intent. `apply_runtime()` checks a retained receipt against
desired config but not against the local node, unlike reviewed `pending()`;
verify and correct this boundary next. Audit direct calls to `restore_all` and
`apply_preflight_repairs` for equivalent admission and recovery handling. No
claim of external-writer exclusion, crash safety or live boot qualification.

## Stage 96B-D3 — root-local admission and partial outcomes

- Retained receipts, including VERIFIED, must match the local node and desired state before runtime observation. The root-local intent entrypoint repeats admission under the default lock; bulk restore requires a matching active callback scope and running-VM protection. The bounded intent observation checks exact content, private regular-file metadata and identity before cooperating writes and completion. A replaced marker is not deliberately removed.
- Preflight repair defaults to no runtime restore, refuses implicit VF restore and requires a cooperating execution scope plus a reviewed guard. The current API already supplies both. This is an internal call contract, not protection against arbitrary privileged Python or external writers.
- Stop bulk restore after the first failed PF, mark later PFs not attempted, report unknown change after attempted apply failure, and retain the root-local intent. No automatic rollback or release on failure.
- Marker comparison is not an atomic compare-and-unlink against noncooperating processes; crash/power-loss durability and hardware postconditions are unqualified. Offline tests only.

## Stage 96B-D4 — initial boot review

The SR-IOV oneshot is ordered before `pve-guests.service` and wanted by multi-user.target. Ordering alone does not require the guest service to fail if restore fails. Investigate a scoped policy for guests actually using affected PF/VFs, without introducing an unqualified global guest-start dependency. Verify native startup paths, manual starts, service restart, retained intent after reboot, and no unrelated guest disruption on an isolated lab. No live action or boot dependency change performed.

## Stage 96B-D4A — boot failure observation and impact model

- Require complete unique systemd properties and successful active/exited oneshot; inactive/activating are unconfirmed, failures and unavailable responses cannot show completion. Five-second command deadline; this is not a bound on captured bytes. Service completion is not hardware verification.
- Development-only `tools/sriov_boot_impact.py` compares normalized current and retained VF identities against externally resolved guest PCI scope. Incomplete affected PF scope or unresolved guest mapping remains unknown. The model grants neither start nor release authority, and does not establish freshness or native mapping resolution. No boot unit, guest config or hook changed.
- Installed PVE 9.3.1 inspected read-only: pve-guests runs native startall, which invokes QEMU/LXC start and logs individual worker failures. QEMU vm_start_nolock calls configured pre-start hook with stop_on_error after some config updates and before QEMU launch. GuestHelpers resolves a snippets volid, activates its storage and executes the script; its legacy unknown-phase exception is a bypass to avoid. One configured hookscript field, so do not overwrite or adopt existing hooks.
- D4B remains open: explicit hook ownership and installation admission, native resolution of actual/ pending/mapped PCI config, migration/HA/manual start and race coverage, per-PF boot recovery durability, no unrelated VM disruption. No claims of actual startup enforcement or hardware qualification.
