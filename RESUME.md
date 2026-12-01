# PVE Toolkit 0.1.0 — private Stage 96B-I1C/I1D

Base `8fde0b6`; archive and bundle SHA-256 and Git fsck PASS.
I1C: exact bounded per-node job/provenance claims tied to pinned I1B terminal
receipt, typed worker, repeated bytes, prewrite refusal distinct from worker
terminal outcome. I1D: first single-node reset step only, exact before/after
receipt and separately pinned repeated workspace/archive claims. All held;
no real job, workspace, resource, worker, provenance or cleanup authentication.

Grouped regression: 840 Python tests / 699 subtests across 104 files; 99 JS.
An overlapping preliminary common group was excluded from the totals and
replaced with disjoint common groups. Structural audit and diff check PASS.
Runtime package trees unchanged; no new DEB build or dpkg refusal probes.
No live QA, host or GitHub mutation.

Next I2: initial source review of `qa_readiness.probe`, `qa_support.run_json`,
`runner_result` and `run_runner` found post-buffer limits, unbounded report
reads and weak invocation binding. See docs/QA_DISPOSABLE_ADMISSION_REVIEW.md.
Subsequent reset transitions and native/live/release gates remain HOLD.
