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

## State on 2026-12-26

The text above describes the first review. Since then `integration.py`
installs and removes its patches on lab nodes, and the patched files are
`index.html.tpl`, `Nodes.pm`, `Qemu.pm` and `VZDump/QemuServer.pm`
(docs/NATIVE_API_INTEGRATION.md). The five gaps were checked against the
current code:

| Gap of the first review | Now |
| --- | --- |
| The snapshot digest is taken from the PVE file, not from the saved copy | Fixed: the digest is taken from the copy. |
| Restore trusts the manifest, checks no digest and writes in place | Fixed: the manifest and every copy must be plain files, not links; only the patched PVE files and numbered copies are accepted, none twice, and an empty manifest is refused. Every copy is compared with its digest, then written to a newly created file next to its target and compared again, all before the first file changes. Each file is then replaced in one step. |
| A failed restore deletes the snapshot | Fixed earlier: the snapshot is kept and the error names its folder. |
| `strip_block()` removes marked text without proving ownership | Open. The markers are the only proof of ownership. |
| `write_atomic()` does not detect a writer that changes the file between reading and replacing | Open. A lock serializes Toolkit refreshes only; dpkg runs the trigger after it has finished its own writes. |

Also open: the replacements of several files are not one step, so a
crash between two of them leaves some files restored; the snapshot stays
for a second run. A rollback long after the snapshot can put back bytes of an
older PVE package. The dpkg trigger makes a new snapshot after each PVE
update, so the newest snapshot normally belongs to the installed PVE
version, but nothing checks this. Offline tests only; no lab run of the
changed restore.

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

## Stage 96B-H2A/H2B — offline signed package and exact member chain

`tools/integration_package_provenance.py` verifies a detached Release signature
with gpgv (10-second subprocess timeout) against a supplied keyring whose bytes
match an externally supplied SHA-256 pin and one exact signing fingerprint.
It requires an explicit timezone-aware observation time, an explicit Valid-Until
field, a Release at most seven days old, matching repository identity and
component/architecture, and the signed SHA-256 and size of the uncompressed
Packages index. Deb822 duplicate fields, duplicate checksum paths and duplicate
matching package identities are rejected. The selected exact owner, version and
architecture must match the supplied DEB bytes and a restricted pool pathname.
This verifies a chain under supplied trust/time assumptions, not the independent
origin of those trust assumptions. GnuPG is a development-only dependency; the
subprocess timeout is not a separate descendant containment or output cap proof.

`tools/integration_package_member.py` verifies the same DEB bytes, restricted
three-member Debian ar layout, control package identity, and a unique regular
anchor member against a separately supplied SHA-256. Uncompressed, xz and gzip
archives are supported; unsupported compression is refused. Limits: 64 MiB DEB,
128 MiB decompressed data tar, 1 MiB control tar, 32 MiB selected member and
50,000 tar entries. No archive entry is extracted to disk. Duplicate paths,
non-directory explicit ancestors, non-regular selected members, trailing tar
payloads and invalid paths are refused. `review_chain()` runs both stages on the
same supplied DEB. It does not return replacement bytes or grant integration,
rollback or publication authority.

The test fixture uses disposable Ed25519 GPG keys and both synthetic ar/tar
archives and actual dpkg-deb xz/gzip builds. It is not an official PVE package.
Live H2 remains open: InRelease clear-signed metadata, actual pinned upstream
key identity, independent clock and freshness evidence, repositories without
Valid-Until, compressed-index acquisition, actual installed version and anchor
readback, unsupported archive formats and foreign writer exclusion. No remote
package, keyring, host anchor or APT metadata was accessed in this session.
Runtime trees and admission remain unchanged. No package installation or repair.

## Stage 97 — native node API footprint

The integration now edits three PVE-owned anchors: `index.html.tpl`,
`API2/Nodes.pm` (one `/nodes/{node}/toolkit` registration) and `API2/Qemu.pm`.
`Storage/Scan.pm` and `APIServer/AnyEvent.pm` are only cleaned of blocks left
by older releases. All five files are captured in the snapshot, in this order:
`index.html.tpl`, `Nodes.pm`, `Qemu.pm`, `Scan.pm`, `AnyEvent.pm`.
`tools/integration_rollback_contract.py` follows the same order (`0.bak` to
`4.bak`). The public CLI admission is unchanged and still refuses all actions.
See `docs/NATIVE_API_INTEGRATION.md`.
