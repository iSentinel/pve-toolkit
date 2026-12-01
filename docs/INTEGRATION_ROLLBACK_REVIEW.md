# Stage 96B-H1 — held Core integration rollback review

Initial source review only. The public `integration.py` CLI currently refuses
install, verify, remove and rollback. Keep that admission unchanged. No host
files have been read or written during this review.

Core owns package-local adapters but its dormant integration implementation
would edit four PVE-owned anchors: `index.html.tpl`, `Storage/Scan.pm`,
`APIServer/AnyEvent.pm`, and `API2/Qemu.pm`. Native package triggers exist.
The synthetic `tools/integration_preview.py` deliberately accepts only a fixed
fixture and is not a real anchor qualification.

Observed gaps in dormant implementation:

- `_snapshot()` copies files before hashing the original path, so the manifest
  digest need not describe the copied bytes if a foreign writer intervenes.
- `_restore()` trusts manifest path/copy values and calls `shutil.copy2()`
  without checking the saved digest or the current anchor identity. It can
  overwrite an intervening update; its multi-file restore is not atomic.
- `install_all()` deletes its snapshot even when `_restore()` raises, and
  `remove_all()` unconditionally removes its temporary snapshot in `finally`.
- `strip_block()` removes marker-delimited text without checking exact owned
  bytes, nesting or independent ownership. `install_ui()` selects the first
  matching line rather than proving a unique supported anchor.
- `write_atomic()` uses path-based metadata checks and replacement without a
  snapshot compare at the replacement boundary. It is not a foreign-writer CAS.

Next offline slice: define a bounded manifest contract with an exact four-anchor
allowlist, unique copy names, verified original/candidate digests and explicit
per-anchor held states; reject malformed or foreign observations. Qualify
package authenticity, filesystem identity, external writer exclusion, rollback
crash durability and native lifecycle only on a separately authorized lab.
Retain evidence on unknown outcome. Do not introduce a host mutation path or
claim installation readiness from the model.
