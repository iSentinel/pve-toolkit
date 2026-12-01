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

## Stage 96B-H1A/H1B — completed offline slices

`tools/integration_rollback_contract.py` accepts a canonical bounded manifest
(16 KiB), exactly four known anchor paths in fixed order, and exactly the
corresponding numbered backup names. A separately supplied manifest SHA-256
and each original/candidate digest must match supplied bytes. Two regular-file
identity claims are compared including bytes, inode, device, directory
identity, mode, owner and timestamps. Per-anchor results are original-match-held,
candidate-match-held, foreign-held, changed-held or unknown-held. The model
returns no replacement bytes and no apply, rollback or cleanup authority.
The caller supplies all observations; their authenticity, cross-anchor inode
aliasing, actual filesystem traversal safety, freshness, stable backup identity
and exclusive writer access are not established. There is no host I/O.

`tools/integration_marker_review.py` separately checks a restricted UI bootstrap
line shape, a unique literal bootstrap reference, one standalone ordered marker
pair and the exact candidate bytes produced by a single reviewed insertion.
All three byte inputs must match separately supplied SHA-256 claims. Drift,
foreign text, duplicate/nested markers and unsupported line shapes are refused.
This is a syntactic byte model, not an HTML parser, source authentication or
proof of ownership. Perl adapters and real anchor acceptance remain held.
The existing dormant runtime implementation and public CLI admission are
unchanged. No real PVE file has been patched or read by these models.

## Stage 96B-H2 — initial provenance review

Re-read `docs/CORE_INTEGRATION_QUALIFICATION.md`: the 2026-11-28 host observation
corroborated installed files with cached DEB members and local APT index hashes.
That evidence is historical and does not prove an independently authenticated
pristine package. The next offline contract must bind the trusted repository
identity, verified release/index evidence, exact package/version/architecture,
DEB SHA-256 and unique regular member path; local dpkg ownership or a matching
cache hash alone cannot authorize patching. No fresh package or signature
verification was performed in H1A/H1B. Maintain HOLD on all integration paths.
