# PVE Toolkit 0.1.0 — private Stage 96B-E3

Base `ee19c89`; archive/bundle SHA-256 and Git fsck PASS. Time Sync
initial reservation uses hard-link create-only publication with synced
readback. Compare retained byte/metadata snapshots before completion and
after native status; recheck ACL. Capacity: 200 entries and 16 MiB logical
budget, pending entries charged 1 MiB each, unrecognized entries held.
No pruning or replay. This is cooperating-writer protection, not CAS
against arbitrary external writers or a physical filesystem quota.

Grouped regression: 680 Python tests across 91 files, 383 subtests;
97 JS tests. Six reproducible DEBs; 287 payload files, zero collisions,
six disposable dpkg refusal probes; three package digest reports agree.
Only Time Sync changed. Structural source audit only.

Next F1: Performance retained worker identity and stale terminal
publication; initial review recorded. Time Sync live filesystem/crash,
D4C startup, hardware, native publication, cgroup, rights, installation
and publication remain HOLD. No production changes.
