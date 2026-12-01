# PVE Toolkit 0.1.0 — private Stage 96B-H2A/H2B

Base `4f8c426`; existing working tree, previous archive and bundle SHA-256,
Git fsck PASS. H2A: real detached GPG signature against supplied pinned keyring
and exact signing fingerprint, repository/time scope, signed uncompressed index
and indexed DEB bytes. H2B: bounded ar/tar structure, matching control identity,
unique regular anchor and pinned member digest, no extraction. Both combined in
one review call, development-only; no installation, patch, rollback or release.
Synthetic GPG keys and actual dpkg-deb xz/gzip test fixtures only. Actual upstream
key trust, independently trusted time, InRelease, repository without Valid-Until,
compressed index acquisition and live anchor readback remain open.

Full grouped regression: 768 Python tests / 491 subtests across 96 files;
99 JavaScript tests. Targeted integration/package subset 58 / 70 (included in
full totals). Structural source audit and git diff --check PASS. Runtime trees
source/, addons/, installer/ unchanged. Previous package build and dpkg refusal
evidence is historical, not repeated here. No host or GitHub mutation.

H3 initial review: dormant support collector uses post-hoc archive/output limits,
whole config reads, broad redaction, and retained filename globs without ownership
verification. Next offline slice is an explicit bounded summary-only archive
contract; see docs/SUPPORT_ARCHIVE_REVIEW.md. No actual collection, transfer or
historical deletion. Live ACL, hardware, fencing, containment, rights audit and
publication remain open.
