# VM117 unattended installation feasibility (held)

The approved EULA observation completed once; the guest visibly reached the
32 GiB `/dev/sda` page after the EULA Enter. The three identical page frames
contain stale EULA text. Do not treat the corrupted display or the highlighted
Next button as authorization for additional input. No disk selection or
installation was requested. Independent readback verified ten frame records
(six unique digests), the exact intent/receipt, stopped state and observed
unchanged configuration/inventory. No proof of unchanged disk contents.

## Alternative to screen-driven installation

The official upstream assistant supports preparing a separate automated ISO
and validating a TOML answer; source: upstream `proxmox/pve-installer`,
`proxmox-auto-install-assistant/src/main.rs`. Upstream uses kebab-case answer
keys, including `disk-list` and `root-password-hashed`; actual matching and
schema must be checked with the exact candidate binary. A prepared ISO can
start unattended installation automatically: treat it as destructive media,
never attach it or boot it under an observation-only approval.

Gateway read-only cached APT query `job_01M9DW59BG00DWMN8GD6HQG8D4` exit 0
reported candidate assistant 9.2.14, amd64, and xorriso 1.5.6-1.2+b1. Neither
is installed on the PVE host. The assistant version is not the ISO release
number; compatibility with PVE 9.3-1 is unverified. Cached package metadata
is not current authenticated repository provenance. The local Debian 13
sandbox has apt-get, dpkg-deb, openssl, sufficient observed space, and neither
assistant nor xorriso in PATH. No package was fetched or installed.

## Next bounded build qualification (not executable approval)

1. Obtain signed repository metadata and verify its trusted key, freshness,
   package/version/architecture and package SHA-256; resolve a compatible
   assistant plus xorriso and dependencies in an isolated build environment.
   Do not install packages, update APT or alter configuration on production.
2. Acquire the original signed ISO into that workspace and verify the exact
   original SHA-256 against the already established signature evidence.
   Validate the tool version and actual supported CLI/schema before use.
3. Review the proposed profile in `QA_NATIVE_LAB_UNATTENDED_INSTALL_REVIEW_V1.json`.
   It is intentionally not an answer.toml. Region/timezone, keyboard, mail
   placeholder, network placeholders and ext4 are provisional. Match the sole
   disk sda and NIC MAC to the independently verified QEMU configuration;
   require exact static filter behavior, no external answer server and no
   additional disk or NIC. No default selection of all drives.
4. Generate a dedicated secret only with owner-approved lifecycle; use a
   supported salted password hash from protected input, not plaintext in the
   image. The hash is sensitive; keep it and derived media out of project/Git,
   logs, screenshots, and shared storage. Verify exact credential transport
   and restrict access; cleanup after lab use and preserve recovery access.
5. Validate a non-deployable synthetic answer first using the exact assistant.
   Prepare a derived ISO only under a separate explicit plan and audit it:
   preserve original image, compare boot/payload integrity and exact intended
   answer/config changes, label derived media as not vendor-signed, store it
   privately with digest. Never claim the source signature covers derived ISO.
6. A separate owner authorization must bind the exact derived ISO, answer
   profile, original EULA and erasure of only VM117's disposable disk. Verify
   stopped VM/config, no other writable block device, isolation and final
   cleanup/boot reconciliation before start. A bootable unattended ISO is a
   destructive operation even without manual Install input. No auto retry.

No builder admission, package signature validation, assistant execution,
secret creation, derived image, installation or guest native qualification
has occurred. If compatible authenticated tooling cannot be obtained, use a
separately approved graphical/serial console workflow with reviewed inputs,
not the corrupted frame. No full isolation, disk-content integrity, hard
watchdog, native containment, independent provenance or publication claim.
