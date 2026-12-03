# PVE Toolkit 0.1.0 — private Stage 96B-I3C local persistence/readback

Base `daeb828cc014753d26fee145ddfcd6673a362fac`; previous archive/bundle
SHA-256 and Git fsck PASS, clean independent clone. Development-only fixed
synthetic publication in a fresh private temporary directory: exclusive
staging, file fsync, no-replace link, staging unlink, directory fsync,
bounded regular-file readback. Existing/conflicting names, aliases, FIFO,
failed sync and injected lost-link-response remain held. No actual job or
power-loss durability qualification. Separate pinned cancellation readback
compares exact invocation and publication claims, preserves conflicts and
adverse runner state, and never acknowledges real cancellation or replay.

Full grouped regression: 1026 Python tests / 1174 subtests in 125 files;
117 JavaScript tests. 20 new Python tests / 10 subtests. First four groups
had import errors because the local harness omitted the repository root
from PYTHONPATH; corrected and reran all ten disjoint groups successfully.
Structural audit and diff checks recorded in evidence. No runtime tree or
DEB changes; previous package build remains historical. See
`docs/STAGE96BI3C_PERSISTENCE_EVIDENCE.json` and
`docs/QA_DISPOSABLE_ADMISSION_REVIEW.md`.

Next: native admission remains HOLD; read-only cgroup v2, exit 2. Need exact
candidate and separately approved disposable PVE 9.3/Debian 13 lab, verified
writable delegation and clean scope before descendant/pipe/resource tests.
No native executable authentication, real job publication, durable
cancellation, installation, publication or remote changes.
