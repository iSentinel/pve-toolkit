# PVE Toolkit 0.1.0 — private Stage 96B-I2G/I2H

Base `6fa82ab`; archive and bundle SHA-256, Git fsck PASS. Restored from
bundle because the prior working directory was incomplete.
I2G: bounded installed QA retained reads and scans, strict critical schema,
private descriptors and repeated metadata/namespace checks. No partial scan
or unverified PID can authorize lifecycle changes. I2H: hold persistence,
stale repair, cancellation, terminal publication and reset; pruning is a
no-op and maintenance is read-only. No functional replacement runner.

Full grouped regression: 889 Python tests / 810 subtests across 109 files;
99 JavaScript tests. Six reproducible DEBs, 287 payload files, zero collisions,
six disposable refusal probes; matching hashes in all reports. Only QA DEB
changed. Structural audit PASS. No native calls, host or GitHub mutation.

Next I2I: single coherent status scan and explicit held removal guard; current
removal path opens writable locks and trusts terminal claims. No historical
cleanup authorization. Actual job authenticity, invocation/containment,
native ACL, quorum, and full membership remain open. See
`docs/QA_DISPOSABLE_ADMISSION_REVIEW.md`. Live and release remain HOLD.
