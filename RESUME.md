# PVE Toolkit 0.1.0 — private Stage 96B-A

Base: Stage 97F, verified archive and local Git root. Added bounded Perl command capture and conservative unknown-mutation/rollback handling. See docs/VNVME_CAPTURE_BOUNDARY.md and docs/NATIVE_TASK_REVIEW.md.

Current executed evidence: 49 Virtual NVMe tests (10 new), 7 payload tests, 7 recorded host comparison tests, 93 JS; six reproducible guarded packages, 287 payload files, three conffiles, zero collisions. Full Python regression interrupted and not PASS. Fixed stale expected payload counts. No live installation, dpkg refusal rerun, or hardware qualification.

Next: rerun complete Python regression in bounded groups; qualify nested process containment/cancellation and durable uncertainty barrier; continue native UPID/ACL execution qualification. External historical cleanup remains separate and incomplete. Installation, removal and publication HOLD.
