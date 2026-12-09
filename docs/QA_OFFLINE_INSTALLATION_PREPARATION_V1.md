# VM117 offline installation preparation V1 (held)

The source ISO is the authenticated PVE 9.3-1 media; VM117 remains stopped.
The observed generated QEMU command has exactly two block graphs: read-only
ISO at all three levels, and the sole writable raw 32 GiB host device
`/dev/pve/vm-117-disk-0`. The live host observations were obtained in Gateway
jobs `job_01M9DTFTNG00GDC0SKK30CZSM7`, `job_01M9DTH7SN006RH8259VY7BM67`
and `job_01M9DTM4NF003VTPF252JAAW3K`, all exit 0. The last sample is
transcribed into `QA_NATIVE_LAB_OFFLINE_INSTALLATION_HOST_SAMPLE_V1.json`;
its complete generated argv hashes to the independently pinned value.
This is a local observation, not a signed receipt or future admission.
A fresh recheck is required at dispatch and before destructive confirmation.

## Consolidated installation workflow — draft only

One future bounded run should cover installer entry, EULA, verified disk,
locale, credentials, isolated network, final destructive confirmation, install
progress and identity-checked shutdown. Do not invent unseen menu coordinates
or blindly send keys. Review a fresh frame for every action and compare its
hash immediately before input; bind review to current VM incarnation and step.
A separate final write gate must confirm the visible sole disk and summary.
A missing or changed screen, unexpected prompt, timeout or ambiguous QMP
return is HOLD; no retry or automatic rollback. The owner must explicitly
accept the exact EULA and authorize erasure of the sole disposable disk.

| Step | Proposed behavior | Current evidence |
| --- | --- | --- |
| Admission | Exact stopped VM, ISO, config, argv, single target, no pending/task/runtime paths | Observed, validator PASS held |
| Start / menu | Identity-checked single boot; prior exact menu frame gate | Previously executed |
| EULA | Review exact ISO EULA, explicitly owner-authorized acceptance | Screen observed; not accepted |
| Disk | Confirm sole 32 GiB scsi0, ext4/LVM, no other writable device | Host topology observed; guest page unobserved |
| Locale | Explicit owner-reviewed locale/time zone and keyboard; no guessed keys | Unobserved |
| Credentials | Dedicated Gateway generated 64 lowercase hex secret, `stdin_from` into exact pinned Python command | API schema supported, local ingress tests only |
| Network | Internal hub only; pve-toolkit-qa.lab.invalid, 192.0.2.117/24, placeholder 192.0.2.1 gateway/DNS if mandatory | Proposed, not installer-validated |
| Summary / install | Exact visible reviewed parameters and explicit disk-write authority; single confirmation | Unobserved |
| Completion | Observe success without auto reboot; reconcile and stop; boot from scsi0 in separately defined phase | Unobserved |

## Credential lifecycle

Prefer `mcp__Gateway__put_parameter` kind secret, generated hex length 64,
scoped to server proxmox, with an unused dedicated path. Do not create it yet.
Gateway `execute_command` supports `stdin_from` and sensitive command mode.
Do not use a heredoc for runner source when stdin carries the credential.
No secret in command text, environment, screenshots, project, receipts, hashes,
terminal output or exceptions. Ingress requires exact lowercase ASCII hex,
EOF, bounded 65-byte mutable buffer, no retries and wipes its own buffer.
The helper only invokes a synthetic consumer; an actual fixed QMP adapter
must be implemented and tested against independently reviewed masked fields.
Do not capture screens during secret input; allow only non-secret page evidence
once the password view is closed. Do not emit individual qcodes, transport
requests or error bodies. Gateway redaction alone cannot protect transformed
secrets. Python buffers, QEMU, host root and transport may hold copies;
zeroing the helper buffer is not a memory-erasure guarantee. An outer deadline
and failure cleanup are required for blocking reads and QMP. Keep the dedicated
Gateway secret only for subsequent authorized guest authentication; revoke
when the disposable lab is retired, not before recovery needs are resolved.
Gateway plain stdin synthetic format smoke test `job_01M9DTTSN400S0JB78G6BV9VYN` exit 0; VM stopped. This is not protected stdin_from verification.
No actual secret created or delivered; no credential lifecycle qualified.

## EULA and blockers

Exact EULA was extracted from the original ISO read-only; 4468 bytes,
SHA-256 `29d22bca021a8ab0f18b360137a69775026769a027c7ec8cd3b1d447b5cded5b`.
Review the original bytes with:

```sh
isoinfo -R -i /var/lib/vz/template/iso/proxmox-ve_9.3-1.iso -x /EULA
```

A manual local transcription did not match the hash and was discarded; only
remote exact extraction/hash is relied upon. No EULA acceptance inferred.
The validated held admission and ingress are not a full executable installer.
Unseen guest pages, the reviewed input dispatcher and real secret transport,
bounded stop/reboot reconciliation, final destructive gate and owner approval
remain blockers. The alternative of owner-operated PVE console input could
avoid unqualified password automation but is not selected without owner choice.
No native KVM, isolation, disk-content integrity, hard watchdog, native
containment, independent provenance, rights or publication qualification.
