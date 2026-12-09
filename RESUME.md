# PVE Toolkit 0.1.0 — private Stage 96B-I3 private builder root

Restored base `4467b4f67046aa9231e70ef41cbf6a621b2199f1`, complete manifest,
Git fsck, 715 archived tracked files match. Existing signed ISO on Proxmox
`/var/lib/vz/template/iso/proxmox-ve_9.3-1.iso`, 1808074752 bytes; do not
transfer it redundantly. VM117 stopped, config SHA-256
`db673f7fba37d9fd4ec103f7ac93f1731cb35ffce055910cd546e7efc955d62f`.

Actual inert private-root smoke exit 0; two executable-root tmpfs remount
failures exit 32 cleaned; revised read-only bind executable root ran fixed
existing stat and returned exact ISO size, exit 0 and cleanup PASS. Static
assistant ELF extracted from exact previously authenticated DEB, not run;
seven installed library names observed recursively with hashes. xorriso
cache only. See `docs/QA_PRIVATE_BUILDER_ROOT_V1.md`, ELF observation and
stage evidence. Related regression 41 Python/88 subtests, 117 JS; full
Python NOT_RUN. No runtime changes or new package installs.

Next authenticate actual xorriso/dependency closure and qualify resource
limits, then prepare exact separately approved inert CLI/schema check.
No vendor execution, ISO output, secret or installation authority yet.
Cloud builder insufficient cover; local transfer blocked. Full isolation,
independent hard watchdog, native containment/provenance, rights and
publication HOLD.
