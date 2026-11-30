# PVE Toolkit 0.1.0 — private Stage 96B-D4A

Base `8d83d6f`; both checkpoint SHA-256 verified, Git fsck PASS. Strict systemd boot restore observation and development-only per-guest PCI impact model (including disappeared retained VF). No native hook installed, no boot dependency change, no runtime start enforcement. Read-only PVE 9.3.1 source inspection confirms native startall and pre-start hook semantics.

Grouped root regression: 645 Python tests across 88 files, 324 subtests; 97 JavaScript tests. Six reproducible private DEBs; only SR-IOV changed; 287 payload files, zero collisions, six isolated dpkg refusal probes; three package report hashes match. Structural source audit only.

Next D4B: review explicit native hook ownership and actual/pending/mapped PCI resolution; preserve foreign hook, qualify manual/HA/migration/startall and per-PF durable recovery on isolated hardware. External writers, reboot, publication, rights and installation HOLD. Production read-only; no VM or service changes.
