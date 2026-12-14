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

Next: qualify the new design on a PVE 9.3 lab node (Nodes.pm anchor,
pvedaemon reload, socket permissions, cluster forwarding). Keep
installation, removal, publication and QA campaign admission on hold.
