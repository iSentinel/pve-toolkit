# Core native integration qualification

## Observed baseline (2026-11-28)

Read-only package ownership and SHA-256 inspection on installed PVE 9.3.1.
These are observed identities, not authenticated upstream pristine files or an
approved mutation allowlist. Do not use the hashes to authorize patching.

| Anchor | Owner and installed version | Observed SHA-256 |
| --- | --- | --- |
| `/usr/share/pve-manager/index.html.tpl` | pve-manager 9.3.1 | `6c64f523a414a055e718262bdb605d5c55f61ca2e34625532798cf6d1a5eb2b3` |
| `/usr/share/perl5/PVE/API2/Storage/Scan.pm` | libpve-storage-perl 9.1.26 | `7aa44e3e16756a343df9acb9ebabb72f53cb126feae89859184575d8484a4860` |
| `/usr/share/perl5/PVE/APIServer/AnyEvent.pm` | libpve-http-server-perl 6.0.7 | `acf8024ffdfb0000b76897c55a5f0519769b4a6669563ad255671049b1004fd8` |
| `/usr/share/perl5/PVE/API2/Qemu.pm` | qemu-server 9.2.24 | `6ad2514734cdc27ca1b88f4129c4ab430c3da165381b388b634f99fd3e1333d7` |

Since Stage 97, `Scan.pm` and `AnyEvent.pm` are no longer patched; they are
only cleaned of old blocks. `/usr/share/perl5/PVE/API2/Nodes.pm` (pve-manager)
is a new anchor. Lab observation of 2026-12-23 with pve-manager 9.3.1: stock
MD5 from dpkg `812dd865190fab61e66347d3cb690e4b`, patched SHA-256
`cf7419163eaec30146f5b9f31daf2abae78ba789daa5c96e2292c4a5b932970d` (98,776
bytes, one block), the same on both nodes. See `docs/NATIVE_API_INTEGRATION.md`.

## Admission and next design

The private Core refresh wrapper, integration CLI and both deferred-refresh
CLI copies now refuse all operations except help. The wrapper never dispatches
absolute installed helper paths, even when copied separately. Perl compile
checks are not treated as inherently side-effect-free because compile-time
code can execute. This is a CLI admission boundary, not an isolation mechanism
for imported Python functions, sourced shell functions or other module tools.
Existing package lifecycle guards are retained. No live files were patched.

Before restoring lifecycle, review each hook against PVE 9.3 capabilities;
remove hooks with native equivalents; verify official package origin and exact
pristine input; implement fixture-only deterministic patch preview, explicit
ownership checks, drift refusal, atomic restoration and independent tests.
Do not overwrite third-party modifications, reinstall PVE packages implicitly,
or restart services automatically without a qualified task/preflight contract.
Validate in an isolated PVE lab before enabling install, verify or rollback.

## Anchor necessity and cached package comparison

The four exact installed-version DEBs were present in the host APT cache.
Their SHA-256 matched the corresponding hashes from `apt-cache show pkg=version`;
streaming the exact members with `dpkg-deb --fsys-tarfile` and `tar -xOf`
returned the same anchor SHA-256 values as above. No package was downloaded,
installed or unpacked to disk. Fresh repository signature validation was not
performed; cached index matching is not an independently authenticated upstream
baseline. `dpkg -V` reported a missing enterprise repository conffile for
pve-manager, not a changed anchor; the other three checks emitted no differences.

| Package | Cached DEB SHA-256 (matches local APT index) |
| --- | --- |
| pve-manager 9.3.1 | `5408e8421598ea6d00627161cd2fa513bae57e704a8ea878d27180fdd964393e` |
| libpve-storage-perl 9.1.26 | `c18a681d0492cf642e52c0792fcb8731aa9fb3a05e68641076fea26602638d3b` |
| libpve-http-server-perl 6.0.7 | `1ed63e8bab16fc8b928bcab9e0ecbef8b55b5039b6f6a287b13a89e697651792` |
| qemu-server 9.2.24 | `d72db27330aeff18c13321cf3a616518c15872eb45f042d30eb9d7406148ebad` |

| Hook | Current purpose | Candidate strategy / gate |
| --- | --- | --- |
| UI template | Load shared Core and optional assets before menu construction | Verify supported extension mechanism; otherwise minimal single-owner bootstrap with authenticated anchor and browser qualification. |
| Storage/Scan | Register Core, QA, Time Sync and Virtual NVMe routes | Native SAN and storage discovery need no custom loader. Inventory remaining routes; retain only demonstrated gaps with native PVE ACL/task semantics. |
| HTTP dispatcher | Forward `/pve-toolkit-sriov` and `/pve-toolkit-timesync` to private handlers | Prefer native node-scoped API routes; migrate remaining clients and audit authentication before removing dispatcher. |
| Qemu API | Virtual NVMe activation before start and nine VM-operation guards | Installed QemuServer invokes native hookscript pre-start, post-start, pre-stop and post-stop. Evaluate activation through hookscript without replacing administrator hooks. Hookscript alone does not establish equivalent protection for clone, migration, snapshot, rollback or disk operations. Keep VNVME unqualified until those invariants are proven. |

`tools/integration_preview.py` demonstrates deterministic byte-level UI insertion
and exact in-memory rollback on a compiled-in synthetic fixture only. A changed,
duplicate, already modified or real upstream input is refused. It is not a patch
engine for installed PVE and does not read or write files, load Perl, restart
services or grant installation permission. Real fixture admission and all four
production hooks remain blocked. No real PVE source is copied into the payload.
