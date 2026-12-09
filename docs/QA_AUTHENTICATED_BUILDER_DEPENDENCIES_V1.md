# Authenticated builder dependencies V1

Private Stage 96B-I3, 2026-12-09. Observation and manifest validation only.
No authorization to execute downloaded software, generate credentials, create
media or install a guest. The existing authenticated ISO remains on Proxmox.

## Debian signed inputs

Gateway `job_01M9E07TYJ00BV6K8DYBC1APMB` and
`job_01M9E08JVF000QBRF9ESZK0PWE`, exit 0: observed cached package metadata,
Debian archive keyring 2025.1, verified InRelease signatures and uncompressed
main/amd64 package-index hashes for trixie, updates and security. No APT
refresh or install. Stable Release dated 2026-11-21, within the chosen
45-day observation window but without Valid-Until; updates/security dated
2026-12-09, with expiry 2026-12-16. This is not a rollback-resistance proof.
The chosen age windows are an explicit QA decision, not an upstream policy.

Gateway `job_01M9E0AEHD001ZM50S4ZZ46TA7`, exit 0: repeated signature,
Trixie-primary-key, date, expiry, origin/codename and exact signed index
checks. Downloaded 16 selected Debian DEBs, 7,673,908 bytes total, over
HTTPS; checked signed size/hash and dpkg-deb package/version/architecture.
Six assistant library package versions were pinned to the installed
versions. Temporary input files removed. xorriso 1.5.6-1.2+b1 and
libisoburn1t64 have the same pinned version. Trust is based on the existing
host Debian archive keyring, not independent verification of the keyring.
No package installation or downloaded-code execution.

## Static ELF observation

Gateway `job_01M9E0C3YG00KE475KG8Q1KMVE`, exit 0: reacquired the exact
pinned DEBs (including the previously authenticated Proxmox assistant
9.2.14). Extracted selected regular ELF members to own temporary files,
not the system filesystem, without maintainer scripts. readelf checked
architecture, interpreter, SONAME and DT_NEEDED; no RPATH/RUNPATH found.
All needed names resolve within the observed graph. Assistant: 8 ELF
objects including its executable; xorriso: 12 including its executable;
17 unique objects across both trees. Seven assistant library bytes match
the installed host observations. Temporary files removed. No vendor code
executed. Record in `QA_NATIVE_LAB_AUTHENTICATED_BUILDER_DEPENDENCIES_V1.json`
is a transcribed summary of Gateway results, not the original package or
signed metadata bytes. Future staging must independently reverify the
selected package bytes and all exact member hashes before use.

Static ELF closure is not a complete Debian package dependency closure or
a dynamic-load proof. In particular, `openssl-provider-legacy` and
`gcc-14-base` appeared in package metadata but were not separately acquired.
Readline configuration, OpenSSL providers, NSS, locale data, dynamically
loaded modules, external helpers and actual loaded mappings remain to be
qualified. Prefer extracting authenticated members over copying live host
libraries for the future builder. No vendor CLI, answer validation or ISO
creation performed.

## Local held-manifest review

`tools/qa_builder_dependency_manifest.py` checks exact external manifest
SHA-256, bounded entries, expected roots, safe relative ELF paths, package
linkage, interpreter and graph closure. Its successful status is held, not
an admission decision. It does not authenticate the remote observations
or replace package signature validation. Thirteen new tests cover the
observed manifest and rejection of bad digests, missing/extra objects,
unexpected dependencies, path traversal, interpreter and host-byte drift,
false authority flags, invalid size/hash, tree mismatch and malformed JSON.
Related regression: 63 Python tests, 105 subtests in seven files, 117 JS
PASS; no failures, errors or skips. Full Python regression NOT_RUN.

## Next resource-containment stage — HOLD

Gateway `job_01M9E0JKR100STDGV1KS78D414`, exit 0: observed cgroup v2 and
cpu/memory/pids controllers in the root subtree, systemd 257, accounting
in system.slice and available transient unit options. At observation,
MemAvailable 22791232 KiB and /var/tmp available 38976565248 bytes; no
active PVE tasks, VM117 stopped and its config pin unchanged. These are
point-in-time observations, not reserved capacity or limits on a builder.

An intended inert transient-unit resource/deadline smoke dispatch was
blocked by platform safety controls before any Gateway job ID was returned.
No test result was obtained. Do not retry or route around that block. Actual
aggregate resource enforcement, group termination, independent hard
watchdog and complete executable containment remain NOT_RUN/HOLD. No
new downloaded binary execution is authorized. Review an acceptable
isolated lab path and bounded resource admission separately before any
vendor CLI or schema probe. Continue only with local review, tests and
permitted read-only observations until the isolation gate is satisfied.

Full guest installation, guest KVM, native containment, independent
provenance, rights review and publication remain HOLD. No product runtime
changes, derived ISO or credential generation.
