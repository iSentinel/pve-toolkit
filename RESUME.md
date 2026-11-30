# PVE Toolkit 0.1.0 — private Stage 96B-C4

Base: Stage 96B-C2 (`4636aa8`), verified archive and Git bundle. C3 adds offline exact-schema cluster observation comparison; C4 adds an in-memory create-only publication and readback model. All authority, durability, mutation, replay, rollback and release flags remain false. No native collector/writer, persistence or distributed fencing implementation. No changes to packaged source, addons or installer.

Executed: 582 Python tests across 82 root test files, 243 subtests; 95 JavaScript tests. Six reproducible private DEBs, 287 unique payload files, zero collisions, six isolated dpkg refusal probes. All package digests agree with Stage 96B-C2 and across three fresh reports. Structural source audit only; no fresh external identity or provenance audit.

Next: Stage 96B-C5 isolated multi-node publication/fencing qualification design documented; actual lab execution requires a separate approved multi-node cluster and delegated cgroup. Preserve runtime and lifecycle HOLD. Stage 97G external historical materials remain open. No live mutation, deployment or publication.
