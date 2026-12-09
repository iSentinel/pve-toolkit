# PVE Toolkit 0.1.0 — private Stage 96B-I3 package graph / profile review

Base `39944843172f29de8dd057a20a2f7fab7451fe64`, complete 10-file
manifest, Git fsck, 723/723 archived tracked bytes. Existing signed ISO
remains `/var/lib/vz/template/iso/proxmox-ve_9.3-1.iso` on Proxmox.

Additional gcc-14-base and openssl-provider-legacy DEBs authenticated;
legacy.so static dependencies resolve. Observed required package graph
19 inputs (18 Debian plus assistant), version constraints pass. Optional
Recommends, provider loading and actual runtime closure not qualified.
Last observed VM117 stopped, unchanged config SHA-256
`db673f7fba37d9fd4ec103f7ac93f1731cb35ffce055910cd546e7efc955d62f`.
Held local provisional profile checked without producing an executable
answer or credential. Related regression 61 Python / 67 subtests and
117 JS; 21 new tests, full Python NOT_RUN. See
`docs/QA_BUILDER_PACKAGE_GRAPH_AND_PROFILE_V1.md`.

Next: permitted offline loader/provider/helper review and acceptable
separate execution environment. Prior aggregate resource/deadline smoke
BLOCKED_BEFORE_JOB_ID_NOT_RUN; do not retry or circumvent. Actual limits,
watchdog, complete isolation, vendor CLI/schema, ISO creation, credential
transport, installation, native qualification and publication HOLD.
