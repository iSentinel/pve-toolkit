# PVE Toolkit 0.1.0 — private Stage 96B-G1

Base `d0771f4`; archive/bundle SHA-256 and Git fsck PASS. Existing working tree
was clean. SAN identity observation now uses a common 45-second monotonic
acceptance budget, four concurrent workers, at most 32 nodes, and GET timeout
of at most 15 seconds or the remaining budget. No queued GET after expiry.
Recheck membership and selected path/WWID/size/reported link after fan-out;
withhold completeness on drift, unavailable recheck or expiry. No identity,
ownership, exclusive access or apply authority. This is endpoint comparison,
not atomic freshness or a hard subprocess cleanup deadline.

Targeted SAN regression: 72 tests / 13 subtests. Full grouped regression:
710 Python tests / 395 subtests, 93 files; 97 JavaScript tests. One initial
group failed because the installed storage CLI mirrors the shared tool;
synchronized exact payload and reran the group (109 tests / 45 subtests PASS).
Six reproducible DEBs, 287 payload files, no collisions, six disposable dpkg
refusal probes. Three digest reports agree; only Storage changed. Structural
source audit PASS; external rights audit not repeated.

Next G2 started with source review: configured storage observation reads its
selected storage configuration and membership only once and has no aggregate
budget. See `docs/SAN_OBSERVATION_REVIEW.md`. No G2 runtime edit yet. Native
SAN ACL/schema, actual path and storage ownership qualification remain open.
No live native GET, device access, installation, publication, production
changes, replay or live qualification.
