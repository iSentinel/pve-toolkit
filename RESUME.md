# PVE Toolkit 0.1.0 — private Stage 96B-F2C

Base `9a47b13`; archive/bundle SHA-256 and Git fsck PASS. Reconstructed the
working tree from the verified bundle. The private listener supervisor now
uses the exact association publication snapshot and checks the pinned directory,
record and worker before/after each leader observation. Loss of association
stops observation; owned process-group cleanup runs without releasing the
record. Reconciliation rejects changed retained state. Cancellation observed
with an exited leader is uncertain even if streams are drained. A worker
remembers observed marker identity; disappearance/replacement or a late
marker before terminal publication withholds definite completion. This is
cooperating-writer observation, not CAS or proof of descendant containment.

Grouped full regression: 701 Python tests / 387 subtests, 93 files; 97 JS.
Initial source-scope failure was generated tools/__pycache__ from a help
invocation; removed three .pyc files and reran the entire group successfully.
Six reproducible DEBs, 287 payload files, zero collisions, six disposable
dpkg refusal probes. All package digest reports agree; only Core changed.
Structural source audit PASS; external rights audit not repeated.

Next G1: initial native SAN source review; `observe()` compares each node to
an initial reference, but never rechecks membership or reference after the
fan-out. Each GET is bounded independently, not the aggregate scan. See
`docs/SAN_OBSERVATION_REVIEW.md`. No native SAN GET or runtime changes for G1.
Cgroup observation again reports read-only, no verified delegation or
containment. No installation, publication, replay, retention removal, real
benchmark, production changes or live qualification.
