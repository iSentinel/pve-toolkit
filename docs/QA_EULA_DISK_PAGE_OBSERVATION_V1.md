# VM117 EULA / disk-page observation V1 (held)

The exact previous checkpoint is `9142509862f65df41246d445eb3786fba01dbcf4`.
The complete offline installer is not executable yet: no reviewed guest disk,
locale, credential, network or summary page has been observed. Rather than
invent input sequences, the next bounded live probe must stop at the first
page after EULA. It is not an install attempt.

Read-only Gateway `job_01M9DV6KBE0037ZQQVZBFTV8XG` exited 0: VM117 stopped,
configuration SHA-256 `db673f7fba37d9fd4ec103f7ac93f1731cb35ffce055910cd546e7efc955d62f`,
parent receipt `b55a81b8a27733c1d732da87b06d4f5dfa04161d42eab305f1774d4c0dc0e75f`,
no active PVE tasks and sole 32 GiB volume. Exact EULA hash unchanged.
Read-only extraction `job_01M9DV9F2A00ZC6WVP4H07CY86` exited 0. Manual local
transfers failed hash verification; discarded. Review original EULA directly:

```sh
isoinfo -R -i /var/lib/vz/template/iso/proxmox-ve_9.3-1.iso -x /EULA
isoinfo -R -i /var/lib/vz/template/iso/proxmox-ve_9.3-1.iso -x /EULA | sha256sum
```

The 4468-byte EULA must hash to
`29d22bca021a8ab0f18b360137a69775026769a027c7ec8cd3b1d447b5cded5b`.
Owner must explicitly accept that exact EULA before dispatch. No inference
from prior boot/CPU approvals or from general instructions to continue.

## Fixed probe and limits

Plan `QA_NATIVE_LAB_EULA_DISK_PAGE_OBSERVATION_PLAN_V1.json` pins exact runner,
tests, signed ISO evidence, parent observation and receipt, CPU/config/argv,
and two reviewed EULA frames showing I agree highlighted. Re-run the exact
17 mocked cases and hash checks before any mutation. Dispatch requires explicit
owner EULA acceptance and the exact owner plan scope; do not infer it from
an injected global. Check hashes before compiling and executing the template
with `pin`, `scope`, `raw`, `obs`, `sig`, `owner_eula_sha256` globals; pass the
latter only after actual owner acceptance. No automatic dispatch or retry.

- Exact prior menu Down and Enter only, as in the validated boot probe.
- Up to 120 seconds post-entry to find either reviewed EULA frame. Exact
  comparison may reject valid screens with different rendering.
- Match current and fresh frame, fsync an exclusive intent binding attempt,
  VM identity, EULA and frame, recheck config, argv, volumes and observed
  descriptors, match frame again; only then one Enter. No repeat if uncertain.
- Observe three frames without any further input; changed pixels alone are
  not proof of disk page or EULA acceptance. Independently visually review.
- Identity-checked stop, reconcile observed config, argv, volumes, other
  configs, storage, ISO and runtime paths. Preserve attempt, intent and result.
- Observation 210 seconds, start/stop 30 seconds each, outer job 360 seconds.
  These are cooperative bounds, not independent hard watchdogs. Start timeout
  may leave unknown ownership; no blind stop. Frame/input not atomic.

The probe authorizes neither selecting/confirming disk nor final installation,
locale, password, network fields, external connectivity, or host changes.
Installer startup may nevertheless write the disposable disk; no disk-content
integrity claim. Forced stop or host failure may leave guest data corrupted
or VM running. Secret transport, full installation, nested workload, writable
cgroup/native containment, independent provenance, rights review and release
remain HOLD. Local tests cover exact extracted menu and EULA functions with
synthetic callbacks, not the entire live template or durability of storage.
