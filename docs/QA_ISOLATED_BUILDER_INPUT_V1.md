# VM117 builder input provenance and substrate review (held)

Keep the existing signed ISO on the Proxmox host, at
`/var/lib/vz/template/iso/proxmox-ve_9.3-1.iso` (1,808,074,752 bytes).
No redundant original ISO transfer is required for a later qualified
host-adjacent builder with read-only access. Its prior signature verification
and exact SHA-256 remain the source-image pins; this step did not create a
new image or extend the earlier observation-only EULA/disk approval.

## Actual acquisition and transfer

Gateway job `job_01M9DWE4YA00VQRM669JQHEH0R`, exit 0, verified the Trixie
release-key fingerprint and InRelease signature, date 2026-12-08, and a
14-day freshness policy at 2026-12-09T17:08:27Z. Valid-Until was absent.
The signed Release bound Packages.gz (477214 bytes), which bound the latest
observed amd64 candidate 9.2.14 and its 1100700-byte DEB. Downloaded DEB
bytes and control identity matched. The package was not installed or run.
The archive re-acquisition `job_01M9DZ7YWK00YTJZTXHZK1TZFR` matched exact
previous pins and gpgv passed. Transfer `job_01M9DZ8C74001NT9TF83XQHJ7Y`
succeeded, artifact `fil_01M9DZ8H1R00A5N2KB2D91S5CK`, 1597440 bytes;
exact archive SHA-256 and metadata pins are in
`QA_NATIVE_LAB_BUILDER_INPUT_PINS_V1.json`. This is not a distributable
product artifact. Local DNS and download-tool restrictions prevented import
of its bytes; the original transfer remains in Gateway until expiration.
Remote temporary files removed by `job_01M9DZCB67005JBE18KF7K33KW`, exit 0.
No packages installed, no APT update, VM117 stopped and config hash unchanged.

`tools/qa_builder_input.py` implements bounded, exact-member TAR review,
independent gpgv signer/Release verification, Release freshness, signed index
size/hash verification, exact package record and DEB identity review without
installation. Nine tests use an inert synthetic DEB and ephemeral Ed25519
signing key; this is not execution of actual vendor package or independent
local verification of the transferred archive. On actual import require
trusted external pins; a self-selected key or manifest is not a trust root.
The local verifier bounds input and uses temporary files, not a hardened
sandbox for untrusted package parsers. No package compatibility claim.

## Builder substrate

Local Debian 13 lacks assistant and xorriso and DNS is unavailable. Gateway
Cloud Execution has no active environments; Europe unsupported for this
configuration; us-east-1 Debian x86-64 micro 10 GiB quoted US$0.058/hour,
US$0.20/GB outbound after quota, no remaining cover and canLaunch=false.
No paid environment was launched. Host read-only inventory shows 38.99 GB
available at observation and existing isoinfo, unshare, setpriv, systemd-run;
unsquashfs, squashfuse, xorriso and bwrap absent. ISO listing identified
proxmox-first-boot 9.2.13, not proof of assistant/installer compatibility.

Rootless fixed-command smoke `job_01M9DZD84S00ZKY2B5SDR3QWSZ`, exit 0,
created separate user, mount, network and PID namespaces mapping UID/GID 0
only to 65534 with NoNewPrivs=1. /proc/net/dev observed only loopback, but
inherited /sys/class/net exposed host interface names. This is a substrate
observation, **not an adequate containment boundary**. The next stage must
construct a private minimal filesystem view (no host /etc/pve, /run, /sys,
/dev block devices or inherited descriptors), expose only a read-only ISO and
verified tool inputs, bound memory/CPU/disk/processes/time, confirm no network
or privilege escape paths and cleanup; qualify with inert commands before
executing downloaded packages. Do not rely on namespace IDs alone. No host
settings or package installs. If isolation cannot be qualified, select a
separate existing authorized lab or reviewed graphical/serial installer
instead. No secret or derived media until the tool/schema is qualified and a
separate plan explicitly approved. Full native admission and publication HOLD.
