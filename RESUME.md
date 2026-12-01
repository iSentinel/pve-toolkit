# PVE Toolkit 0.1.0 — private Stage 96B-G3/G4

Base `13e824c`; archive and bundle SHA-256, Git fsck PASS. Restored from bundle.
G3: inspected installed PVE 9.3.1 / libpve-storage-perl 9.1.26 SAN, NVMeOF,
iSCSI and Multipath API declarations via read-only Gateway. Native SAN CLI
summary schema v2 validates required fields and selected metrics, projects
allowlisted states/counts, strips identifiers and arbitrary strings, and uses
one 45-second acceptance budget. Optional host identity is not required for
capability status. G4: Storage UI checks minimum SAN row shape, duplicate
identities and optional status fields, without retaining raw SAN fields.

Targeted: 78 tests / 31 subtests and 21 UI tests; full grouped: 726 Python
across 93 files / 418 subtests, 99 JS. Six reproducible DEBs, 287 payload files,
zero collisions, six disposable refusal probes. Three digest reports agree;
only Storage changed. Structural audit PASS; external rights audit not repeated.

G5 initial review: selected device observation uses independent local/SAN reads;
path count states do not establish per-path identity or uninterrupted topology.
See docs/SAN_OBSERVATION_REVIEW.md. No G5 implementation yet. No native inventory
GET, live non-root ACL/hardware qualification, production mutation, installation
or publication. All release gates remain held.
