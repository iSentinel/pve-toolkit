# PVE Toolkit 0.1.0 — private Stage 96B-I1A/I1B

Base `5e0617c`; previous archive and bundle SHA-256 and Git fsck PASS.
I1A: bounded canonical pinned lab/campaign/round/candidate resource scope,
exact VM/storage/LUN/PF/VF locators and identity digests, separate approval
claim with supplied time and repeated explicit disposable resource claims.
I1B: exact scoped generation and receipt digest, unique per-node job
claims, reset/retirement guard and repeated topology/quorum claims.
All decisions held; no actual resource, owner, signature, clock, file or
native job authentication. No runtime changes or operation authority.

Grouped regression: 824 Python tests / 669 subtests across 102 files; 99 JS.
Final common B rerun: 130 tests / 188 subtests after missing-job reset guard
and style cleanup. Source scope audit and git diff --check PASS. Runtime
package evidence remains historical, not rerun. No host/GitHub mutation.

Next Stage 96B-I1C: initial source review of `qa_support.read_job`,
`reserve_start`, `validate_provenance`, `reset_campaign` and admission
terminal checks. Need exact per-node job, worker and provenance claims;
prewrite refusal is not proof of execution or release. See
`docs/QA_DISPOSABLE_ADMISSION_REVIEW.md`. All native/live gates and release
remain HOLD.
