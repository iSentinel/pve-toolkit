# PVE Toolkit 0.1.0 — native API integration, 2026-12-14

Stage 97 moved all Toolkit API calls to the native node API at
`/nodes/{node}/toolkit/...`. PVE now does ticket, CSRF, TFA, token and
privilege checks and forwards calls between nodes. The SR-IOV and Time Sync
services listen on root-only Unix sockets instead of HTTPS ports. PVE files
patched: `index.html.tpl`, `Nodes.pm`, and the `Qemu.pm` hook and guards
(kept on purpose, known risk). Details: docs/NATIVE_API_INTEGRATION.md.

Offline results: 1,381 Python tests, the only 37 failures need
`/proc/self/net/tcp6`, which this container lacks; 122 JavaScript tests
pass; six private packages rebuild with 286 files and no collisions.

Patches are idempotent and re-applied after PVE package updates through
dpkg triggers, followed by a `pve-api-updates` reload.

Generated UI bundles must be rebuilt with `python3 tools/build_ui_assets.py`
after any UI source change.

Carried over from 2026-12-13: V4 prefix observation is complete; do not
replay V4 or retry blocked V1. The QA dependency is still an admitted
operational report producer and independent retention of context and receipt
pins (docs/QA_DIAGNOSTIC_OPERATIONAL_ADOPTION_REVIEW.md).

2026-12-15: the install hold is lifted for the five standard packages.
Their maintainer scripts, `pve-toolkit-pve-refresh`, `integration.py`,
`deferred_refresh.py` and `installer/standard/install.py` now run.
`tools/private_build_check.py --output DIR` keeps the built DEBs; steps in
the Core INSTALLER.md. Publication (license and rights review not done),
the optional QA package and QA campaign admission stay on hold.

Next: repeat install, refresh, PVE update and purge on the lab nodes with
the committed entry points, which so far have offline tests only.
