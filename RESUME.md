# PVE Toolkit 0.1.0 — private Stage 96B-F1/F2A

Base `21190b1`; previous archive/bundle SHA-256 and Git fsck PASS.
Performance background reservation publication is create-only, with synced
readback. Claim and terminal publication use pinned directory and retained
byte/metadata identity; terminal worker incarnation is rechecked. Spawn-error
publication cannot replace a changed reservation. Cancellation acknowledgement
rechecks the synced marker and reservation; polling rechecks the retained state.
These are cooperating-writer checks, not CAS or arbitrary writer isolation.

Current targeted regression: 62 Performance tests / 4 subtests; 53 Core,
Listener and namespace tests / 21 subtests; 97 JS tests. Total 115 Python tests,
25 subtests. Full Python regression is pending for this changed tree.
Six reproducible DEBs, 287 payload files, zero collisions, six disposable dpkg
refusal probes. All three package digest reports agree; only Core changed.
Structural source audit passed; external rights audit not repeated.

Next F2B: cancellation during execution still uses a pathname observation;
listener claim/association still use the unguarded write default and readiness
is not re-bound to a retained snapshot. Review these separately. No real
measurement, process signal on production, install, release, replay, retention
removal, hardware or native crash qualification. All prior HOLD gates remain.
