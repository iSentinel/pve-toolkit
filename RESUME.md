# PVE Toolkit 0.1.0 — private Stage 96B-E2

Base `5aa3f29`; checkpoint SHA-256 and Git fsck PASS. E2 peer network
deadline, strict response JSON/HTTP framing and selected address/leaf
rechecks implemented in Time Sync. Local socketpair and ephemeral TLS
tests only; no live rotation or peer authorization qualification.

Grouped regression: 671 Python tests across 90 files, 383 subtests; 97 JS.
Six reproducible DEBs, 287 payload files, zero collisions, six disposable
dpkg refusal probes; three package digest reports match. Only Time Sync
changed. Structural source audit only. Initial sequential Performance
run hit tool timeout; separate Listener and Performance runs passed.

Next E3: retained result stability, create-only reservation, capacity
admission and external writers. See docs/TIMESYNC_RECONCILIATION_REVIEW.md.
D4C live startup, hardware, native publication, cgroup containment,
rights, installation and publication remain HOLD. No production changes.
