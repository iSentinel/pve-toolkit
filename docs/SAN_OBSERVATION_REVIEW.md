# Stage 96B-G1 — native SAN observation stability (initial review)

Reviewed development-only `tools/san_identity_observation.py`,
`native_device_observation.py` and `native_san.py` after F2C. No PVE GET calls,
reservation, storage access or runtime changes performed for this stage.

`san_identity_observation.observe()` reads cluster membership and a reference
LUN before a threaded fan-out. It does not compare membership again after the
scan or re-read the original selected path/WWID/size. A membership transition
or changed reference path can therefore produce a matching-report label for
an earlier observation. That label does not confer identity or apply authority.
Each native capture has a timeout and bounded response, but the fan-out has
no overall observation deadline; queued work on a larger cluster can extend
its age. Check cluster node limits and bounded scheduling before editing.

Next offline slice: corroborate membership and the original reference after
fan-out, distinguish inconsistent/unavailable observations, bound aggregate
work, preserve redaction, and test membership/reference replacement. Keep
`identity_verified`, `ownership_verified`, `exclusive_access_verified` and
`apply_allowed` false. Real multi-node/native ACL/path qualification remains
separate. Do not introduce a competing SAN session controller or storage writes.
