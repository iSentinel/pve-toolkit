# PVE Toolkit 0.1.0 — private Stage 96B-I3A/B local slice

Base `baef97bfd8cd519608f0f7834e77224e1355f5d3`; input archive and bundle
SHA-256 and Git fsck PASS. Restored a clean independent working copy.
Read-only cgroup observation repeated: cgroup v2 read-only, exit 2;
delegation/containment not verified. No native PVE or cgroup mutation.

Development-only `tools/qa_synthetic_runner.py` implements eight fixed
non-forking local fixtures, bounded dual-stream capture (4 MiB each),
streaming SHA-256, expected output/exit checks, EOF/exit deadlines,
synthetic cancellation and direct-child reap. Two bounded boot/PID/start
observations before the stdin gate refuse changed incarnation. Reports
contain no raw output or process IDs, and do not grant native authority.
I3C initial composition confirms exact stream compatibility with I2B while
keeping synthetic report live_pass=false and result adverse/held.

Regression: 995 Python tests / 1134 subtests across 122 files, 117 JS tests;
23 focused Python tests / 35 subtests; eight repeated CLI fixtures PASS.
Ten new tests and 17 subtests. Runtime trees unchanged; six-package build
and refusal evidence is historical I2Z, not rerun. Structural audit PASS;
external rights policy unverified. See `docs/STAGE96BI3A_I3B_EVIDENCE.json`.

Next: separately authorized disposable PVE9.3/Debian13 lab with exact
candidate, writable delegated cgroup and verified clean scope. Qualify
actual containment (including detached descendants and inherited pipes),
resource bounds, real invocation provenance, durable publication/readback
and cancellation before any native QA. I3 native gate remains HOLD. See
`docs/QA_DISPOSABLE_ADMISSION_REVIEW.md`. No remote host, GitHub or GitLab
changes. Installation/removal/publication remain held.
