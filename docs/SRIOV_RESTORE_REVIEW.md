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

## Stage 96B-D4B — advisory current/pending scope and hook identity

- Review externally resolved current and effective pending PCI claims as a
  union. Pending removal cannot hide current exposure; pending additions are
  included. Missing pending evidence is unknown rather than empty. Reject
  contradictory VF ownership across PFs, including retained identities.
- Review current and effective pending hook snippet identities separately,
  against a pinned candidate volid and SHA-256. Distinguish absent, unknown,
  foreign, unverified and candidate-match claims. None establishes ownership
  or permits installation, replacement, removal or guest startup.
- `tools/sriov_guest_start_review.py` is a development-only model, not a
  native parser, hookscript, runtime gate or configuration writer. Native
  mapping resolution, fresh config reads, pending application and migration
  override semantics still require actual PVE qualification. Gateway rejected
  two read-only source-inspection requests due to its concurrent job limit;
  no fresh host observation was obtained during this stage.

## Stage 96B-D4C — native qualification matrix (not executed)

Use only an explicitly authorized isolated PVE 9.3 lab. Record candidate
hash, exact native package versions, node, VMID, effective config and mapping
identities, original hook identity/bytes, task UPID and exit status, PF/VF
readback and retained recovery state. Do not install a hook on a guest with a
foreign or unknown hook; review ownership separately before any changes.

| Case | Required observation before any admission decision |
| --- | --- |
| Manual start | Native pre-start outcome and actual QEMU process state |
| Node startall | Affected VM failure does not block unrelated VM startup |
| HA recovery | Effective destination node config and native HA task result |
| Offline/live migration | Destination mapping and migration-specific overrides; no unsupported bypass |
| Pending PCI addition/removal | Actual effective config versus reviewed union and fresh identities |
| Existing foreign hook | Exact config and snippet bytes unchanged; no automatic adoption |
| Missing/failed hook storage | Explicit failure; no assumption that a script was run |
| Restore failed/unknown | Retained intent and affected scope; no automatic release |
| Reboot / power interruption | Fresh PF/VF and MAC identity, journal durability and task outcome |

These are required tests, not completed cases. No global systemd dependency,
VM hook, or automatic start admission has been added. Capture the native
resolver and hook ordering contracts first, then design a separately reviewed
installation/removal plan and qualify it on disposable guests.

## Stage 96B-D4C — partial native resolver observation

Read-only source inspection on PVE 9.3.1 / qemu-server 9.2.24 /
libpve-guest-common-perl 6.0.15 confirmed that `parse_hostpci` returns
`ids` as alternative groups, validates mapping hardware and expands
multifunction PCI selectors via sysfs. `choose_hostpci_devices` is a
separate selection path that can reserve PCI devices or create NVIDIA
mediated devices. Do not invoke it for observation. Native pending changes
may be applied before the pre-start hook on a cold start; resumed/statefile
starts differ. Raw QEMU arguments can also add unobserved device scope.

A synthetic direct-BDF read-only probe on that host returned one matching
alternative and rejected simultaneous host and mapping properties. No
actual VM config, mapping, migration, HA action or reservation was tested.
`tools/sriov_native_pci_scope.py` projects all normalized alternative groups;
unknown slots, custom arguments, overrides and foreign-node claims cannot
prove complete destination scope. It is not a native collector or startup
gate. D4C live qualification remains open; no hook installation authorized.

## Stage 96B-D4D — guest start waits for boot restore

- Before: the restore oneshot had `Before=pve-guests.service` only and no
  start timeout. HA-managed guests are started by `pve-ha-lrm`, not by
  `pve-guests`, so they did not wait. A oneshot unit has no start timeout
  by default, so a stuck restore could hold back every guest forever.
- Now: `Before=pve-guests.service pve-ha-lrm.service` and
  `TimeoutStartSec=600`. A oneshot counts as started only after its
  command exits, so both native guest starters wait for the restore to
  end. On timeout systemd stops the restore; the root-local intent is
  cleared only on success, so it stays for review.
- `TimeoutStartSec` is not a hard bound. On timeout systemd sends SIGTERM,
  then SIGKILL after `TimeoutStopSec` (default 90 s). A process stuck in
  uninterruptible kernel I/O (for example a driver blocked on a
  `sriov_numvfs` write) ignores both. systemd then marks the unit failed
  after a further `TimeoutStopSec`, so the start jobs of the guest units
  can proceed after about 600 + 90 + 90 s, while the stuck process may stay.
  This stop behavior is source/manual based and NOT_RUN on PVE 9.3.
- Order only, by design (see D4): no `Requires=`, `BindsTo=` or other hard
  dependency, and no drop-in on PVE units. A disabled restore unit is not
  pulled in. Manual starts during boot and migrations do not wait.
- Offline checks: `tests/test_sriov_boot_order.py` (fails on the old unit)
  and `systemd-analyze verify` with stub `pve-guests` / `pve-ha-lrm` units
  shaped like PVE 9.3: no ordering cycle. Real boot order, HA start and
  timeout behavior on a PVE 9.3 lab node: NOT_RUN.
- Required before approval, on an authorized PVE 9.3 lab node: exact
  installed `pve-guests` and `pve-ha-lrm` units and the enabled boot
  transaction (`systemd-analyze critical-chain`, job order in the journal)
  for normal and HA guests; successful, failed and timed-out restore;
  retained intent; unrelated guests still start. Per-guest admission,
  manual start and migration gates stay a separate stage (D4C).

### D4D lab observation (owner-approved reboots, one virtual test node)

Nested PVE test node (KVM guest), pve-manager 9.3.1, proxmox-ve 9.3.0,
kernel 7.0.14-34-pve; cluster quorum held throughout. A temporary probe
unit copied the exact `[Unit]` and `[Service]` order and timeout lines of
the candidate unit (28aa109); only `ExecStart` was a stub that logged,
slept and exited by mode. One disposable diskless VM with `onboot=1` was
created and purged afterwards. No real SR-IOV hardware was touched.

| Mode | Probe end | `pve-ha-lrm` start | `pve-guests` start | Onboot VM up | Result |
| --- | --- | --- | --- | --- | --- |
| success (60 s, exit 0) | +60.0 s | +0.03 s after | +2.9 s after | yes | PASS |
| failure (60 s, exit 1) | failed at +61.1 s | +0.02 s after | +2.8 s after | yes | PASS |
| timeout (sleep 900) | SIGTERM at exactly +600 s | same second | +2.2 s after | yes | PASS |

- Stock `pve-guests.service` is already `After=pve-ha-lrm.service`, so
  the observed chain is restore, then `pve-ha-lrm`, then `pve-guests`.
- The stub ended on SIGTERM, so the uninterruptible-I/O path (final
  SIGKILL timeout) stays NOT_RUN. HA guest start: NOT_RUN (no HA
  resources on the lab; only the `pve-ha-lrm` start order was observed).
  Retained intent after a timed-out real restore: NOT_RUN (stub only).
- Cleanup: probe unit, script and mode file removed, `daemon-reload` and
  `reset-failed`; no failed units; installed packages untouched.

### D4D follow-up lab observation (same node, owner-approved)

Installed pve-toolkit-sriov Python files matched the candidate byte for
byte (MD5 of all 44 files); only the restore unit differed, so the
candidate unit was used as a temporary `/etc/systemd/system` override.

- HA guest start: PASS. Disposable diskless VM as HA resource
  (`--state started`, strict node-affinity rule to the test node), stub
  probe (60 s, exit 0). Probe ended; `pve-ha-lrm` started in the same
  millisecond; LRM took its lock 12.3 s later and started the HA guest
  12.3 s after the probe ended. `pve-guests` did not touch the HA guest.
- Retained intent after a real failed restore: PASS. A temporary
  persisted config for a non-existent PCI address (valid by `validate()`)
  made the real `pve-toolkit-sriovctl restore` fail after the intent was
  written: marker written 0.7 s after start, unit failed 12.9 s after
  start (`ok=false`, `changed=false`, `outcome_uncertain=false`). The
  marker `job-publication.pending` (23 bytes, mode 0600, root,
  `root-local:restore-all`) remained; a second manual restore was refused
  ("requires independent review"). `pve-ha-lrm` and `pve-guests` started
  after the unit failed, and the onboot VM started.
- Cleanup: HA resource, rule and VM removed; override unit and temporary
  config removed; state folders restored from a permission-preserving
  backup (sizes, modes and MD5 match, no marker); control reboot shows
  the packaged unit active and no failed units. Audit log entries from
  the test failure were kept.
- A real restore timeout was qualified separately (next section).

### D4D real restore timeout (same node, owner-approved)

Python modules and `pve-toolkit-sriovctl` matched the candidate by MD5.
Candidate unit as temporary override plus a lab-only drop-in
`TimeoutStartSec=120` (the 600 s value itself was shown with the stub);
`TimeoutStopUSec` stayed 90 s. Fault injection used supported settings
only: the same non-existent-PCI config and
`PVETK_SRIOV_RESTORE_ATTEMPTS=60`, `PVETK_SRIOV_RESTORE_RETRY_SECONDS=10`,
so the real restore kept waiting after writing its intent.

- Restore started; intent marker written 1.4 s later; retries every 10 s.
- At exactly 120 s: "start operation timed out. Terminating", main
  process killed by SIGTERM (no SIGKILL needed), `Result=timeout`.
- `pve-ha-lrm` started in the same 10 ms, `pve-guests` 2.2 s later, the
  disposable onboot VM 5.3 s later.
- Marker `job-publication.pending` remained (23 bytes, 0600 root,
  `root-local:restore-all`); a manual `pve-toolkit-sriovctl restore` was
  refused ("requires independent review", exit 1) and the marker stayed.
- Result: PASS. Cleanup: VM, drop-in, override and temporary config
  removed; `/etc/pve-toolkit`, `/etc/default/pve-toolkit-sriov` and the
  state folder restored from backup (MD5, owners and modes match, no
  marker); control reboot: packaged unit active, no drop-ins, no failed
  units, HA idle.
- Still NOT_RUN by design: the final SIGKILL path for uninterruptible
  hardware I/O (not induced; see the stop-limit note above).

## Changed rules after the run on an emulated adapter, 2026-12-26

The run on a disposable node with two emulated Intel 82576 adapters (QEMU
`igb`) showed that several rules of stages D1 and D3 locked out a node that
was in a known state. They now depend on what was really written:

- Boot restore stops the batch only after an uncertain outcome. A PF that
  failed before its first write is reported and the next PF is restored.
- The root-local intent is removed when the outcome is certain, also when it
  is a failure. It stays after an interruption, an error after the first
  write, and an unclear result. `apply` drops it when it failed before any
  cooperating write.
- A VERIFIED restore record of the same node no longer limits a later change
  of the desired configuration. Records of another node and unfinished
  records are refused as before.
- `pve-toolkit-sriovd` starts while the boot restore runs. It no longer
  remembers the intent it sees then; every change checks the intent again.
- `pve-toolkit-sriovctl recovery --release --confirm` is the reviewed way to
  remove an intent of a root-local change. It refuses while jobs, backup
  restores or recovery notes are unresolved. Notes of web interface jobs have
  no release command yet.
- `pve-toolkit-sriovctl forget PCI --confirm` removes the saved settings of an
  adapter that the node no longer has.
- The native VM lock files are created by PVE with mode 0644 and are accepted.
  Files that others may write are refused.

## Run on emulated adapters, 2026-12-26

A disposable PVE 9.3.1 virtual machine had two emulated Intel 82576 adapters
(QEMU `igb`) with up to 7 VFs each and an emulated IOMMU. The Linux and PVE
parts are real. Two parts were replaced on this node only: the PCI name list
called the adapter "Mellanox", so that the package accepts it, and a script
stood in for `mstconfig`. All firmware results are therefore SIMULATED. The
first run was at e6cda01, the repeats at 2b06db7, bacfdd2, 69b9afc and 5b0f32d.

PASS at the last repeat:

- VFs are created, changed and removed from the page, the API and
  `pve-toolkit-sriovctl`; VF MAC addresses survive.
- Drift of the VF count and of a MAC address is shown, also under "Requires
  attention", and repaired by "Review & restore". A VF of a stopped VM is
  restored. A VF of a running VM is refused and nothing changes.
- Reboot: the VFs are back before `pve-ha-lrm` and `pve-guests` start. VMs
  with a VF, directly or through a PCI mapping, start by hand and at boot.
- Boot without one of the adapters: the other one is restored, later changes
  stay possible, and everything is back when the adapter returns.
- An interrupted restore blocks changes until `recovery --release --confirm`.
- Assignment of VFs to VMs, the assignments table with a running VM that uses
  a mapping, and an unresolved mapping, which is an error and never "Free".
- Backup, change and restore of the boot parameters and modules.
- All SR-IOV tabs in English and Russian without script errors.

The runs found 21 defects: failing page actions, lockouts after a failed
restore, wrong or untranslated messages and cut-off columns. All are
repaired.

Known and left as it is:

- The note of a job started in the web interface has no release command.
- A VF that is only a pending change of a running VM is not shown as in use.
- A repeated `apply` without a difference reports `changed: true` and keeps
  another backup.
- The result of "Review & restore" is replaced by the new state after a few
  seconds; it stays available in Change jobs.
- While a restore runs, a second window and `recovery` call it interrupted.

NOT_RUN, because emulation cannot show it: a real ConnectX adapter and its
driver, `mstflint` and firmware changes, a power cycle of the adapter, and
speed. NOT_RUN on this single node: migration, HA and cluster-wide mappings.
Also NOT_RUN: network traffic of a VM through a VF, a card that returns
without a reboot, and the online firmware update.
